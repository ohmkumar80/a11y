# ruff: noqa: S608  (the only text put into the SQL is this module's own constant; every value is a bound parameter)
"""Scheduled re-audits of chosen pages (ADR 0034).

Each run is an ordinary audit of the chosen pages (ADR 0032), started as the person who set the schedule up, so credits are reserved, charged per
page audited and returned as usual. A run that cannot start is skipped, the reason is recorded and the person is told; the schedule carries on at
its next time. Beat calls ``run_due_schedules`` every few minutes; claiming a schedule moves its next time forward first, so a crash can never
start the same run twice."""

from __future__ import annotations

import asyncio
import calendar
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from . import billing, notify
from .celery_app import celery_app
from .config import definitions as _definitions  # noqa: F401
from .config import get_config
from .db import admin_session, dispose_engines, tenant_session
from .project_audits import AuditStartError, start_pages_audit

log = logging.getLogger(__name__)
FREQUENCIES = ("daily", "weekly", "monthly")
# What a project page must be to be audited: found without a problem (or added and not checked yet), not excluded, not gone, not a redirect.
AUDITABLE_SQL = "removed_at IS NULL AND NOT excluded AND error_code IS NULL AND redirect_to IS NULL AND (http_status IS NULL OR http_status < 400)"


def advance(due: datetime, frequency: str, now: datetime) -> datetime:
    """The next time after ``now`` that keeps the schedule's rhythm (a missed run is not made up: the next one is simply the next in line)."""
    nxt = due
    while nxt <= now:
        if frequency == "daily":
            nxt += timedelta(days=1)
        elif frequency == "weekly":
            nxt += timedelta(weeks=1)
        else:
            month = nxt.month % 12 + 1
            year = nxt.year + (1 if nxt.month == 12 else 0)
            nxt = nxt.replace(
                year=year, month=month, day=min(nxt.day, calendar.monthrange(year, month)[1])
            )
    return nxt


@dataclass
class RunOutcome:
    scan_id: uuid.UUID | None = None
    error: str | None = None
    left_out: int = 0


async def _person_can_run(db, project_id: uuid.UUID, user_id: uuid.UUID | None) -> bool:
    if user_id is None:
        return False
    return (
        await db.execute(
            text(
                "SELECT 1 FROM users u WHERE u.id = :u AND u.is_active AND (u.role = 'COMPANY_ADMIN' OR EXISTS "
                "(SELECT 1 FROM project_members m WHERE m.project_id = :p AND m.user_id = u.id AND m.role IN ('contributor', 'manager')))"
            ),
            {"u": user_id, "p": project_id},
        )
    ).first() is not None


async def start_run(org_id: uuid.UUID, schedule_id: uuid.UUID) -> RunOutcome:
    """Start one audit for a schedule. Never raises for the reasons a run can be skipped: they come back as ``error``."""
    async with tenant_session(org_id, org_admin=True) as db:
        s = (
            await db.execute(
                text("SELECT * FROM project_schedules WHERE id=:i"), {"i": schedule_id}
            )
        ).first()
        if s is None:
            return RunOutcome(error="The schedule no longer exists.")
        proj = (
            await db.execute(
                text("SELECT id, name, host, standards, archived_at FROM projects WHERE id=:p"),
                {"p": s.project_id},
            )
        ).first()
        if proj is None or proj.archived_at is not None:
            return RunOutcome(error="The project is archived.")
        if not await _person_can_run(db, s.project_id, s.created_by):
            return RunOutcome(
                error="The person who set this schedule up can no longer run audits in this project. Someone else needs to create it again."
            )
        plan_id = (await billing.load_subscription(db)).plan_id
        pages = (
            await db.execute(
                text(
                    f"SELECT id, url FROM project_pages WHERE project_id=:p AND id = ANY(CAST(:ids AS uuid[])) AND {AUDITABLE_SQL} ORDER BY url"
                ),
                {"p": s.project_id, "ids": list(s.page_ids)},
            )
        ).all()
        verified = (
            await db.execute(
                text(
                    "SELECT 1 FROM verified_domains WHERE verified_at IS NOT NULL AND host = ANY(:hs)"
                ),
                {
                    "hs": [
                        (proj.host or "")[4:]
                        if (proj.host or "").startswith("www.")
                        else proj.host,
                        "www."
                        + (
                            (proj.host or "")[4:]
                            if (proj.host or "").startswith("www.")
                            else (proj.host or "")
                        ),
                    ]
                },
            )
        ).first() is not None
        ent = await billing.entitlement(db, plan_id, "pages_per_scan")
    cfg = get_config()
    limits = (await cfg.effective("projects.schedules", org_id=org_id, plan_id=plan_id)).value
    if not limits.enabled:
        return RunOutcome(error="Scheduled audits are switched off for your account.")
    eng = (await cfg.effective("scan.engines", org_id=org_id, plan_id=plan_id)).value
    left_out = len(s.page_ids) - len(pages)
    if not pages:
        return RunOutcome(
            error="None of the chosen pages can be audited now: they may be gone, excluded, or no longer load."
        )
    cap = (
        eng.max_pages_cap
        if not (ent.enabled and ent.limit is not None)
        else min(eng.max_pages_cap, ent.limit)
    )
    if len(pages) > cap:
        return RunOutcome(
            error=f"One audit can cover {cap} pages and this schedule has {len(pages)}. Choose fewer pages."
        )
    if len(pages) > eng.unverified_crawl_pages and not verified:
        return RunOutcome(
            error=f"To audit more than {eng.unverified_crawl_pages} pages at once, confirm that you own {proj.host} first."
        )
    try:
        scan_id = await start_pages_audit(
            org_id,
            s.created_by,
            s.project_id,
            pages,
            list(s.standards) or list(proj.standards) or ["WCAG_2_2_AA"],
            schedule_id=schedule_id,
        )
    except billing.QuotaExceeded as e:
        used, limit = e.extra.get("used"), e.extra.get("limit")
        why = (
            f"It needs {len(pages)} credits and you have {max(0, limit - used)} left this month."
            if used is not None and limit is not None
            else e.message
        )
        return RunOutcome(error=why, left_out=left_out)
    except (AuditStartError, billing.BillingError) as e:
        return RunOutcome(error=getattr(e, "message", str(e)), left_out=left_out)
    return RunOutcome(scan_id=scan_id, left_out=left_out)


