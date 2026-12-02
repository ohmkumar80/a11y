# ruff: noqa: S608  (the only text put into the SQL is this module's own constant; every value is a bound parameter)
"""Who may do what in a project (ADR 0030), and the checks that keep scans inside a hidden project hidden.

Row-level security decides which projects a person can SEE (organisation-wide, named, or an organisation administrator). This
module adds what that cannot say cheaply: the role inside a visible project, and "a scan that belongs to a project you cannot see
does not exist for you" for every route that reads a scan, a report, a VPAT or a fix by its id."""

import uuid

from a11y_core.db import tenant_session
from fastapi import HTTPException, status
from sqlalchemy import text

from .security import Principal

RANK = {"viewer": 0, "contributor": 1, "manager": 2}


def problem(http_status: int, detail: str, field: str | None = None, **extra) -> HTTPException:
    return HTTPException(http_status, detail={"detail": detail, "field": field, **extra})


def is_org_admin(p: Principal) -> bool:
    return p.role == "COMPANY_ADMIN"


def psession(p: Principal):
    """A tenant session that also says who is asking, so the project visibility rule can apply."""
    return tenant_session(p.org_id, user_id=p.user_id, org_admin=is_org_admin(p))


async def my_role(db, p: Principal, project_id: uuid.UUID, visibility: str) -> str | None:
    """The person's role in a project they can already see. Organisation administrators are managers everywhere."""
    if is_org_admin(p):
        return "manager"
    r = (
        await db.execute(
            text("SELECT role FROM project_members WHERE project_id=:p AND user_id=:u"),
            {"p": project_id, "u": p.user_id},
        )
    ).scalar_one_or_none()
    if r:
        return r
    return "viewer" if visibility == "organisation" else None


async def load_project(
    db,
    p: Principal,
    project_id: uuid.UUID,
    need: str = "viewer",
    *,
    allow_archived: bool = False,
):
    """The project row and the person's role in it. A project the person cannot see is "not found" (never "forbidden", which
    would confirm it exists). Too low a role is 403. Changes to an archived project are refused with 409."""
    row = (
        await db.execute(
            text(
                "SELECT id, organization_id, name, slug, type, base_url, host, standards, crawl_settings, product_info, branding, "
                "visibility, archived_at, created_by, created_at, updated_at, (logo IS NOT NULL) AS has_logo "
                "FROM projects WHERE id=:i"
            ),
            {"i": project_id},
        )
    ).first()
    if row is None:
        raise problem(404, "We could not find that project.")
    role = await my_role(db, p, project_id, row.visibility)
    if role is None:  # cannot happen when row-level security is on; kept as a second lock
        raise problem(404, "We could not find that project.")
    if RANK[role] < RANK[need]:
        raise problem(
            403,
            "You do not have the role this needs in this project."
            if need != "manager"
            else "Only a manager of this project or an organisation administrator can do this.",
            code="project_role_required",
            need=need,
        )
    if row.archived_at is not None and not allow_archived:
        raise problem(
            status.HTTP_409_CONFLICT,
            "This project is archived. Restore it to change it.",
            code="project_archived",
        )
    return row, role


# --- scans that belong to a project -------------------------------------------------------------------------------------------
# A scan row stays visible to the whole organisation in row-level security, so workers and sweepers need no person. Every route
# that reads scan data by id calls one of these first; each runs as the person, so the projects table filters what they can see.
SCAN_VISIBLE = (
    "(j.project_id IS NULL OR EXISTS (SELECT 1 FROM projects pr WHERE pr.id = j.project_id))"
)


async def _exists(p: Principal, sql: str, params: dict, what: str) -> None:
    async with psession(p) as db:
        ok = (await db.execute(text(sql), params)).first()
    if ok is None:
        raise problem(404, f"We could not find that {what}.")


async def ensure_scan_visible(p: Principal, scan_id: uuid.UUID) -> None:
    await _exists(
        p, f"SELECT 1 FROM scan_jobs j WHERE j.id=:i AND {SCAN_VISIBLE}", {"i": scan_id}, "scan"
    )


