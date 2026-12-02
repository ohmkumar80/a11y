# ruff: noqa: S608  (the only text put into the SQL is this module's own constants and a column list fixed in the code; every value is a bound parameter)
"""Scheduled re-audits of chosen pages (ADR 0034): set one up, change or stop it, run it now, and see what each run changed."""

import uuid
from datetime import UTC, datetime, timedelta

from a11y_core import billing, project_issues
from a11y_core.config import definitions as _definitions  # noqa: F401
from a11y_core.config import get_config
from a11y_core.models import AuditLog
from a11y_core.project_schedules import AUDITABLE_SQL, advance, run_schedule_now
from a11y_core.rules import get_registry
from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import text

from ..deps import current_principal, ensure_flag
from ..projects import is_org_admin, load_project, problem, psession
from ..security import Principal

router = APIRouter(prefix="/projects", tags=["projects"])


class ScheduleIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    frequency: str = Field(pattern="^(daily|weekly|monthly)$")
    page_ids: list[uuid.UUID] = Field(min_length=1, max_length=1000)
    standards: list[str] | None = Field(None, min_length=1, max_length=8)
    first_run_at: datetime | None = None


class SchedulePatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    frequency: str | None = Field(None, pattern="^(daily|weekly|monthly)$")
    enabled: bool | None = None
    page_ids: list[uuid.UUID] | None = Field(None, min_length=1, max_length=1000)


def _json(r, changes: dict | None, last_audit: dict | None) -> dict:
    return {
        "id": str(r.id),
        "name": r.name,
        "frequency": r.frequency,
        "pages": len(r.page_ids),
        "enabled": r.enabled,
        "created_by": r.creator,
        "created_at": r.created_at,
        "next_run_at": r.next_run_at if r.enabled else None,
        "last_run_at": r.last_run_at,
        "last_error": r.last_error,
        "runs": r.runs,
        "last_audit": last_audit,
        "changes": changes,
        "standards": list(r.standards),
    }


BASE = "SELECT s.*, u.email AS creator FROM project_schedules s LEFT JOIN users u ON u.id = s.created_by WHERE s.project_id = :p"


async def _eligible(db, project_id: uuid.UUID, ids: list[uuid.UUID]) -> list:
    return (
        await db.execute(
            text(
                f"SELECT id, url FROM project_pages WHERE project_id=:p AND id = ANY(CAST(:ids AS uuid[])) AND {AUDITABLE_SQL}"
            ),  # noqa: S608
            {"p": project_id, "ids": list(dict.fromkeys(ids))},
        )
    ).all()


async def _summaries(db, project_id: uuid.UUID, rows) -> list[dict]:
    """Each schedule with its latest audit and what that audit changed: new problems, problems no longer found, problems found again."""
    out = []
    for r in rows:
        last = changes = None
        if r.last_scan_id:
            a = (
                await db.execute(
                    text(
                        "SELECT id, status, finished_at, pages_scanned, max_pages, issues_synced_at FROM scan_jobs WHERE id=:i"
                    ),
                    {"i": r.last_scan_id},
                )
            ).first()
            if a:
                last = {
                    "id": str(a.id),
                    "status": a.status,
                    "finished_at": a.finished_at,
                    "pages_audited": a.pages_scanned,
                    "pages_chosen": a.max_pages,
                }
                if a.issues_synced_at is not None:
                    ev = {
                        e.kind: e.n
                        for e in (
                            await db.execute(
                                text(
                                    "SELECT kind, count(*) AS n FROM project_issue_events WHERE audit_id=:a AND kind IN ('detected', 'resolved', 'reopened') GROUP BY kind"
                                ),
                                {"a": a.id},
                            )
                        ).all()
                    }
                    changes = {
                        "new": ev.get("detected", 0),
                        "no_longer_found": ev.get("resolved", 0),
                        "found_again": ev.get("reopened", 0),
                    }
        out.append(_json(r, changes, last))
    return out


