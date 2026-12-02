# ruff: noqa: S608  (the only text put into the SQL is this module's own constants; every value is a bound parameter)
"""Choosing pages and auditing exactly those (ADR 0032, PROJECT_PLAN 3.25 slice C).

The page list is where people choose. ``select`` turns "all that match this filter" or "one page per template" into a list of page ids,
``preview`` says what an audit of a list would cost before anything is reserved, and ``audits`` starts it: all credits are reserved
at once, one is kept for each page that gets a result, and the rest are returned when the audit ends."""

import uuid

from a11y_core import billing, notify
from a11y_core.celery_app import celery_app
from a11y_core.config import definitions as _definitions  # noqa: F401
from a11y_core.config import get_config
from a11y_core.models import AuditLog
from a11y_core.rules import get_registry
from a11y_core.scan_jobs import USAGE_FEATURE, fail_scan
from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import text

from ..deps import current_principal, ensure_flag
from ..projects import domain_verified, ensure_scan_visible, load_project, problem, psession
from ..security import Principal
from .project_pages import STATE_SQL, page_filter
from .scans import DEFAULT_STANDARD, _rate_limit

router = APIRouter(tags=["projects"])
AUDITABLE = ("ok", "unchecked")
MAX_IDS = 1000
WHY_NOT = {
    "redirect": "It redirects. Audit the page it leads to.",
    "error": "It could not be read when it was last visited.",
    "blocked": "robots.txt asks visitors like us not to open it.",
    "excluded": "It is excluded.",
    "removed": "It is gone from the site.",
}


class PageIds(BaseModel):
    page_ids: list[uuid.UUID] = Field(min_length=1, max_length=MAX_IDS)
    standards: list[str] | None = Field(None, min_length=1, max_length=8)


async def _limits(db, p: Principal):
    """Plan and platform limits for one audit, and the balance of audit credits."""
    sub = await billing.load_subscription(db)
    ent = await billing.entitlement(db, sub.plan_id, "pages_per_scan")
    s = (await get_config().effective("scan.engines", org_id=p.org_id, plan_id=sub.plan_id)).value
    per_audit = s.max_pages_cap
    if ent.enabled and ent.limit is not None:
        per_audit = min(per_audit, ent.limit)
    credits = await billing.entitlement(db, sub.plan_id, USAGE_FEATURE)
    used = await billing.usage_used(db, USAGE_FEATURE)
    return sub, s, per_audit, credits, used


# --- choosing ------------------------------------------------------------------------------------------------------------------
@router.get("/projects/{project_id}/pages/select")
async def select_pages(
    project_id: uuid.UUID,
    q: str | None = Query(None, max_length=200),
    section: str | None = Query(None, max_length=120),
    template: str | None = Query(None, max_length=16),
    state: str | None = Query(None, pattern="^(ok|unchecked|new)$"),
    source: str | None = Query(None, pattern="^(sitemap|link|manual|csv)$"),
    one_per_template: bool = False,
    p: Principal = Depends(current_principal),
):
    """The ids of the pages that match a filter and can be audited, for "select all that match" and "one page per template"."""
    await ensure_flag("projects", p)
    w, params = page_filter(project_id, q, section, template, state, source)
    async with psession(p) as db:
        await load_project(db, p, project_id, "contributor")
        _, _, per_audit, _, _ = await _limits(db, p)
        total = (
            await db.execute(text(f"SELECT count(*) FROM project_pages WHERE {w}"), params)
        ).scalar_one()
        auditable = f"({STATE_SQL}) IN ('ok', 'unchecked')"
        no_template = 0
        if one_per_template:
            # The page nearest the home page, then the shortest address, stands for its template.
            rows = (
                await db.execute(
                    text(
                        f"SELECT DISTINCT ON (template_key) id FROM project_pages WHERE {w} AND {auditable} AND template_key IS NOT NULL "
                        "ORDER BY template_key, coalesce(depth, 99), length(url), url"
                    ),
                    params,
                )
            ).all()
            no_template = (
                await db.execute(
                    text(
                        f"SELECT count(*) FROM project_pages WHERE {w} AND {auditable} AND template_key IS NULL"
                    ),
                    params,
                )
            ).scalar_one()
        else:
            rows = (
                await db.execute(
                    text(
                        f"SELECT id FROM project_pages WHERE {w} AND {auditable} ORDER BY url LIMIT :m"
                    ),
                    params | {"m": MAX_IDS + 1},
                )
            ).all()
    ids = [str(r.id) for r in rows]
    matching = len(ids)
    return {
        "ids": ids[:MAX_IDS],
        "count": min(matching, MAX_IDS),
        "matching": matching,
        "not_auditable": 0 if one_per_template else max(0, total - matching),
        "without_known_template": no_template,
        "max_per_audit": per_audit,
        "over_audit_limit": matching > per_audit,
    }


