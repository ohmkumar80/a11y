# ruff: noqa: S608  (the only text put into the SQL is this module's own constants; every value is a bound parameter)
"""Pages and discovery for a project (ADR 0031, PROJECT_PLAN 3.25 slice B).

A discovery run is a cheap crawl that finds pages without running any accessibility engine and without an audit credit. The page list
follows the project's visibility (row-level security through the project); the role checks are the same as for the rest of the project:
viewers read, contributors find pages, add pages and exclude them."""

import uuid
from datetime import timedelta

from a11y_core import billing
from a11y_core.celery_app import celery_app
from a11y_core.config import definitions as _definitions  # noqa: F401
from a11y_core.config import get_config
from a11y_core.models import AuditLog
from a11y_core.site_urls import (
    excluded_by,
    is_asset,
    normalise_url,
    parse_csv_urls,
    same_site,
    section_of,
)
from a11y_core.ssrf import BlockedTarget, check_url, parse_url
from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import text

from ..deps import current_principal, ensure_flag
from ..projects import domain_verified, load_project, problem, psession
from ..security import Principal

router = APIRouter(prefix="/projects", tags=["projects"])
MAX_IMPORT_BYTES = 1024 * 1024
MAX_ADD = 1000

# What a person sees about a page, from the columns we store. Order matters: the first match wins.
STATE_SQL = """CASE
  WHEN removed_at IS NOT NULL THEN 'removed'
  WHEN excluded THEN 'excluded'
  WHEN error_code IN ('robots', 'blocked') THEN 'blocked'
  WHEN error_code IS NOT NULL THEN 'error'
  WHEN redirect_to IS NOT NULL THEN 'redirect'
  WHEN http_status IS NULL THEN 'unchecked'
  ELSE 'ok' END"""
STATES = ("ok", "redirect", "error", "blocked", "excluded", "removed", "unchecked")
SORTS = {
    "address": "url",
    "title": "lower(coalesce(title, ''))",
    "section": "section",
    "depth": "depth NULLS LAST",
    "seen": "last_seen DESC NULLS LAST",
    "added": "first_seen DESC",
}


def _run_json(r) -> dict:
    return {
        "id": str(r.id),
        "status": r.status,
        "max_pages": r.max_pages,
        "max_depth": r.max_depth,
        "verified": r.verified,
        "pages_found": r.pages_found,
        "pages_new": r.pages_new,
        "pages_removed": r.pages_removed,
        "pages_changed": r.pages_changed,
        "capped": r.capped,
        "sources": r.sources,
        "error_code": r.error_code,
        "error_detail": r.error_detail,
        "created_at": r.created_at,
        "started_at": r.started_at,
        "finished_at": r.finished_at,
    }