async def record_and_tell(
    org_id: uuid.UUID, schedule_id: uuid.UUID, outcome: RunOutcome, when: datetime
) -> None:
    async with tenant_session(org_id, org_admin=True) as db:
        s = (
            await db.execute(
                text(
                    "SELECT s.name, s.created_by, s.project_id, p.name AS project FROM project_schedules s JOIN projects p ON p.id = s.project_id WHERE s.id=:i"
                ),
                {"i": schedule_id},
            )
        ).first()
        if s is None:
            return
        note = outcome.error
        if outcome.scan_id and outcome.left_out:
            note = f"{outcome.left_out} chosen {'page was' if outcome.left_out == 1 else 'pages were'} left out because {'it' if outcome.left_out == 1 else 'they'} can no longer be audited."
        await db.execute(
            text(
                "UPDATE project_schedules SET last_run_at=:w, last_scan_id=coalesce(:sc, last_scan_id), last_error=:e, runs = runs + CASE WHEN :sc IS NULL THEN 0 ELSE 1 END WHERE id=:i"
            ),
            {"w": when, "sc": outcome.scan_id, "e": note, "i": schedule_id},
        )
        to = (
            (
                await db.execute(
                    text("SELECT email FROM users WHERE id=:u AND is_active"), {"u": s.created_by}
                )
            ).scalar_one_or_none()
            if s.created_by
            else None
        )
    if outcome.error and to:
        try:
            await notify.emit(
                "project.schedule_skipped",
                org_id=org_id,
                recipients=[to],
                variables={
                    "project": s.project,
                    "schedule": s.name,
                    "reason": outcome.error,
                    "project_id": str(s.project_id),
                },
                dedupe_key=f"schedule.skipped:{schedule_id}:{when.isoformat()}",
            )
        except Exception:  # noqa: BLE001
            log.exception(
                "could not tell the owner of schedule %s that a run was skipped", schedule_id
            )


async def run_schedule_now(org_id: uuid.UUID, schedule_id: uuid.UUID) -> RunOutcome:
    """Start a schedule's audit now (a person pressed "Run now"). The schedule's own timetable is not changed."""
    outcome = await start_run(org_id, schedule_id)
    await record_and_tell(org_id, schedule_id, outcome, datetime.now(UTC))
    return outcome


async def run_due_schedules(now: datetime | None = None) -> dict[str, int]:
    """Claim every schedule that is due (moving its next time forward first) and start its audit."""
    now = now or datetime.now(UTC)
    claimed: list[tuple[uuid.UUID, uuid.UUID]] = []
    async with admin_session(
        actor_user_id=None, reason="run due project schedules", action="system.run_schedules"
    ) as db:
        rows = (
            await db.execute(
                text(
                    "SELECT id, organization_id, next_run_at, frequency FROM project_schedules WHERE enabled AND next_run_at <= :n "
                    "ORDER BY next_run_at LIMIT 100 FOR UPDATE SKIP LOCKED"
                ),
                {"n": now},
            )
        ).all()
        for r in rows:
            await db.execute(
                text("UPDATE project_schedules SET next_run_at=:x WHERE id=:i"),
                {"x": advance(r.next_run_at, r.frequency, now), "i": r.id},
            )
            claimed.append((r.organization_id, r.id))
    out = {"started": 0, "skipped": 0}
    for org_id, sid in claimed:
        try:
            outcome = await start_run(org_id, sid)
            await record_and_tell(org_id, sid, outcome, now)
            out["started" if outcome.scan_id else "skipped"] += 1
        except Exception:  # noqa: BLE001 - one schedule must not stop the others
            log.exception("schedule %s failed to run", sid)
            out["skipped"] += 1
    if claimed:
        log.info("schedules: %s", out)
    return out


@celery_app.task(name="projects.run_schedules")
def run_schedules_task() -> dict[str, int]:
    async def run() -> dict[str, int]:
        try:
            return await run_due_schedules()
        finally:
            await dispose_engines()

    return asyncio.run(run())


celery_app.conf.beat_schedule = {
    **(celery_app.conf.beat_schedule or {}),
    "run-project-schedules": {"task": "projects.run_schedules", "schedule": 600.0},
}