async def _resolve(db, project_id: uuid.UUID, ids: list[uuid.UUID]):
    rows = (
        await db.execute(
            text(
                f"SELECT id, url, title, ({STATE_SQL}) AS state FROM project_pages WHERE project_id=:p AND id = ANY(CAST(:ids AS uuid[]))"
            ),
            {"p": project_id, "ids": list(dict.fromkeys(ids))},
        )
    ).all()
    found = {r.id for r in rows}
    ok = sorted((r for r in rows if r.state in AUDITABLE), key=lambda r: r.url)
    skipped = [
        {"id": str(r.id), "url": r.url, "reason": WHY_NOT.get(r.state, "It cannot be audited.")}
        for r in rows
        if r.state not in AUDITABLE
    ] + [
        {"id": str(i), "url": None, "reason": "That page is not in this project."}
        for i in dict.fromkeys(ids)
        if i not in found
    ]
    return ok, skipped


def _check_standards(standards: list[str] | None, default: list[str]) -> list[str]:
    chosen = standards or default or [DEFAULT_STANDARD]
    for s in chosen:
        if s not in get_registry().standards:
            raise problem(422, f"Unknown standard {s}.", "standards")
    return chosen


async def _plan(db, p: Principal, project, rows, skipped) -> dict:
    """Everything the cost preview shows, and the reasons an audit cannot start (empty when it can)."""
    sub, s, per_audit, credits, used = await _limits(db, p)
    n = len(rows)
    verified = await domain_verified(db, project.host)
    problems = []
    if n == 0:
        problems.append({"code": "no_pages", "detail": "None of the chosen pages can be audited."})
    if n > per_audit:
        problems.append(
            {
                "code": "too_many_pages",
                "detail": f"One audit can cover {per_audit} pages. Choose {n - per_audit} fewer, or audit in two parts.",
            }
        )
    if n > s.unverified_crawl_pages and not verified:
        problems.append(
            {
                "code": "domain_not_verified",
                "detail": f"To audit more than {s.unverified_crawl_pages} pages at once, confirm that you own {project.host} first (Settings tab, “Site and verification”).",
            }
        )
    left = None if credits.limit is None else max(0, credits.limit - used)
    if not credits.enabled:
        problems.append({"code": "not_in_plan", "detail": "Your plan does not include audits."})
    elif left is not None and n > left:
        problems.append(
            {
                "code": "not_enough_credits",
                "detail": f"This needs {n} credits and you have {left} left this month.",
            }
        )
    return {
        "pages": n,
        "credits": n,
        "balance": {
            "unlimited": credits.limit is None,
            "limit": credits.limit,
            "used": used,
            "left": left,
            "left_after": None if left is None else max(0, left - n),
        },
        "max_per_audit": per_audit,
        "skipped": skipped[:50],
        "skipped_count": len(skipped),
        "standards": project.standards or [DEFAULT_STANDARD],
        "problems": problems,
        "can_start": not problems,
        "note": "One credit is used for each page that is audited. A credit for a page that could not be audited is returned.",
    }