async def ensure_report_visible(p: Principal, report_id: uuid.UUID) -> None:
    """A report of one scan follows its scan; a report of a project follows its project."""
    await _exists(
        p,
        "SELECT 1 FROM reports r LEFT JOIN scan_jobs j ON j.id = r.scan_id "
        "WHERE r.id=:i AND (r.project_id IS NULL OR EXISTS (SELECT 1 FROM projects pr WHERE pr.id = r.project_id)) "
        f"AND (j.id IS NULL OR {SCAN_VISIBLE})",
        {"i": report_id},
        "report",
    )


async def ensure_vpat_visible(p: Principal, vpat_id: uuid.UUID) -> None:
    await _exists(
        p,
        "SELECT 1 FROM vpat_reports v LEFT JOIN scan_jobs j ON j.id = v.scan_id "
        "WHERE v.id=:i AND (v.project_id IS NULL OR EXISTS (SELECT 1 FROM projects pr WHERE pr.id = v.project_id)) "
        f"AND (j.id IS NULL OR {SCAN_VISIBLE})",
        {"i": vpat_id},
        "VPAT",
    )


async def ensure_document_visible(p: Principal, doc_id: uuid.UUID) -> None:
    """A document kept in a project follows that project's visibility (ADR 0034). A document that does not exist is left for the route to
    answer, so this never reveals that a hidden document is there."""
    async with psession(p) as db:
        row = (
            await db.execute(text("SELECT project_id FROM documents WHERE id=:i"), {"i": doc_id})
        ).first()
        if row is None or row.project_id is None:
            return
        ok = (
            await db.execute(text("SELECT 1 FROM projects WHERE id=:p"), {"p": row.project_id})
        ).first()
    if ok is None:
        raise problem(404, "We could not find that document.")


async def ensure_fix_visible(p: Principal, fix_id: uuid.UUID) -> None:
    await _exists(
        p,
        f"SELECT 1 FROM fix_suggestions f JOIN scan_jobs j ON j.id = f.scan_id WHERE f.id=:i AND {SCAN_VISIBLE}",
        {"i": fix_id},
        "fix",
    )


# --- sites and plan limits ---------------------------------------------------------------------------------------------------
def host_variants(host: str) -> list[str]:
    """A site's bare and ``www.`` spelling are one site."""
    bare = host[4:] if host.startswith("www.") else host
    return [bare, f"www.{bare}"]


async def domain_verified(db, host: str | None) -> bool:
    if not host:
        return False
    return (
        await db.execute(
            text(
                "SELECT 1 FROM verified_domains WHERE verified_at IS NOT NULL AND host = ANY(:hs)"
            ),
            {"hs": host_variants(host)},
        )
    ).first() is not None


async def check_project_limit(db, plan_id: str) -> None:
    """Projects in an organisation are capped by the plan (``projects_max``). Archived projects and Quick checks do not count."""
    from a11y_core import billing  # noqa: PLC0415

    ent = await billing.entitlement(db, plan_id, "projects_max")
    if not ent.enabled:
        raise billing.FeatureNotInPlan(
            "Your plan does not include projects.",
            feature="projects_max",
            upgrade_url=billing.UPGRADE_PATH,
        )
    if ent.limit is None:
        return
    n = (
        await db.execute(
            text(
                "SELECT count(*) FROM projects WHERE archived_at IS NULL AND NOT (slug = 'quick-checks' AND base_url IS NULL)"
            )
        )
    ).scalar_one()
    if n >= ent.limit:
        raise billing.QuotaExceeded(
            f"Your plan allows {ent.limit} {'project' if ent.limit == 1 else 'projects'}. Archive one or upgrade to add another.",
            feature="projects_max",
            used=n,
            limit=ent.limit,
            upgrade_url=billing.UPGRADE_PATH,
        )