async def _check_standards(standards: list[str] | None) -> None:
    for s in standards or []:
        if s not in get_registry().standards:
            raise problem(422, f"Unknown standard {s}.", "standards")


async def _can_change(db, p: Principal, project_id: uuid.UUID, sched, role: str) -> None:
    if not (role == "manager" or is_org_admin(p) or sched.created_by == p.user_id):
        raise problem(
            403,
            "Only the person who set this schedule up, or a manager of the project, can change it.",
            code="not_yours",
        )


@router.get("/{project_id}/schedules")
async def list_schedules(project_id: uuid.UUID, p: Principal = Depends(current_principal)):
    await ensure_flag("projects", p)
    async with psession(p) as db:
        await load_project(db, p, project_id, allow_archived=True)
        await project_issues.sync_pending(db, p.org_id, project_id)
        rows = (await db.execute(text(f"{BASE} ORDER BY s.created_at"), {"p": project_id})).all()
        out = await _summaries(db, project_id, rows)
    return {"schedules": out}


@router.post("/{project_id}/schedules", status_code=status.HTTP_201_CREATED)
async def create_schedule(
    project_id: uuid.UUID, body: ScheduleIn, p: Principal = Depends(current_principal)
):
    await ensure_flag("projects", p)
    await _check_standards(body.standards)
    name = " ".join(body.name.split())
    if not name:
        raise problem(422, "Give the schedule a name.", "name")
    async with psession(p) as db:
        project, _ = await load_project(db, p, project_id, "contributor", allow_archived=False)
        sub = await billing.require_writable(db)
        limits = (
            await get_config().effective("projects.schedules", org_id=p.org_id, plan_id=sub.plan_id)
        ).value
        if not limits.enabled:
            raise problem(
                403, "Scheduled audits are switched off for your account.", code="feature_disabled"
            )
        n = (
            await db.execute(
                text("SELECT count(*) FROM project_schedules WHERE project_id=:p"),
                {"p": project_id},
            )
        ).scalar_one()
        if n >= limits.max_per_project:
            raise problem(
                409,
                f"A project can have {limits.max_per_project} schedules. Remove one first.",
                code="too_many_schedules",
            )
        ok = await _eligible(db, project_id, body.page_ids)
        if not ok:
            raise problem(
                422,
                "None of the chosen pages can be audited. Choose pages that were found without a problem.",
                "page_ids",
                code="no_pages",
            )
        now = datetime.now(UTC)
        first = body.first_run_at or now + timedelta(hours=1)
        if first.tzinfo is None:
            first = first.replace(tzinfo=UTC)
        if first < now:
            raise problem(422, "The first run must be in the future.", "first_run_at")
        sid = uuid.uuid4()
        await db.execute(
            text(
                "INSERT INTO project_schedules (id, organization_id, project_id, name, frequency, page_ids, standards, created_by, next_run_at) "
                "VALUES (:i, :o, :p, :n, :f, CAST(:ids AS uuid[]), :st, :u, :nx)"
            ),
            {
                "i": sid,
                "o": p.org_id,
                "p": project_id,
                "n": name,
                "f": body.frequency,
                "ids": [r.id for r in ok],
                "st": body.standards or list(project.standards),
                "u": p.user_id,
                "nx": first,
            },
        )
        db.add(
            AuditLog(
                organization_id=p.org_id,
                actor_user_id=p.user_id,
                action="project.schedule_created",
                detail={
                    "project_id": str(project_id),
                    "schedule_id": str(sid),
                    "pages": len(ok),
                    "frequency": body.frequency,
                },
            )
        )
    return {
        "id": str(sid),
        "pages": len(ok),
        "pages_left_out": len(set(body.page_ids)) - len(ok),
        "next_run_at": first,
    }