@router.post("/projects/{project_id}/audits/preview")
async def preview_audit(
    project_id: uuid.UUID, body: PageIds, p: Principal = Depends(current_principal)
):
    await ensure_flag("projects", p)
    async with psession(p) as db:
        project, _ = await load_project(db, p, project_id, "contributor")
        rows, skipped = await _resolve(db, project_id, body.page_ids)
        out = await _plan(db, p, project, rows, skipped)
    return out | {
        "page_list": [{"id": str(r.id), "url": r.url, "title": r.title} for r in rows[:20]]
    }


# --- starting ----------------------------------------------------------------------------------------------------------------------
async def begin_audit(
    p: Principal,
    project_id: uuid.UUID,
    project,
    rows: list,
    standards: list[str],
    parent: uuid.UUID | None,
) -> dict:
    """Reserve the credits, store the audit and its pages, and queue it. Nothing is created if the credits are not there."""
    async with psession(p) as db:
        await billing.require_writable(db)
        sub, s, _, _, _ = await _limits(db, p)
    await _rate_limit(p.org_id, s.creations_per_minute)
    scan_id = uuid.uuid4()
    try:
        async with psession(p) as db:
            await billing.require_writable(
                db, lock=True
            )  # serialises per organisation, so the cap below cannot be raced past
            running = (
                await db.execute(
                    text("SELECT count(*) FROM scan_jobs WHERE status IN ('QUEUED','RUNNING')")
                )
            ).scalar_one()
            if running >= s.max_concurrent_per_org:
                e = problem(
                    429,
                    f"{running} audits are already running. Wait for one to finish.",
                    code="too_many_scans",
                )
                e.headers = {"Retry-After": "30"}
                raise e
            await billing.reserve(
                db, p.org_id, USAGE_FEATURE, str(scan_id), len(rows)
            )  # QuotaExceeded -> 402, nothing is created
            await db.execute(
                text(
                    "INSERT INTO scan_jobs (id, organization_id, created_by, start_url, mode, max_pages, standards, project_id, parent_scan_id) "
                    "VALUES (:i, :o, :u, :url, 'pages', :n, :s, :pr, :par)"
                ),
                {
                    "i": scan_id,
                    "o": p.org_id,
                    "u": p.user_id,
                    "url": rows[0].url,
                    "n": len(rows),
                    "s": standards,
                    "pr": project_id,
                    "par": parent,
                },
            )
            for pos, r in enumerate(rows):
                await db.execute(
                    text(
                        "INSERT INTO scan_job_pages (id, organization_id, scan_id, project_page_id, url, position) "
                        "VALUES (gen_random_uuid(), :o, :s, :pp, :u, :pos)"
                    ),
                    {
                        "o": p.org_id,
                        "s": scan_id,
                        "pp": getattr(r, "id", None),
                        "u": r.url,
                        "pos": pos,
                    },
                )
            db.add(
                AuditLog(
                    organization_id=p.org_id,
                    actor_user_id=p.user_id,
                    action="project.audit_started",
                    detail={
                        "project_id": str(project_id),
                        "scan_id": str(scan_id),
                        "pages": len(rows),
                        "rerun_of": str(parent) if parent else None,
                    },
                )
            )
    except billing.QuotaExceeded as e:
        if e.code == "quota_exceeded" and e.extra.get("limit") is not None:
            await notify.notify_quota_reached(
                p.org_id, e.extra["used"], e.extra["limit"], str(billing.period_start())
            )
        raise
    try:
        celery_app.send_task("web.scan", args=[str(p.org_id), str(scan_id)], queue="web")
    except Exception:  # noqa: BLE001
        await fail_scan(
            p.org_id, scan_id, "queue_unavailable",
            "We could not start the audit. Your credits were returned. Try again shortly.",
            system_fault=True, email=False,
        )  # fmt: skip
        raise problem(
            503,
            "We could not start the audit right now. Please try again shortly.",
            code="queue_unavailable",
        ) from None
    return {
        "id": str(scan_id),
        "status": "QUEUED",
        "pages": len(rows),
        "credits_reserved": len(rows),
    }