# --- discovery runs ----------------------------------------------------------------------------------------------------------
@router.post("/{project_id}/discovery", status_code=status.HTTP_202_ACCEPTED)
async def start_discovery(project_id: uuid.UUID, p: Principal = Depends(current_principal)):
    await ensure_flag("projects", p)
    async with psession(p) as db:
        row, _ = await load_project(db, p, project_id, "contributor")
        if not row.base_url:
            raise problem(
                422, "This project has no site address, so there is nothing to look through."
            )
        sub = await billing.require_writable(db)
        plan_id = sub.plan_id
        ent = await billing.entitlement(db, plan_id, "pages_per_project")
        verified = await domain_verified(db, row.host)
        indexed = (
            await db.execute(
                text(
                    "SELECT count(*) FROM project_pages WHERE project_id=:p AND removed_at IS NULL"
                ),
                {"p": project_id},
            )
        ).scalar_one()
    limits = (
        await get_config().effective("discovery.limits", org_id=p.org_id, plan_id=plan_id)
    ).value
    if not limits.enabled:
        raise problem(
            403,
            "Finding pages is switched off for your account at the moment.",
            code="feature_disabled",
        )
    if not ent.enabled:
        raise billing.FeatureNotInPlan(
            "Your plan does not include page discovery.",
            feature="pages_per_project",
            upgrade_url=billing.UPGRADE_PATH,
        )
    cap = limits.max_pages_cap if ent.limit is None else min(limits.max_pages_cap, ent.limit)
    if not verified:
        cap = min(cap, limits.unverified_pages)
    depth = min(limits.max_depth_cap, int((row.crawl_settings or {}).get("max_depth") or 3))
    try:
        await check_url(row.base_url)
    except BlockedTarget as e:
        raise problem(422, e.message, "url", code=e.code) from None

    run_id = uuid.uuid4()
    async with psession(p) as db:
        await billing.require_writable(
            db, lock=True
        )  # serialises starts per organisation, so the limits below cannot be raced past
        active = (
            await db.execute(
                text(
                    "SELECT id FROM discovery_runs WHERE project_id=:p AND status IN ('QUEUED','RUNNING') LIMIT 1"
                ),
                {"p": project_id},
            )
        ).first()
        if active:
            raise problem(
                409,
                "A search for pages is already running for this project.",
                code="discovery_running",
                run_id=str(active.id),
            )
        running = (
            await db.execute(
                text("SELECT count(*) FROM discovery_runs WHERE status IN ('QUEUED','RUNNING')")
            )
        ).scalar_one()
        if running >= limits.max_concurrent_per_org:
            raise _slow_down(
                "Other projects are being searched right now. Wait for one to finish.",
                "too_many_discoveries",
                30,
            )
        last_hour = (
            await db.execute(
                text(
                    "SELECT count(*) FROM discovery_runs WHERE created_at > now() - interval '1 hour'"
                )
            )
        ).scalar_one()
        if last_hour >= limits.runs_per_hour:
            raise _slow_down(
                f"You can look for pages {limits.runs_per_hour} times an hour. Try again later.",
                "discovery_rate_limited",
                600,
            )
        recent = (
            await db.execute(
                text(
                    "SELECT created_at FROM discovery_runs WHERE project_id=:p AND created_at > now() - CAST(:w AS interval) LIMIT 1"
                ),
                {"p": project_id, "w": timedelta(minutes=limits.cooldown_minutes)},
            )
        ).first()
        if recent:
            raise _slow_down(
                f"This project was searched a moment ago. Wait {limits.cooldown_minutes} "
                f"{'minute' if limits.cooldown_minutes == 1 else 'minutes'} between searches.",
                "discovery_cooldown",
                60,
            )
        await db.execute(
            text(
                "INSERT INTO discovery_runs (id, organization_id, project_id, requested_by, max_pages, max_depth, verified) "
                "VALUES (:i, :o, :p, :u, :m, :d, :v)"
            ),
            {
                "i": run_id,
                "o": p.org_id,
                "p": project_id,
                "u": p.user_id,
                "m": cap,
                "d": depth,
                "v": verified,
            },
        )
        db.add(
            AuditLog(
                organization_id=p.org_id,
                actor_user_id=p.user_id,
                action="project.discovery",
                detail={
                    "project_id": str(project_id),
                    "run_id": str(run_id),
                    "max_pages": cap,
                    "verified": verified,
                },
            )
        )
    try:
        celery_app.send_task("web.discover", args=[str(p.org_id), str(run_id)], queue="web")
    except Exception:  # noqa: BLE001
        async with psession(p) as db:
            await db.execute(
                text(
                    "UPDATE discovery_runs SET status='FAILED', error_code='queue_unavailable', finished_at=now(), "
                    "error_detail='We could not start the search. Try again shortly.' WHERE id=:i"
                ),
                {"i": run_id},
            )
        raise problem(
            503,
            "We could not start the search right now. Please try again shortly.",
            code="queue_unavailable",
        ) from None
    return {
        "id": str(run_id),
        "status": "QUEUED",
        "max_pages": cap,
        "verified": verified,
        "already_indexed": indexed,
        "limited_because_unverified": (not verified) and cap == limits.unverified_pages,
    }


def _slow_down(detail: str, code: str, retry: int):
    e = problem(429, detail, code=code)
    e.headers = {"Retry-After": str(retry)}
    return e


