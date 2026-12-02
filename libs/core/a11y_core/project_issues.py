"""Issues that last across audits (ADR 0034): one issue for each problem a project has ever had, with its pages, status and history.

An issue is identified by the finding's ``cluster_key`` (the rule plus the element's selector). Audits are counted in, in order, as they finish
(and on demand for any audit not yet counted). The rule that matters most: an issue becomes *fixed* only when every page it was found on has been
audited again and no longer has it, so a small audit never claims a fix it did not look at."""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

log = logging.getLogger(__name__)
SEVERITIES = ("critical", "serious", "moderate", "minor")
STATUSES = ("open", "fixed", "ignored", "accepted_risk")
NEEDS_REASON = ("ignored", "accepted_risk")


@dataclass
class SyncResult:
    audit_id: uuid.UUID
    new: int = 0
    resolved: int = 0
    reopened: int = 0
    still_found: int = 0


async def _event(
    db: AsyncSession, org_id, project_id, issue_id, kind: str, *, actor=None, audit=None, **detail
) -> None:
    await db.execute(
        text(
            "INSERT INTO project_issue_events (id, organization_id, project_id, issue_id, kind, actor_id, audit_id, detail, created_at) "
            "VALUES (gen_random_uuid(), :o, :p, :i, :k, :a, :s, CAST(:d AS jsonb), clock_timestamp())"
        ),
        {
            "o": org_id,
            "p": project_id,
            "i": issue_id,
            "k": kind,
            "a": actor,
            "s": audit,
            "d": json.dumps(detail),
        },
    )