@router.post("/projects/{project_id}/audits", status_code=status.HTTP_202_ACCEPTED)
async def start_audit(
    project_id: uuid.UUID, body: PageIds, p: Principal = Depends(current_principal)
):
    """Audit exactly the chosen pages."""
    await ensure_flag("projects", p)
    async with psession(p) as db:
        project, _ = await load_project(db, p, project_id, "contributor")
        rows, skipped = await _resolve(db, project_id, body.page_ids)
        plan = await _plan(db, p, project, rows, skipped)
    standards = _check_standards(body.standards, project.standards)
    for prob in plan["problems"]:
        if prob["code"] in ("no_pages", "too_many_pages"):
            raise problem(422, prob["detail"], "page_ids", code=prob["code"])
        if prob["code"] == "domain_not_verified":
            raise problem(
                403, prob["detail"], "page_ids", code="domain_not_verified", host=project.host
            )
    return await begin_audit(p, project_id, project, rows, standards, None)


# --- re-running what failed -----------------------------------------------------------------------------------------------------------
async def _failed(db, scan_id: uuid.UUID):
    job = (
        await db.execute(
            text("SELECT id, mode, status, project_id, standards FROM scan_jobs WHERE id=:i"),
            {"i": scan_id},
        )
    ).first()
    if job is None:
        raise problem(404, "We could not find that audit.")
    if job.mode != "pages" or job.project_id is None:
        raise problem(
            409,
            "Only an audit of chosen pages in a project can be re-run this way.",
            code="not_a_pages_audit",
        )
    if job.status in ("QUEUED", "RUNNING"):
        raise problem(409, "This audit is still running.", code="scan_running")
    rows = (
        await db.execute(
            text(
                "SELECT jp.project_page_id AS id, jp.url, pp.title FROM scan_job_pages jp "
                "LEFT JOIN project_pages pp ON pp.id = jp.project_page_id "
                "WHERE jp.scan_id=:i AND NOT EXISTS (SELECT 1 FROM scan_pages sp WHERE sp.scan_id = jp.scan_id AND sp.url = jp.url AND sp.status = 'OK') "
                "ORDER BY jp.position"
            ),
            {"i": scan_id},
        )
    ).all()
    return job, rows


@router.get("/scans/{scan_id}/failed-pages")
async def failed_pages(scan_id: uuid.UUID, p: Principal = Depends(current_principal)):
    """The pages of an audit that have no result, with what re-running them would cost."""
    await ensure_flag("projects", p)
    await ensure_scan_visible(p, scan_id)
    async with psession(p) as db:
        job, rows = await _failed(db, scan_id)
        project, _ = await load_project(db, p, job.project_id, "contributor")
        plan = await _plan(db, p, project, list(rows), [])
    return plan | {"page_list": [{"url": r.url, "title": r.title} for r in rows[:50]]}


@router.post("/scans/{scan_id}/rerun", status_code=status.HTTP_202_ACCEPTED)
async def rerun_failed(scan_id: uuid.UUID, p: Principal = Depends(current_principal)):
    """A new audit of the pages that have no result, linked to this one and priced the same way."""
    await ensure_flag("projects", p)
    await ensure_scan_visible(p, scan_id)
    async with psession(p) as db:
        job, rows = await _failed(db, scan_id)
        project, _ = await load_project(db, p, job.project_id, "contributor")
        plan = await _plan(db, p, project, list(rows), [])
    if not rows:
        raise problem(409, "Every page of this audit has a result.", code="nothing_to_rerun")
    for prob in plan["problems"]:
        if prob["code"] == "too_many_pages":
            raise problem(422, prob["detail"], code=prob["code"])
        if prob["code"] == "domain_not_verified":
            raise problem(403, prob["detail"], code="domain_not_verified", host=project.host)
    return await begin_audit(p, job.project_id, project, list(rows), list(job.standards), scan_id)