@router.get("/{project_id}/discovery")
async def discovery_status(project_id: uuid.UUID, p: Principal = Depends(current_principal)):
    """The run in progress (if any), the last one that finished, and the few before it."""
    await ensure_flag("projects", p)
    async with psession(p) as db:
        row, _ = await load_project(db, p, project_id, allow_archived=True)
        runs = (
            await db.execute(
                text(
                    "SELECT * FROM discovery_runs WHERE project_id=:p ORDER BY created_at DESC LIMIT 6"
                ),
                {"p": project_id},
            )
        ).all()
        latest_ok = (
            await db.execute(
                text(
                    "SELECT diff FROM discovery_runs WHERE project_id=:p AND status='SUCCEEDED' ORDER BY finished_at DESC LIMIT 1"
                ),
                {"p": project_id},
            )
        ).first()
        verified = await domain_verified(db, row.host)
    active = next((r for r in runs if r.status in ("QUEUED", "RUNNING")), None)
    last = next((r for r in runs if r.status in ("SUCCEEDED", "FAILED")), None)
    return {
        "verified": verified,
        "active": _run_json(active) if active else None,
        "last": (
            _run_json(last)
            | {
                "diff": latest_ok.diff
                if latest_ok and last and last.status == "SUCCEEDED"
                else None
            }
        )
        if last
        else None,
        "history": [_run_json(r) for r in runs],
    }


def page_filter(
    project_id: uuid.UUID,
    q: str | None,
    section: str | None,
    template: str | None,
    state: str | None,
    source: str | None,
) -> tuple[str, dict]:
    """The WHERE clause (and its parameters) that the page list and "select all matching" share, so they always agree."""
    where, params = ["project_id = :p"], {"p": project_id}
    if q:
        where.append("(url ILIKE :q OR title ILIKE :q)")
        params["q"] = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    if section is not None:
        where.append("section = :section")
        params["section"] = "" if section == "(home)" else section
    if template:
        where.append("template_key = :template")
        params["template"] = template
    if source:
        where.append("source = :source")
        params["source"] = source
    if state == "new":
        where.append(
            "first_seen >= (SELECT started_at FROM discovery_runs WHERE project_id=:p AND status='SUCCEEDED' ORDER BY finished_at DESC LIMIT 1)"
        )
    elif state:
        where.append(f"({STATE_SQL}) = :state")
        params["state"] = state
    if state != "removed" and state != "new":
        where.append("removed_at IS NULL")  # pages that left the site are hidden unless asked for
    return " AND ".join(where), params


