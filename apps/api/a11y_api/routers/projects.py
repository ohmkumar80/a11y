# ruff: noqa: S608  (the only text put into the SQL is this module's own constants and column names chosen from a fixed list; every value is a bound parameter)
"""Projects (ADR 0030, PROJECT_PLAN 3.25 slice A): one site with its defaults, its people and its audits.

Row-level security decides which projects a person can see; ``a11y_api.projects`` adds the role inside a project. Every handler runs
as the person (``psession``), so the visibility rule applies. Changes are written to the audit log as ``project.*`` and shown on the
project's activity list."""

import json
import re
import uuid
from urllib.parse import urldefrag, urlsplit

from a11y_core import billing, sr_summary
from a11y_core.models import AuditLog
from a11y_core.rules import get_registry
from a11y_core.ssrf import BlockedTarget, parse_url
from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text

from ..deps import current_principal, ensure_flag, flag_on, require_company_admin
from ..projects import (
    RANK,
    check_project_limit,
    domain_verified,
    host_variants,
    is_org_admin,
    load_project,
    problem,
    psession,
)
from ..security import Principal
from .project_pages import apply_exclusions
from .scans import DEFAULT_STANDARD, _scan_json

router = APIRouter(prefix="/projects", tags=["projects"])
MAX_LOGO = 256 * 1024
MAGIC = {b"\x89PNG\r\n\x1a\n": "image/png", b"\xff\xd8\xff": "image/jpeg"}
VISIBILITY = "^(organisation|members)$"
ROLE = "^(manager|contributor|viewer)$"


# --- shapes ----------------------------------------------------------------------------------------------------------------------
class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    type: str = Field("website", pattern="^(website|documents)$")
    url: str | None = Field(
        None, max_length=2048, description="The site address; a documents project has none"
    )
    visibility: str = Field("organisation", pattern=VISIBILITY)

    @field_validator("name")
    @classmethod
    def _trim(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("Enter a name.")
        return v


class CrawlSettings(BaseModel):
    """Defaults for page discovery and crawls (used from slice B). Stored now so nobody enters them again later."""

    max_depth: int = Field(3, ge=1, le=10)
    exclude: list[str] = Field(default_factory=list, max_length=100)
    politeness_delay_ms: int = Field(250, ge=0, le=5000)

    @field_validator("exclude")
    @classmethod
    def _patterns(cls, v: list[str]) -> list[str]:
        out = []
        for x in v:
            x = x.strip()
            if not x or len(x) > 200:
                raise ValueError("Each pattern must be 1 to 200 characters.")
            out.append(x)
        return out


class ProductInfo(BaseModel):
    """What the VPAT cover says about the product."""

    name: str = Field("", max_length=200)
    version: str = Field("", max_length=60)
    contact: str = Field("", max_length=320)
    vendor: str = Field("", max_length=200)


class Branding(BaseModel):
    report_title: str = Field("", max_length=120)
    organisation_name: str = Field("", max_length=200)


class ProjectPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=120)
    visibility: str | None = Field(None, pattern=VISIBILITY)
    standards: list[str] | None = Field(None, min_length=1, max_length=8)
    crawl_settings: CrawlSettings | None = None
    product_info: ProductInfo | None = None
    branding: Branding | None = None


class MemberIn(BaseModel):
    user_id: uuid.UUID
    role: str = Field(pattern=ROLE)


class MembersIn(BaseModel):
    members: list[MemberIn] = Field(max_length=500)


# --- helpers ---------------------------------------------------------------------------------------------------------------------
def _slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return (s or "project")[:100]


def _audit(db, p: Principal, action: str, project_id: uuid.UUID, **detail) -> None:
    db.add(
        AuditLog(
            organization_id=p.org_id,
            actor_user_id=p.user_id,
            action=action,
            detail={"project_id": str(project_id), **detail},
        )
    )


def _attention(critical: int, serious: int, total: int, has_audit: bool) -> str:
    """Words the screens use for the health summary. Never "compliant": automation cannot test everything."""
    if not has_audit:
        return "none_yet"
    if critical:
        return "critical"
    if serious:
        return "serious"
    return "minor_only" if total else "none_found"