@router.patch("/{project_id}/schedules/{schedule_id}")
async def update_schedule(
    project_id: uuid.UUID,
    schedule_id: uuid.UUID,
    body: SchedulePatch,
    p: Principal = Depends(current_principal),
):
    await ensure_flag("projects", p)
    if not body.model_fields_set:
        raise problem(422, "Nothing to change.")
    async with psession(p) as db:
        _, role = await load_project(db, p, project_id, "contributor", allow_archived=False)
        s = (
            await db.execute(
                text("SELECT * FROM project_schedules WHERE id=:i AND project_id=:p FOR UPDATE"),
                {"i": schedule_id, "p": project_id},
            )
        ).first()
        if s is None:
            raise problem(404, "We could not find that schedule.")
        await _can_change(db, p, project_id, s, role)
        sets, params = [], {"i": schedule_id}
        if body.name is not None:
            sets.append("name = :name")
            params["name"] = " ".join(body.name.split())
        if body.frequency is not None and body.frequency != s.frequency:
            sets += ["frequency = :freq", "next_run_at = :nx"]
            params["freq"] = body.frequency
            params["nx"] = advance(
                datetime.now(UTC) + timedelta(hours=1) - timedelta(seconds=1),
                body.frequency,
                datetime.now(UTC),
            )
        if body.enabled is not None:
            sets.append("enabled = :en")
            params["en"] = body.enabled
            if body.enabled and not s.enabled:
                sets.append("next_run_at = greatest(next_run_at, now() + interval '5 minutes')")
        if body.page_ids is not None:
            ok = await _eligible(db, project_id, body.page_ids)
            if not ok:
                raise problem(
                    422, "None of the chosen pages can be audited.", "page_ids", code="no_pages"
                )
            sets.append("page_ids = CAST(:ids AS uuid[])")
            params["ids"] = [r.id for r in ok]
        if sets:
            await db.execute(
                text(f"UPDATE project_schedules SET {', '.join(sets)} WHERE id = :i"), params
            )  # noqa: S608 - the column list is fixed above
        db.add(
            AuditLog(
                organization_id=p.org_id,
                actor_user_id=p.user_id,
                action="project.schedule_updated",
                detail={
                    "project_id": str(project_id),
                    "schedule_id": str(schedule_id),
                    "fields": sorted(body.model_fields_set),
                },
            )
        )
    return await list_schedules(project_id, p)


@router.delete("/{project_id}/schedules/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_schedule(
    project_id: uuid.UUID, schedule_id: uuid.UUID, p: Principal = Depends(current_principal)
):
    await ensure_flag("projects", p)
    async with psession(p) as db:
        _, role = await load_project(db, p, project_id, "contributor", allow_archived=False)
        s = (
            await db.execute(
                text("SELECT * FROM project_schedules WHERE id=:i AND project_id=:p"),
                {"i": schedule_id, "p": project_id},
            )
        ).first()
        if s is None:
            raise problem(404, "We could not find that schedule.")
        await _can_change(db, p, project_id, s, role)
        await db.execute(text("DELETE FROM project_schedules WHERE id=:i"), {"i": schedule_id})
        db.add(
            AuditLog(
                organization_id=p.org_id,
                actor_user_id=p.user_id,
                action="project.schedule_deleted",
                detail={"project_id": str(project_id), "schedule_id": str(schedule_id)},
            )
        )


@router.post("/{project_id}/schedules/{schedule_id}/run", status_code=status.HTTP_202_ACCEPTED)
async def run_now(
    project_id: uuid.UUID, schedule_id: uuid.UUID, p: Principal = Depends(current_principal)
):
    """Start this schedule's audit now. It uses credits like any audit, and does not change the schedule's timetable."""
    await ensure_flag("projects", p)
    async with psession(p) as db:
        _, role = await load_project(db, p, project_id, "contributor", allow_archived=False)
        s = (
            await db.execute(
                text("SELECT * FROM project_schedules WHERE id=:i AND project_id=:p"),
                {"i": schedule_id, "p": project_id},
            )
        ).first()
        if s is None:
            raise problem(404, "We could not find that schedule.")
        await _can_change(db, p, project_id, s, role)
    outcome = await run_schedule_now(p.org_id, schedule_id)
    if outcome.error:
        raise problem(409, outcome.error, code="not_started")
    return {"id": str(outcome.scan_id), "status": "QUEUED"}