# --- the page list -----------------------------------------------------------------------------------------------------------
@router.get("/{project_id}/pages")
async def list_pages(
    project_id: uuid.UUID,
    q: str | None = Query(None, max_length=200),
    section: str | None = Query(None, max_length=120),
    template: str | None = Query(None, max_length=16),
    state: str | None = Query(
        None, pattern="^(ok|redirect|error|blocked|excluded|removed|unchecked|new)$"
    ),
    source: str | None = Query(None, pattern="^(sitemap|link|manual|csv)$"),
    sort: str = Query("address", pattern="^(address|title|section|depth|seen|added)$"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    p: Principal = Depends(current_principal),
):
    await ensure_flag("projects", p)
    w, params = page_filter(project_id, q, section, template, state, source)
    params |= {"l": limit, "o": offset}
    async with psession(p) as db:
        await load_project(db, p, project_id, allow_archived=True)
        rows = (
            await db.execute(
                text(
                    f"WITH pg AS (SELECT *, ({STATE_SQL}) AS state FROM project_pages WHERE {w} ORDER BY {SORTS[sort]}, url LIMIT :l OFFSET :o) "
                    "SELECT pg.*, lr.scanned_at AS last_scanned_at, lr.issues AS last_issues FROM pg "
                    "LEFT JOIN LATERAL (SELECT sp.scanned_at, (SELECT count(*) FROM scan_findings f WHERE f.page_id = sp.id AND f.kind = 'violation') AS issues "
                    "FROM scan_pages sp JOIN scan_jobs j ON j.id = sp.scan_id WHERE j.project_id = pg.project_id AND j.status = 'SUCCEEDED' "
                    "AND sp.url = pg.url ORDER BY sp.scanned_at DESC LIMIT 1) lr ON true ORDER BY "
                    + SORTS[sort]
                    + ", pg.url"
                ),
                params,
            )
        ).all()
        total = (
            await db.execute(text(f"SELECT count(*) FROM project_pages WHERE {w}"), params)
        ).scalar_one()
        base = {"p": project_id}
        counts = {
            r.state: r.n
            for r in (
                await db.execute(
                    text(
                        f"SELECT ({STATE_SQL}) AS state, count(*) AS n FROM project_pages WHERE project_id=:p GROUP BY 1"
                    ),
                    base,
                )
            ).all()
        }
        sections = (
            await db.execute(
                text(
                    "SELECT section, count(*) AS n FROM project_pages WHERE project_id=:p AND removed_at IS NULL GROUP BY section ORDER BY n DESC, section LIMIT 200"
                ),
                base,
            )
        ).all()
        templates = (
            await db.execute(
                text(
                    "SELECT template_key, count(*) AS n, min(url) AS sample, (array_agg(title ORDER BY url) FILTER (WHERE title IS NOT NULL))[1] AS sample_title, "
                    "count(DISTINCT section) AS sections FROM project_pages WHERE project_id=:p AND removed_at IS NULL AND template_key IS NOT NULL "
                    "GROUP BY template_key ORDER BY n DESC, template_key LIMIT 100"
                ),
                base,
            )
        ).all()
    return {
        "total": total,
        "pages": [
            {
                "id": str(r.id),
                "url": r.url,
                "canonical_url": r.canonical_url,
                "title": r.title,
                "section": r.section,
                "template_key": r.template_key,
                "http_status": r.http_status,
                "error_code": r.error_code,
                "error_detail": r.error_detail,
                "redirect_to": r.redirect_to,
                "depth": r.depth,
                "source": r.source,
                "state": r.state,
                "excluded": r.excluded,
                "excluded_by": r.excluded_by,
                "first_seen": r.first_seen,
                "last_seen": r.last_seen,
                "removed_at": r.removed_at,
                "last_audited_at": r.last_scanned_at,
                "last_issues": r.last_issues,
            }
            for r in rows
        ],
        "counts": {k: counts.get(k, 0) for k in STATES}
        | {"all": sum(v for k, v in counts.items() if k != "removed")},
        "sections": [{"section": s.section, "pages": s.n} for s in sections],
        "templates": [
            {
                "key": t.template_key,
                "pages": t.n,
                "sample_url": t.sample,
                "sample_title": t.sample_title,
                "sections": t.sections,
            }
            for t in templates
        ],
    }


# --- adding and excluding pages ----------------------------------------------------------------------------------------------
class AddPagesIn(BaseModel):
    urls: list[str] = Field(min_length=1, max_length=MAX_ADD)


async def _add(p: Principal, project_id: uuid.UUID, raw: list[str], source: str) -> dict:
    async with psession(p) as db:
        row, _ = await load_project(db, p, project_id, "contributor")
        if not row.base_url:
            raise problem(422, "This project has no site address.")
        sub = await billing.require_writable(db, lock=True)
        ent = await billing.entitlement(db, sub.plan_id, "pages_per_project")
        limits = (
            await get_config().effective("discovery.limits", org_id=p.org_id, plan_id=sub.plan_id)
        ).value
        verified = await domain_verified(db, row.host)
        cap = limits.max_pages_cap if ent.limit is None else min(limits.max_pages_cap, ent.limit)
        if not verified:
            cap = min(cap, limits.unverified_pages)
        indexed = (
            await db.execute(
                text(
                    "SELECT count(*) FROM project_pages WHERE project_id=:p AND removed_at IS NULL"
                ),
                {"p": project_id},
            )
        ).scalar_one()
        added, existing, rejected, seen = 0, 0, [], set()
        for original in raw:
            shown = original[:300]
            n = normalise_url(original)
            if n is None:
                rejected.append(
                    {
                        "url": shown,
                        "reason": "That is not a web address (it must start with http:// or https://).",
                    }
                )
                continue
            if n in seen:
                continue
            seen.add(n)
            if not same_site(n, row.base_url):
                rejected.append({"url": shown, "reason": f"That address is not on {row.host}."})
                continue
            try:
                parse_url(n)
            except BlockedTarget as e:
                rejected.append({"url": shown, "reason": e.message})
                continue
            if is_asset(n):
                rejected.append({"url": shown, "reason": "That address is a file, not a web page."})
                continue
            found = (
                await db.execute(
                    text("SELECT id, removed_at FROM project_pages WHERE project_id=:p AND url=:u"),
                    {"p": project_id, "u": n},
                )
            ).first()
            if found and found.removed_at is None:
                existing += 1
                continue
            if indexed >= cap:
                reason = (
                    f"Your plan allows {cap} pages in a project."
                    if verified or cap != limits.unverified_pages
                    else f"Up to {cap} pages can be added until you verify {row.host} in the project settings."
                )
                rejected.append({"url": shown, "reason": reason})
                continue
            if found:  # it left the site earlier: it is back, by hand now
                await db.execute(
                    text(
                        "UPDATE project_pages SET removed_at=NULL, source=:s, last_seen=now() WHERE id=:i"
                    ),
                    {"s": source, "i": found.id},
                )
            else:
                await db.execute(
                    text(
                        "INSERT INTO project_pages (id, organization_id, project_id, url, section, source, last_seen) "
                        "VALUES (gen_random_uuid(), :o, :p, :u, :s, :src, now())"
                    ),
                    {"o": p.org_id, "p": project_id, "u": n, "s": section_of(n), "src": source},
                )
            indexed += 1
            added += 1
        if added:
            db.add(
                AuditLog(
                    organization_id=p.org_id,
                    actor_user_id=p.user_id,
                    action="project.pages_added",
                    detail={"project_id": str(project_id), "added": added, "source": source},
                )
            )
    return {
        "added": added,
        "already_in_list": existing,
        "rejected": rejected[:100],
        "rejected_count": len(rejected),
        "note": "Added pages are checked the next time you look for pages." if added else None,
    }


@router.post("/{project_id}/pages")
async def add_pages(
    project_id: uuid.UUID, body: AddPagesIn, p: Principal = Depends(current_principal)
):
    await ensure_flag("projects", p)
    return await _add(p, project_id, body.urls, "manual")


@router.post("/{project_id}/pages/import")
async def import_pages(
    project_id: uuid.UUID, request: Request, p: Principal = Depends(current_principal)
):
    """A CSV (or a plain list, one address per line) sent as the raw request body."""
    await ensure_flag("projects", p)
    data = await request.body()
    if not data:
        raise problem(422, "The file is empty.", "file")
    if len(data) > MAX_IMPORT_BYTES:
        raise problem(422, "The file is larger than 1 MB.", "file")
    urls = parse_csv_urls(data.decode("utf-8-sig", "replace"), limit=MAX_ADD * 5)
    if not urls:
        raise problem(422, "We could not find any web addresses in that file.", "file")
    return await _add(p, project_id, urls[: MAX_ADD * 5], "csv")


class PagePatch(BaseModel):
    excluded: bool


@router.patch("/{project_id}/pages/{page_id}")
async def exclude_page(
    project_id: uuid.UUID,
    page_id: uuid.UUID,
    body: PagePatch,
    p: Principal = Depends(current_principal),
):
    """Exclude a page from audits, or include it again. Excluded pages stay in the list."""
    await ensure_flag("projects", p)
    async with psession(p) as db:
        await load_project(db, p, project_id, "contributor")
        r = (
            await db.execute(
                text(
                    "UPDATE project_pages SET excluded=:x, excluded_by=CASE WHEN :x THEN 'manual' ELSE NULL END "
                    "WHERE id=:i AND project_id=:p RETURNING id, url"
                ),
                {"x": body.excluded, "i": page_id, "p": project_id},
            )
        ).first()
        if r is None:
            raise problem(404, "We could not find that page.")
    return {"id": str(r.id), "excluded": body.excluded}


async def apply_exclusions(db, project_id: uuid.UUID, patterns: list[str]) -> int:
    """After the project's exclude patterns change: pages that match are excluded (by pattern), pages that were excluded only by
    an earlier pattern and no longer match are included again. Pages excluded by hand are left alone."""
    rows = (
        await db.execute(
            text(
                "SELECT id, url, excluded, excluded_by FROM project_pages WHERE project_id=:p AND (excluded_by IS NULL OR excluded_by='pattern')"
            ),
            {"p": project_id},
        )
    ).all()
    changed = 0
    for r in rows:
        match = excluded_by(r.url, patterns)
        if match and not r.excluded:
            await db.execute(
                text("UPDATE project_pages SET excluded=true, excluded_by='pattern' WHERE id=:i"),
                {"i": r.id},
            )
            changed += 1
        elif not match and r.excluded and r.excluded_by == "pattern":
            await db.execute(
                text("UPDATE project_pages SET excluded=false, excluded_by=NULL WHERE id=:i"),
                {"i": r.id},
            )
            changed += 1
    return changed