async def sync_audit(
    db: AsyncSession, org_id: uuid.UUID, project_id: uuid.UUID, scan_id: uuid.UUID
) -> SyncResult:
    """Count one finished audit of a project into the project's issues. Safe to run again: an audit is counted once."""
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"issues:{project_id}"}
    )
    out = SyncResult(scan_id)
    job = (
        await db.execute(
            text(
                "SELECT created_at, finished_at, issues_synced_at FROM scan_jobs WHERE id=:i AND project_id=:p"
            ),
            {"i": scan_id, "p": project_id},
        )
    ).first()
    if job is None or job.issues_synced_at is not None:
        return out
    when = job.finished_at or job.created_at
    audited = [
        r[0]
        for r in (
            await db.execute(
                text("SELECT DISTINCT url FROM scan_pages WHERE scan_id=:s AND status='OK'"),
                {"s": scan_id},
            )
        ).all()
    ]
    if audited:
        clusters = (
            await db.execute(
                text(
                    "SELECT f.cluster_key, min(f.canonical_rule_id) AS rule, min(f.title) AS title, "
                    "min(CASE f.severity WHEN 'critical' THEN 0 WHEN 'serious' THEN 1 WHEN 'moderate' THEN 2 ELSE 3 END) AS sev, "
                    "array_agg(DISTINCT pg.url) AS urls FROM scan_findings f JOIN scan_pages pg ON pg.id = f.page_id "
                    "WHERE f.scan_id = :s AND f.kind = 'violation' AND pg.status = 'OK' GROUP BY f.cluster_key"
                ),
                {"s": scan_id},
            )
        ).all()
        scs = {
            r.cluster_key: sorted(r.scs)
            for r in (
                await db.execute(
                    text(
                        "SELECT cluster_key, array_agg(DISTINCT s) AS scs FROM (SELECT cluster_key, unnest(sc) AS s FROM scan_findings "
                        "WHERE scan_id = :s AND kind = 'violation') x GROUP BY cluster_key"
                    ),
                    {"s": scan_id},
                )
            ).all()
        }
        known = {
            r.fingerprint: r
            for r in (
                await db.execute(
                    text("SELECT id, fingerprint, status FROM project_issues WHERE project_id=:p"),
                    {"p": project_id},
                )
            ).all()
        }
        touched: set[uuid.UUID] = set()
        found_by_issue: dict[uuid.UUID, set[str]] = {}
        for c in clusters:
            urls = sorted(c.urls)
            ex = known.get(c.cluster_key)
            if ex is None:
                iid = (
                    await db.execute(
                        text(
                            "INSERT INTO project_issues (id, organization_id, project_id, fingerprint, rule, title, sc, severity, first_audit_id, "
                            "last_audit_id, first_seen_at, last_seen_at) VALUES (gen_random_uuid(), :o, :p, :f, :r, :t, :sc, :sev, :a, :a, :w, :w) RETURNING id"
                        ),
                        {
                            "o": org_id,
                            "p": project_id,
                            "f": c.cluster_key,
                            "r": c.rule,
                            "t": c.title,
                            "sc": scs.get(c.cluster_key, []),
                            "sev": SEVERITIES[c.sev],
                            "a": scan_id,
                            "w": when,
                        },
                    )
                ).scalar_one()
                await _event(
                    db, org_id, project_id, iid, "detected", audit=scan_id, pages=len(urls)
                )
                out.new += 1
            else:
                iid = ex.id
                reopen = ex.status == "fixed"
                await db.execute(
                    text(
                        "UPDATE project_issues SET title=:t, severity=:sev, sc=:sc, last_audit_id=:a, last_seen_at=:w, updated_at=now(), "
                        "status = CASE WHEN status = 'fixed' THEN 'open' ELSE status END, fixed_at = CASE WHEN status = 'fixed' THEN NULL ELSE fixed_at END WHERE id=:i"
                    ),
                    {
                        "i": iid,
                        "t": c.title,
                        "sev": SEVERITIES[c.sev],
                        "sc": scs.get(c.cluster_key, []),
                        "a": scan_id,
                        "w": when,
                    },
                )
                if reopen:
                    await _event(
                        db, org_id, project_id, iid, "reopened", audit=scan_id, pages=len(urls)
                    )
                    out.reopened += 1
                else:
                    out.still_found += 1
            touched.add(iid)
            found_by_issue[iid] = set(urls)
            for u in urls:
                await db.execute(
                    text(
                        "INSERT INTO project_issue_pages (id, organization_id, project_id, issue_id, url, found, first_seen_at, last_seen_at, last_audit_id) "
                        "VALUES (gen_random_uuid(), :o, :p, :i, :u, true, :w, :w, :a) "
                        "ON CONFLICT (issue_id, url) DO UPDATE SET found = true, last_seen_at = :w, last_audit_id = :a"
                    ),
                    {"o": org_id, "p": project_id, "i": iid, "u": u, "w": when, "a": scan_id},
                )
        # A page that was audited again and no longer has the problem: it is resolved on that page.
        stale = (
            await db.execute(
                text(
                    "SELECT DISTINCT issue_id FROM project_issue_pages WHERE project_id=:p AND found AND url = ANY(:u)"
                ),
                {"p": project_id, "u": audited},
            )
        ).all()
        for (iid,) in stale:
            keep = sorted(found_by_issue.get(iid, set()))
            await db.execute(
                text(
                    "UPDATE project_issue_pages SET found = false, last_audit_id = :a WHERE issue_id = :i AND found AND url = ANY(:u) AND NOT (url = ANY(:k))"
                ),
                {"a": scan_id, "i": iid, "u": audited, "k": keep},
            )
            touched.add(iid)
        for iid in touched:
            now_n, ever = (
                await db.execute(
                    text(
                        "SELECT count(*) FILTER (WHERE found), count(*) FROM project_issue_pages WHERE issue_id=:i"
                    ),
                    {"i": iid},
                )
            ).one()
            row = (
                await db.execute(text("SELECT status FROM project_issues WHERE id=:i"), {"i": iid})
            ).one()
            await db.execute(
                text("UPDATE project_issues SET pages_now=:n, pages_ever=:e WHERE id=:i"),
                {"n": now_n, "e": ever, "i": iid},
            )
            if now_n == 0 and row.status == "open":
                await db.execute(
                    text(
                        "UPDATE project_issues SET status='fixed', fixed_at=:w, updated_at=now() WHERE id=:i"
                    ),
                    {"w": when, "i": iid},
                )
                await _event(db, org_id, project_id, iid, "resolved", audit=scan_id, pages=ever)
                out.resolved += 1
    await db.execute(
        text("UPDATE scan_jobs SET issues_synced_at = now() WHERE id=:i"), {"i": scan_id}
    )
    return out


