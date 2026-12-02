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
    await _exists(
        p,
        f"SELECT 1 FROM reports r JOIN scan_jobs j ON j.id = r.scan_id WHERE r.id=:i AND {SCAN_VISIBLE}",
        {"i": report_id},
        "report",
    )


async def ensure_fix_visible(p: Principal, fix_id: uuid.UUID) -> None:
    await _exists(
        p,
        f"SELECT 1 FROM fix_suggestions f JOIN scan_jobs j ON j.id = f.scan_id WHERE f.id=:i AND {SCAN_VISIBLE}",
        {"i": fix_id},
        "fix",
    )