def _project_json(r, role: str | None = None) -> dict:
    out = {
        "id": str(r.id),
        "name": r.name,
        "slug": r.slug,
        "type": r.type,
        "url": r.base_url,
        "host": r.host,
        "standards": r.standards,
        "crawl_settings": r.crawl_settings,
        "product_info": r.product_info,
        "branding": r.branding,
        "has_logo": r.has_logo,
        "visibility": r.visibility,
        "archived": r.archived_at is not None,
        "archived_at": r.archived_at,
        "created_at": r.created_at,
        "updated_at": r.updated_at,
        "role": role,
    }
    return out


LIST_SQL = """
SELECT p.id, p.name, p.slug, p.type, p.base_url, p.host, p.standards, p.crawl_settings, p.product_info, p.branding,
       p.visibility, p.archived_at, p.created_at, p.updated_at, (p.logo IS NOT NULL) AS has_logo,
       m.role AS my_role,
       (SELECT count(*) FROM project_members x WHERE x.project_id = p.id) AS member_count,
       (SELECT count(*) FROM scan_jobs a WHERE a.project_id = p.id) AS audit_count,
       (SELECT count(*) FROM documents d WHERE d.project_id = p.id AND d.status <> 'DELETED') AS document_count,
       ls.id AS last_audit_id, ls.finished_at AS last_audit_at, ls.pages_scanned AS last_audit_pages,
       coalesce(c.critical, 0) AS critical, coalesce(c.serious, 0) AS serious,
       coalesce(c.moderate, 0) AS moderate, coalesce(c.minor, 0) AS minor, coalesce(c.total, 0) AS total
FROM projects p
LEFT JOIN project_members m ON m.project_id = p.id AND m.user_id = :me
LEFT JOIN LATERAL (
    SELECT j.id, j.finished_at, j.pages_scanned FROM scan_jobs j
    WHERE j.project_id = p.id AND j.status = 'SUCCEEDED' ORDER BY j.finished_at DESC NULLS LAST LIMIT 1) ls ON true
LEFT JOIN LATERAL (
    SELECT count(*) FILTER (WHERE f.severity = 'critical') AS critical, count(*) FILTER (WHERE f.severity = 'serious') AS serious,
           count(*) FILTER (WHERE f.severity = 'moderate') AS moderate, count(*) FILTER (WHERE f.severity = 'minor') AS minor,
           count(*) AS total
    FROM scan_findings f WHERE f.scan_id = ls.id AND f.kind = 'violation') c ON true
"""


def _list_json(r, admin: bool) -> dict:
    role = (
        "manager"
        if admin
        else (r.my_role or ("viewer" if r.visibility == "organisation" else None))
    )
    return {
        **_project_json(r, role),
        "member_count": r.member_count,
        "audit_count": r.audit_count,
        "document_count": r.document_count,
        "health": {
            "attention": _attention(r.critical, r.serious, r.total, r.last_audit_id is not None),
            "last_audit_id": str(r.last_audit_id) if r.last_audit_id else None,
            "last_audit_at": r.last_audit_at,
            "pages_audited": r.last_audit_pages,
            "issues": {
                "critical": r.critical,
                "serious": r.serious,
                "moderate": r.moderate,
                "minor": r.minor,
                "total": r.total,
            },
        },
    }