async def sync_pending(db: AsyncSession, org_id: uuid.UUID, project_id: uuid.UUID) -> int:
    """Count in every finished audit of the project that has not been counted yet, oldest first. Returns how many."""
    rows = (
        await db.execute(
            text(
                "SELECT id FROM scan_jobs WHERE project_id=:p AND issues_synced_at IS NULL AND status IN ('SUCCEEDED', 'FAILED') "
                "ORDER BY coalesce(finished_at, created_at), created_at"
            ),
            {"p": project_id},
        )
    ).all()
    for r in rows:
        await sync_audit(db, org_id, project_id, r.id)
    return len(rows)


# --- telling people ----------------------------------------------------------------------------------------------------------------------
async def _context(db: AsyncSession, issue_id: uuid.UUID):
    return (
        await db.execute(
            text(
                "SELECT i.id, i.title, i.project_id, p.name AS project FROM project_issues i JOIN projects p ON p.id = i.project_id WHERE i.id=:i"
            ),
            {"i": issue_id},
        )
    ).first()


async def announce_assignment(
    org_id: uuid.UUID, issue_id: uuid.UUID, assignee_id: uuid.UUID, actor_id: uuid.UUID
) -> None:
    """Tell the person an issue was given to (never about their own action). Never raises: a mail problem must not undo the assignment."""
    from . import notify  # noqa: PLC0415
    from .db import tenant_session  # noqa: PLC0415

    if assignee_id == actor_id:
        return
    try:
        async with tenant_session(org_id, org_admin=True) as db:
            ctx = await _context(db, issue_id)
            to = (
                await db.execute(
                    text("SELECT email FROM users WHERE id=:u AND is_active"), {"u": assignee_id}
                )
            ).scalar_one_or_none()
            who = (
                await db.execute(text("SELECT email FROM users WHERE id=:u"), {"u": actor_id})
            ).scalar_one_or_none()
        if ctx is None or not to:
            return
        await notify.emit(
            "project.issue_assigned",
            org_id=org_id,
            recipients=[to],
            variables={
                "project": ctx.project,
                "issue": ctx.title,
                "by": who or "A colleague",
                "project_id": str(ctx.project_id),
                "issue_id": str(ctx.id),
            },
            dedupe_key=f"issue.assigned:{issue_id}:{assignee_id}:{uuid.uuid4().hex[:8]}",
        )
    except Exception:  # noqa: BLE001
        log.exception("could not tell %s about issue %s", assignee_id, issue_id)


async def announce_comment(
    org_id: uuid.UUID, issue_id: uuid.UUID, author_id: uuid.UUID, body: str
) -> None:
    """Tell the assignee and the people who commented before, except the author."""
    from . import notify  # noqa: PLC0415
    from .db import tenant_session  # noqa: PLC0415

    try:
        async with tenant_session(org_id, org_admin=True) as db:
            ctx = await _context(db, issue_id)
            ids = {
                r[0]
                for r in (
                    await db.execute(
                        text(
                            "SELECT assignee_id FROM project_issues WHERE id=:i AND assignee_id IS NOT NULL "
                            "UNION SELECT actor_id FROM project_issue_events WHERE issue_id=:i AND kind='comment' AND actor_id IS NOT NULL"
                        ),
                        {"i": issue_id},
                    )
                ).all()
            } - {author_id}
            emails = [
                r[0]
                for r in (
                    await db.execute(
                        text("SELECT email FROM users WHERE id = ANY(:u) AND is_active"),
                        {"u": list(ids)[:10]},
                    )
                ).all()
            ]
            who = (
                await db.execute(text("SELECT email FROM users WHERE id=:u"), {"u": author_id})
            ).scalar_one_or_none()
        if ctx is None or not emails:
            return
        await notify.emit(
            "project.issue_comment",
            org_id=org_id,
            recipients=emails,
            variables={
                "project": ctx.project,
                "issue": ctx.title,
                "by": who or "A colleague",
                "comment": body[:300],
                "project_id": str(ctx.project_id),
                "issue_id": str(ctx.id),
            },
            dedupe_key=f"issue.comment:{issue_id}:{uuid.uuid4().hex[:8]}",
        )
    except Exception:  # noqa: BLE001
        log.exception("could not tell people about a comment on issue %s", issue_id)