# --- list, create, read ----------------------------------------------------------------------------------------------------------
@router.get("")
async def list_projects(
    archived: str = Query("no", pattern="^(no|yes|all)$"),
    p: Principal = Depends(current_principal),
):
    await ensure_flag("projects", p)
    where = {
        "no": "WHERE p.archived_at IS NULL",
        "yes": "WHERE p.archived_at IS NOT NULL",
        "all": "",
    }[archived]
    async with psession(p) as db:
        rows = (
            await db.execute(
                text(f"{LIST_SQL} {where} ORDER BY lower(p.name), p.created_at"), {"me": p.user_id}
            )
        ).all()
    return {
        "can_create": is_org_admin(p),
        "projects": [_list_json(r, is_org_admin(p)) for r in rows],
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_project(body: ProjectIn, p: Principal = Depends(require_company_admin)):
    await ensure_flag("projects", p)
    base_url = host = None
    if body.type == "website":
        if not (body.url or "").strip():
            raise problem(422, "Enter the site address, for example https://example.com.", "url")
        url = urldefrag(body.url.strip())[0]
        if "://" not in url:
            url = f"https://{url}"
        try:
            scheme, host, port = parse_url(url)
        except BlockedTarget as e:
            raise problem(422, e.message, "url", code=e.code) from None
        parts = urlsplit(url)
        default_port = 443 if scheme == "https" else 80
        base_url = (
            f"{scheme}://{host}{'' if port == default_port else f':{port}'}{parts.path.rstrip('/')}"
        )
    pid = uuid.uuid4()
    async with psession(p) as db:
        sub = await billing.require_writable(db, lock=True)
        await check_project_limit(db, sub.plan_id)
        base = _slugify(body.name)
        taken = {
            r[0]
            for r in (
                await db.execute(
                    text("SELECT slug FROM projects WHERE slug = :b OR slug LIKE :l"),
                    {"b": base, "l": base + "-%"},
                )
            ).all()
        }
        slug, n = base, 1
        while slug in taken or slug == "quick-checks":
            n += 1
            slug = f"{base}-{n}"
        await db.execute(
            text(
                "INSERT INTO projects (id, organization_id, name, slug, type, base_url, host, standards, visibility, created_by) "
                "VALUES (:i, :o, :n, :s, :ty, :u, :h, :st, :v, :c)"
            ),
            {
                "i": pid,
                "o": p.org_id,
                "n": body.name,
                "s": slug,
                "ty": body.type,
                "u": base_url,
                "h": host,
                "st": [DEFAULT_STANDARD],
                "v": body.visibility,
                "c": p.user_id,
            },
        )
        _audit(
            db, p, "project.create", pid, name=body.name, visibility=body.visibility, type=body.type
        )
    return {"id": str(pid), "slug": slug}


@router.get("/{project_id}")
async def get_project(project_id: uuid.UUID, p: Principal = Depends(current_principal)):
    await ensure_flag("projects", p)
    async with psession(p) as db:
        row, role = await load_project(db, p, project_id, allow_archived=True)
        one = (
            await db.execute(
                text(f"{LIST_SQL} WHERE p.id = :i"), {"me": p.user_id, "i": project_id}
            )
        ).first()
    return _list_json(one, is_org_admin(p)) | {"role": role}


@router.patch("/{project_id}")
async def update_project(
    project_id: uuid.UUID, body: ProjectPatch, p: Principal = Depends(current_principal)
):
    await ensure_flag("projects", p)
    changes = body.model_dump(exclude_none=True)
    if not changes:
        raise problem(422, "Nothing to change.")
    if body.standards:
        unknown = [s for s in body.standards if s not in get_registry().standards]
        if unknown:
            raise problem(422, f"Unknown standard {unknown[0]}.", "standards")
    async with psession(p) as db:
        await load_project(db, p, project_id, "manager")
        sets, params = [], {"i": project_id}
        for key in ("name", "visibility", "standards"):
            if key in changes:
                sets.append(f"{key} = :{key}")
                params[key] = changes[key]
        for key in ("crawl_settings", "product_info", "branding"):
            if key in changes:
                sets.append(f"{key} = CAST(:{key} AS jsonb)")
                params[key] = json.dumps(changes[key])
        await db.execute(
            text(f"UPDATE projects SET {', '.join(sets)}, updated_at = now() WHERE id = :i"), params
        )
        if "crawl_settings" in changes:
            await apply_exclusions(db, project_id, changes["crawl_settings"].get("exclude", []))
        _audit(db, p, "project.update", project_id, fields=sorted(changes))
    return await get_project(project_id, p)


# --- archive and restore ---------------------------------------------------------------------------------------------------------
async def _set_archived(project_id: uuid.UUID, p: Principal, archive: bool) -> dict:
    await ensure_flag("projects", p)
    async with psession(p) as db:
        row, _ = await load_project(db, p, project_id, allow_archived=True)
        if row.slug == "quick-checks" and row.base_url is None and archive:
            raise problem(
                409, "The Quick checks project cannot be archived.", code="project_protected"
            )
        if (row.archived_at is not None) == archive:
            raise problem(
                409,
                "This project is already archived." if archive else "This project is not archived.",
                code="project_state",
            )
        if not archive:
            sub = await billing.require_writable(db, lock=True)
            await check_project_limit(db, sub.plan_id)
        await db.execute(
            text(
                "UPDATE projects SET archived_at = CASE WHEN :a THEN now() ELSE NULL END, updated_at = now() WHERE id = :i"
            ),
            {"a": archive, "i": project_id},
        )
        _audit(
            db, p, "project.archive" if archive else "project.restore", project_id, name=row.name
        )
    return await get_project(project_id, p)


@router.post("/{project_id}/archive")
async def archive_project(project_id: uuid.UUID, p: Principal = Depends(require_company_admin)):
    return await _set_archived(project_id, p, True)


@router.post("/{project_id}/restore")
async def restore_project(project_id: uuid.UUID, p: Principal = Depends(require_company_admin)):
    return await _set_archived(project_id, p, False)


# --- people ----------------------------------------------------------------------------------------------------------------------
@router.get("/{project_id}/members")
async def list_members(project_id: uuid.UUID, p: Principal = Depends(current_principal)):
    """The named people. A manager (or an administrator) also gets everyone in the organisation who could be added."""
    await ensure_flag("projects", p)
    async with psession(p) as db:
        row, role = await load_project(db, p, project_id, allow_archived=True)
        members = (
            await db.execute(
                text(
                    "SELECT m.user_id, m.role, u.email FROM project_members m JOIN users u ON u.id = m.user_id "
                    "WHERE m.project_id = :p ORDER BY lower(u.email)"
                ),
                {"p": project_id},
            )
        ).all()
        people = []
        if RANK[role] >= RANK["manager"]:
            people = (
                await db.execute(
                    text("SELECT id, email, role FROM users WHERE is_active ORDER BY lower(email)")
                )
            ).all()
    return {
        "visibility": row.visibility,
        "members": [{"user_id": str(m.user_id), "email": m.email, "role": m.role} for m in members],
        "people": [
            {"user_id": str(u.id), "email": u.email, "admin": u.role == "COMPANY_ADMIN"}
            for u in people
        ],
    }


@router.put("/{project_id}/members")
async def set_members(
    project_id: uuid.UUID, body: MembersIn, p: Principal = Depends(current_principal)
):
    """Replace the named people. ``projects.member_ids`` is updated in the same transaction (see migration 0028)."""
    await ensure_flag("projects", p)
    ids = [m.user_id for m in body.members]
    if len(set(ids)) != len(ids):
        raise problem(422, "Each person can be listed once.", "members")
    async with psession(p) as db:
        await load_project(db, p, project_id, "manager")
        if ids:
            found = {
                r[0]
                for r in (
                    await db.execute(
                        text(
                            "SELECT id FROM users WHERE is_active AND id = ANY(CAST(:ids AS uuid[]))"
                        ),
                        {"ids": ids},
                    )
                ).all()
            }
            missing = [i for i in ids if i not in found]
            if missing:
                raise problem(422, "One of those people is not in your organisation.", "members")
        before = {
            r.user_id: r.role
            for r in (
                await db.execute(
                    text("SELECT user_id, role FROM project_members WHERE project_id = :p"),
                    {"p": project_id},
                )
            ).all()
        }
        await db.execute(
            text("DELETE FROM project_members WHERE project_id = :p"), {"p": project_id}
        )
        for m in body.members:
            await db.execute(
                text(
                    "INSERT INTO project_members (id, organization_id, project_id, user_id, role, added_by) "
                    "VALUES (:i, :o, :p, :u, :r, :a)"
                ),
                {
                    "i": uuid.uuid4(),
                    "o": p.org_id,
                    "p": project_id,
                    "u": m.user_id,
                    "r": m.role,
                    "a": p.user_id,
                },
            )
        await db.execute(
            text(
                "UPDATE projects SET member_ids = CAST(:ids AS uuid[]), updated_at = now() WHERE id = :p"
            ),
            {"ids": ids, "p": project_id},
        )
        after = {m.user_id: m.role for m in body.members}
        _audit(
            db,
            p,
            "project.members",
            project_id,
            added=len(set(after) - set(before)),
            removed=len(set(before) - set(after)),
            role_changes=sum(1 for u in after if u in before and before[u] != after[u]),
        )
    return await list_members(project_id, p)


# --- logo ------------------------------------------------------------------------------------------------------------------------
@router.put("/{project_id}/logo", status_code=status.HTTP_204_NO_CONTENT)
async def put_logo(
    project_id: uuid.UUID, request: Request, p: Principal = Depends(current_principal)
):
    """The raw bytes of a PNG or JPEG, at most 256 KB. SVG is not accepted: it can carry script."""
    await ensure_flag("projects", p)
    data = await request.body()
    if not data or len(data) > MAX_LOGO:
        raise problem(422, "The logo must be a PNG or JPEG of at most 256 KB.", "logo")
    mime = next((m for sig, m in MAGIC.items() if data.startswith(sig)), None)
    if mime is None:
        raise problem(422, "The logo must be a PNG or JPEG.", "logo")
    async with psession(p) as db:
        await load_project(db, p, project_id, "manager")
        await db.execute(
            text("UPDATE projects SET logo = :b, logo_mime = :m, updated_at = now() WHERE id = :i"),
            {"b": data, "m": mime, "i": project_id},
        )
        _audit(db, p, "project.logo", project_id, change="set")


@router.delete("/{project_id}/logo", status_code=status.HTTP_204_NO_CONTENT)
async def delete_logo(project_id: uuid.UUID, p: Principal = Depends(current_principal)):
    await ensure_flag("projects", p)
    async with psession(p) as db:
        await load_project(db, p, project_id, "manager")
        await db.execute(
            text(
                "UPDATE projects SET logo = NULL, logo_mime = NULL, updated_at = now() WHERE id = :i"
            ),
            {"i": project_id},
        )
        _audit(db, p, "project.logo", project_id, change="removed")


@router.get("/{project_id}/logo")
async def get_logo(project_id: uuid.UUID, p: Principal = Depends(current_principal)):
    await ensure_flag("projects", p)
    async with psession(p) as db:
        await load_project(db, p, project_id, allow_archived=True)
        r = (
            await db.execute(
                text("SELECT logo, logo_mime FROM projects WHERE id = :i"), {"i": project_id}
            )
        ).first()
    if r is None or r.logo is None:
        raise problem(404, "This project has no logo.")
    return Response(
        bytes(r.logo),
        media_type=r.logo_mime,
        headers={"Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff"},
    )


# --- audits, overview, domain, activity ------------------------------------------------------------------------------------------
@router.get("/{project_id}/audits")
async def project_audits(
    project_id: uuid.UUID,
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
    p: Principal = Depends(current_principal),
):
    await ensure_flag("projects", p)
    with_sr = await flag_on("screen_reader_audit", p)
    async with psession(p) as db:
        await load_project(db, p, project_id, allow_archived=True)
        rows = (
            await db.execute(
                text(
                    "SELECT j.*, "
                    "(SELECT count(*) FROM scan_findings f WHERE f.scan_id = j.id AND f.kind = 'violation') AS failures, "
                    "(SELECT count(*) FROM scan_findings f WHERE f.scan_id = j.id AND f.kind = 'needs_review') AS to_review, "
                    "(SELECT count(*) FROM scan_findings f WHERE f.scan_id = j.id AND f.kind = 'best_practice') AS best_practice "
                    "FROM scan_jobs j WHERE j.project_id = :p ORDER BY j.created_at DESC LIMIT :l OFFSET :o"
                ),
                {"p": project_id, "l": limit, "o": offset},
            )
        ).all()
        total = (
            await db.execute(
                text("SELECT count(*) FROM scan_jobs WHERE project_id = :p"), {"p": project_id}
            )
        ).scalar_one()
        # ADR 0037: the screen reader counts of each finished audit that has a reading (none for an audit without one).
        sr = (
            await sr_summary.load_many(db, [r.id for r in rows if r.status == "SUCCEEDED"])
            if with_sr
            else {}
        )
    # Failures are what the Overview counts. "Found" in a scan's own total also includes items to review and best-practice notes, so
    # the three are given separately and the screens never show one number under two meanings.
    return {
        "total": total,
        "scans": [
            _scan_json(r)
            | {"failures": r.failures, "to_review": r.to_review, "best_practice": r.best_practice}
            | {"screen_reader": _sr_counts(sr.get(r.id))}
            for r in rows
        ],
    }


def _sr_counts(s: dict | None) -> dict | None:
    """The numbers of one audit's screen reader results for a list: confirmed problems, items waiting for a person, pages not read."""
    if s is None:
        return None
    return {
        "problems": s["counts"]["problems"],
        "to_review": s["counts"]["to_review"],
        "pages_failed": s["pages_failed"],
    }


NEXT_STEPS = {
    "first_audit": "Find your site's pages on the Pages tab, choose the ones to audit, and start an audit. Or run a quick check of one address and save it here.",
    "verify_domain": "Confirm that you own {host}. After that, larger crawls of this site are allowed.",
    "fix_critical": "Start with the critical issues from the last audit. They block people the most.",
    "fix_serious": "Work through the serious issues from the last audit.",
    "audit_again": "Run another audit after your fixes and compare the results.",
}


@router.get("/{project_id}/overview")
async def overview(project_id: uuid.UUID, p: Principal = Depends(current_principal)):
    await ensure_flag("projects", p)
    with_sr = await flag_on("screen_reader_audit", p)
    async with psession(p) as db:
        row, role = await load_project(db, p, project_id, allow_archived=True)
        one = (
            await db.execute(
                text(f"{LIST_SQL} WHERE p.id = :i"), {"me": p.user_id, "i": project_id}
            )
        ).first()
        trend = (
            await db.execute(
                text(
                    "SELECT j.id, j.finished_at, j.pages_scanned, "
                    "(SELECT count(*) FROM scan_findings f WHERE f.scan_id = j.id AND f.kind = 'violation') AS violations "
                    "FROM scan_jobs j WHERE j.project_id = :p AND j.status = 'SUCCEEDED' "
                    "ORDER BY j.finished_at DESC NULLS LAST LIMIT 10"
                ),
                {"p": project_id},
            )
        ).all()
        top = []
        if one.last_audit_id:
            top = (
                await db.execute(
                    text(
                        "SELECT f.cluster_key, min(f.canonical_rule_id) AS rule, min(f.title) AS title, count(*) AS occurrences, "
                        "count(DISTINCT f.page_id) AS pages, "
                        "min(CASE f.severity WHEN 'critical' THEN 0 WHEN 'serious' THEN 1 WHEN 'moderate' THEN 2 ELSE 3 END) AS sev "
                        "FROM scan_findings f WHERE f.scan_id = :s AND f.kind = 'violation' "
                        "GROUP BY f.cluster_key ORDER BY sev, occurrences DESC LIMIT 5"
                    ),
                    {"s": one.last_audit_id},
                )
            ).all()
        verified = await domain_verified(db, row.host)
        # ADR 0037: the screen reader results of the last audit, when it has a reading (counts and generic titles, nothing from the pages).
        sr = (
            await sr_summary.load(db, one.last_audit_id, with_problems=True)
            if with_sr and one.last_audit_id
            else None
        )
    health = _list_json(one, is_org_admin(p))["health"]
    if one.last_audit_id is None:
        step = "first_audit"
    elif row.host and not verified:
        step = "verify_domain"
    elif one.critical:
        step = "fix_critical"
    elif one.serious:
        step = "fix_serious"
    else:
        step = "audit_again"
    sev = ["critical", "serious", "moderate", "minor"]
    return {
        "role": role,
        "health": health,
        "trend": [
            {
                "audit_id": str(t.id),
                "finished_at": t.finished_at,
                "pages": t.pages_scanned,
                "violations": t.violations,
            }
            for t in reversed(trend)
        ],
        "top_issues": [
            {
                "cluster_key": t.cluster_key,
                "rule": t.rule,
                "title": t.title,
                "occurrences": t.occurrences,
                "pages": t.pages,
                "severity": sev[t.sev],
            }
            for t in top
        ],
        "next_step": {"code": step, "text": NEXT_STEPS[step].format(host=row.host or "")},
        "screen_reader": None
        if sr is None
        else {
            "audit_id": str(one.last_audit_id),
            "label": sr["label"],
            "pages_read": sr["pages_read"],
            "pages_failed": sr["pages_failed"],
            "pages_cut_short": sr["pages_cut_short"],
            "counts": sr["counts"],
            "by_kind": [
                {
                    "title": k["title"],
                    "severity": k["severity"],
                    "criteria": [f"WCAG {c}" for c in k["sc"]],
                    "places": k["places"],
                    "pages": k["pages"],
                }
                for k in sr["problems_by_kind"]
            ],
        },
        "disclaimer": "Automated tests cover only part of WCAG. This is not a statement of conformance.",
    }


@router.get("/{project_id}/domain")
async def project_domain(project_id: uuid.UUID, p: Principal = Depends(current_principal)):
    """Ownership of the site's host, from the existing domain verification (the Verify action stays with organisation
    administrators). Managers also get the steps to follow."""
    await ensure_flag("projects", p)
    async with psession(p) as db:
        row, role = await load_project(db, p, project_id, allow_archived=True)
        if not row.host:
            return {"host": None, "registered": False, "verified": False}
        d = (
            await db.execute(
                text(
                    "SELECT id, host, token, verified_at, method FROM verified_domains WHERE host = ANY(:hs) "
                    "ORDER BY verified_at NULLS LAST, created_at LIMIT 1"
                ),
                {"hs": host_variants(row.host)},
            )
        ).first()
    out = {
        "host": row.host,
        "registered": d is not None,
        "verified": bool(d and d.verified_at),
        "verified_at": d.verified_at if d else None,
        "method": d.method if d else None,
        "domain_id": str(d.id) if d and is_org_admin(p) else None,
        "can_verify": is_org_admin(p),
    }
    if d and RANK[role] >= RANK["manager"] and not d.verified_at:
        out["instructions"] = {
            "file": {
                "url": f"https://{d.host}/.well-known/a11y-verification.txt",
                "content": d.token,
            },
            "meta": {"tag": f'<meta name="a11y-verification" content="{d.token}">'},
        }
    return out


@router.get("/{project_id}/activity")
async def activity(
    project_id: uuid.UUID,
    limit: int = Query(50, ge=1, le=200),
    p: Principal = Depends(current_principal),
):
    await ensure_flag("projects", p)
    async with psession(p) as db:
        await load_project(db, p, project_id, allow_archived=True)
        rows = (
            await db.execute(
                text(
                    "SELECT a.id, a.action, a.detail, a.created_at, u.email AS actor FROM audit_log a "
                    "LEFT JOIN users u ON u.id = a.actor_user_id "
                    "WHERE a.action LIKE 'project.%' AND a.detail->>'project_id' = :p "
                    "ORDER BY a.created_at DESC LIMIT :l"
                ),
                {"p": str(project_id), "l": limit},
            )
        ).all()
    return {
        "events": [
            {
                "id": str(r.id),
                "action": r.action,
                "actor": r.actor,
                "detail": {k: v for k, v in r.detail.items() if k != "project_id"},
                "at": r.created_at,
            }
            for r in rows
        ]
    }
