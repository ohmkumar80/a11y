# ruff: noqa: S608  (the only text put into the SQL is this module's own constants; every value is a bound parameter)
"""Issues that last across audits (ADR 0034): status, assignee, comments and history for each problem a project has.

Viewers read. Contributors and managers change status, assign and comment. Issues are brought up to date from finished audits whenever they
are listed, so audits saved into a project later, and those from before this feature, are always counted."""

import uuid

from a11y_core import project_issues as core
from a11y_core.models import AuditLog
from a11y_core.rules import get_registry
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import text

from ..deps import current_principal, ensure_flag
from ..projects import load_project, problem, psession
from ..security import Principal

router = APIRouter(prefix="/projects", tags=["projects"])
SEV_RANK = (
    "CASE i.severity WHEN 'critical' THEN 0 WHEN 'serious' THEN 1 WHEN 'moderate' THEN 2 ELSE 3 END"
)


class IssuePatch(BaseModel):
    status: str | None = Field(None, pattern="^(open|fixed|ignored|accepted_risk)$")
    note: str | None = Field(None, max_length=1000)
    assignee_id: uuid.UUID | None = None


class CommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=2000)


def _issue_json(r) -> dict:
    return {
        "id": str(r.id),
        "rule": r.rule,
        "title": r.title,
        "criteria": [f"WCAG {c}" for c in r.sc],
        "severity": r.severity,
        "status": r.status,
        "status_note": r.status_note,
        "assignee": {"id": str(r.assignee_id), "email": r.assignee_email}
        if r.assignee_id
        else None,
        "first_seen_at": r.first_seen_at,
        "last_seen_at": r.last_seen_at,
        "fixed_at": r.fixed_at,
        "pages_now": r.pages_now,
        "pages_ever": r.pages_ever,
        "first_audit_id": str(r.first_audit_id) if r.first_audit_id else None,
        "last_audit_id": str(r.last_audit_id) if r.last_audit_id else None,
    }


BASE = "SELECT i.*, u.email AS assignee_email FROM project_issues i LEFT JOIN users u ON u.id = i.assignee_id WHERE i.project_id = :p"


async def _assignable(db, project) -> list:
    """People an issue can be given to: everyone who can see the project."""
    if project.visibility == "organisation":
        q = "SELECT id, email FROM users WHERE is_active ORDER BY lower(email)"
        return (await db.execute(text(q))).all()
    return (
        await db.execute(
            text(
                "SELECT id, email FROM users WHERE is_active AND (role = 'COMPANY_ADMIN' OR id = ANY(CAST(:m AS uuid[]))) ORDER BY lower(email)"
            ),
            {"m": list(project.member_ids)},
        )
    ).all()


async def _load(
    db, p: Principal, project_id: uuid.UUID, need: str = "viewer", *, archived_ok: bool = True
):
    project, role = await load_project(db, p, project_id, need, allow_archived=archived_ok)
    row = (
        await db.execute(text("SELECT member_ids FROM projects WHERE id=:i"), {"i": project_id})
    ).first()
    return type("P", (), {**project._mapping, "member_ids": row.member_ids})(), role


@router.get("/{project_id}/issues")
async def list_issues(
    project_id: uuid.UUID,
    status: str | None = Query(None, pattern="^(open|fixed|ignored|accepted_risk|active)$"),
    severity: str | None = Query(None, pattern="^(critical|serious|moderate|minor)$"),
    assignee: str | None = Query(None, pattern="^(me|none|[0-9a-f-]{36})$"),
    q: str | None = Query(None, max_length=200),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    p: Principal = Depends(current_principal),
):
    await ensure_flag("projects", p)
    where, params = [], {"p": project_id, "l": limit, "o": offset}
    if status == "active":
        where.append("i.status = 'open'")
    elif status:
        where.append("i.status = :st")
        params["st"] = status
    if severity:
        where.append("i.severity = :sev")
        params["sev"] = severity
    if assignee == "me":
        where.append("i.assignee_id = :me")
        params["me"] = p.user_id
    elif assignee == "none":
        where.append("i.assignee_id IS NULL")
    elif assignee:
        where.append("i.assignee_id = :as_")
        params["as_"] = uuid.UUID(assignee)
    if q:
        where.append("(i.title ILIKE :q OR i.rule ILIKE :q)")
        params["q"] = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    w = (" AND " + " AND ".join(where)) if where else ""
    async with psession(p) as db:
        await load_project(db, p, project_id, allow_archived=True)
        await core.sync_pending(db, p.org_id, project_id)
        rows = (
            await db.execute(
                text(
                    f"{BASE}{w} ORDER BY CASE i.status WHEN 'open' THEN 0 ELSE 1 END, {SEV_RANK}, i.pages_now DESC, i.title LIMIT :l OFFSET :o"
                ),
                params,
            )
        ).all()
        total = (
            await db.execute(
                text(f"SELECT count(*) FROM project_issues i WHERE i.project_id = :p{w}"), params
            )
        ).scalar_one()
        counts = {
            r.status: r.n
            for r in (
                await db.execute(
                    text(
                        "SELECT status, count(*) AS n FROM project_issues WHERE project_id=:p GROUP BY status"
                    ),
                    {"p": project_id},
                )
            ).all()
        }
        mine = (
            await db.execute(
                text(
                    "SELECT count(*) FROM project_issues WHERE project_id=:p AND assignee_id=:u AND status='open'"
                ),
                {"p": project_id, "u": p.user_id},
            )
        ).scalar_one()
        # What the most recent audit that was counted in changed: new, no longer found, reopened.
        latest = (
            await db.execute(
                text(
                    "SELECT kind, count(*) AS n FROM project_issue_events WHERE project_id=:p AND kind IN ('detected', 'resolved', 'reopened') "
                    "AND audit_id = (SELECT id FROM scan_jobs WHERE project_id=:p AND issues_synced_at IS NOT NULL "
                    "ORDER BY coalesce(finished_at, created_at) DESC, created_at DESC LIMIT 1) GROUP BY kind"
                ),
                {"p": project_id},
            )
        ).all()
    return {
        "total": total,
        "issues": [_issue_json(r) for r in rows],
        "counts": {k: counts.get(k, 0) for k in core.STATUSES}
        | {"all": sum(counts.values()), "mine": mine},
        "last_audit": {r.kind: r.n for r in latest},
    }


@router.get("/{project_id}/assignees")
async def assignees(project_id: uuid.UUID, p: Principal = Depends(current_principal)):
    await ensure_flag("projects", p)
    async with psession(p) as db:
        project, _ = await _load(db, p, project_id)
        people = await _assignable(db, project)
    return {"people": [{"id": str(u.id), "email": u.email} for u in people]}


@router.get("/{project_id}/issues/{issue_id}")
async def get_issue(
    project_id: uuid.UUID, issue_id: uuid.UUID, p: Principal = Depends(current_principal)
):
    await ensure_flag("projects", p)
    reg = get_registry()
    async with psession(p) as db:
        await load_project(db, p, project_id, allow_archived=True)
        await core.sync_pending(db, p.org_id, project_id)
        r = (
            await db.execute(text(f"{BASE} AND i.id = :i"), {"p": project_id, "i": issue_id})
        ).first()
        if r is None:
            raise problem(404, "We could not find that issue.")
        pages = (
            await db.execute(
                text(
                    "SELECT url, found, first_seen_at, last_seen_at FROM project_issue_pages WHERE issue_id=:i ORDER BY found DESC, url LIMIT 500"
                ),
                {"i": issue_id},
            )
        ).all()
        events = (
            await db.execute(
                text(
                    "SELECT e.id, e.kind, e.audit_id, e.detail, e.created_at, u.email AS actor FROM project_issue_events e "
                    "LEFT JOIN users u ON u.id = e.actor_id WHERE e.issue_id=:i ORDER BY e.created_at DESC, e.id LIMIT 200"
                ),
                {"i": issue_id},
            )
        ).all()
        ex = (
            await db.execute(
                text(
                    "SELECT f.id, f.scan_id, f.html, f.css, f.message, pg.url FROM scan_findings f JOIN scan_pages pg ON pg.id = f.page_id "
                    "JOIN scan_jobs j ON j.id = f.scan_id WHERE j.project_id=:p AND f.cluster_key=:k AND f.kind='violation' "
                    "ORDER BY j.created_at DESC, pg.url LIMIT 1"
                ),
                {"p": project_id, "k": r.fingerprint},
            )
        ).first()
        fix = (
            await db.execute(
                text(
                    "SELECT fs.id, fs.fixed_html, fs.original_html, fs.explanation, fs.finished_at, fs.scan_id, fs.finding_id, fs.from_cache "
                    "FROM fix_suggestions fs JOIN scan_findings f ON f.id = fs.finding_id JOIN scan_jobs j ON j.id = f.scan_id "
                    "WHERE j.project_id=:p AND f.cluster_key=:k AND fs.status='READY' AND fs.fixed_html IS NOT NULL ORDER BY fs.finished_at DESC NULLS LAST LIMIT 1"
                ),
                {"p": project_id, "k": r.fingerprint},
            )
        ).first()
    guide = reg.content.get(r.rule)
    return {
        **_issue_json(r),
        "pages": [
            {
                "url": x.url,
                "found": x.found,
                "first_seen_at": x.first_seen_at,
                "last_seen_at": x.last_seen_at,
            }
            for x in pages
        ],
        "events": [
            {
                "id": str(e.id),
                "kind": e.kind,
                "actor": e.actor,
                "audit_id": str(e.audit_id) if e.audit_id else None,
                "detail": e.detail,
                "at": e.created_at,
            }
            for e in events
        ],
        "example": {
            "html": ex.html,
            "css": ex.css,
            "message": ex.message,
            "url": ex.url,
            "scan_id": str(ex.scan_id),
            "finding_id": str(ex.id),
        }
        if ex
        else None,
        "fix": {
            "id": str(fix.id),
            "fixed_html": fix.fixed_html,
            "original_html": fix.original_html,
            "explanation": fix.explanation,
            "made_at": fix.finished_at,
            "scan_id": str(fix.scan_id),
            "finding_id": str(fix.finding_id),
            "reused": fix.from_cache,
        }
        if fix
        else None,
        "guidance": {
            "summary": guide.summary,
            "steps": list(guide.steps[:4]),
            "draft": guide.status == "draft",
        }
        if guide
        else None,
    }


@router.patch("/{project_id}/issues/{issue_id}")
async def update_issue(
    project_id: uuid.UUID,
    issue_id: uuid.UUID,
    body: IssuePatch,
    p: Principal = Depends(current_principal),
):
    await ensure_flag("projects", p)
    fields = body.model_fields_set
    if not fields:
        raise problem(422, "Nothing to change.")
    told_assignee = None
    async with psession(p) as db:
        project, role = await _load(db, p, project_id, "contributor", archived_ok=False)
        cur = (
            await db.execute(
                text("SELECT * FROM project_issues WHERE id=:i AND project_id=:p FOR UPDATE"),
                {"i": issue_id, "p": project_id},
            )
        ).first()
        if cur is None:
            raise problem(404, "We could not find that issue.")
        if "status" in fields and body.status and body.status != cur.status:
            note = (body.note or "").strip()
            if body.status in core.NEEDS_REASON and len(note) < 5:
                raise problem(
                    422,
                    "Say why, in a few words. The reason is kept with the issue.",
                    "note",
                    code="reason_required",
                )
            await db.execute(
                text(
                    "UPDATE project_issues SET status=CAST(:s AS varchar), status_note=:n, fixed_at = CASE WHEN CAST(:s AS varchar) = 'fixed' THEN now() ELSE NULL END, updated_at=now() WHERE id=:i"
                ),
                {"s": body.status, "n": note or None, "i": issue_id},
            )
            await core._event(
                db,
                p.org_id,
                project_id,
                issue_id,
                "status",
                actor=p.user_id,
                **{"from": cur.status, "to": body.status, "note": note},
            )
        if "assignee_id" in fields and body.assignee_id != cur.assignee_id:
            if body.assignee_id is not None and body.assignee_id not in {
                u.id for u in await _assignable(db, project)
            }:
                raise problem(
                    422,
                    "That person cannot see this project.",
                    "assignee_id",
                    code="assignee_not_allowed",
                )
            await db.execute(
                text("UPDATE project_issues SET assignee_id=:a, updated_at=now() WHERE id=:i"),
                {"a": body.assignee_id, "i": issue_id},
            )
            who = None
            if body.assignee_id:
                who = (
                    await db.execute(
                        text("SELECT email FROM users WHERE id=:u"), {"u": body.assignee_id}
                    )
                ).scalar_one()
            await core._event(
                db, p.org_id, project_id, issue_id, "assigned", actor=p.user_id, to=who
            )
            told_assignee = body.assignee_id
        db.add(
            AuditLog(
                organization_id=p.org_id,
                actor_user_id=p.user_id,
                action="project.issue_updated",
                detail={
                    "project_id": str(project_id),
                    "issue_id": str(issue_id),
                    "fields": sorted(fields),
                },
            )
        )
    if told_assignee:
        await core.announce_assignment(p.org_id, issue_id, told_assignee, p.user_id)
    return await get_issue(project_id, issue_id, p)


@router.post("/{project_id}/issues/{issue_id}/comments", status_code=201)
async def add_comment(
    project_id: uuid.UUID,
    issue_id: uuid.UUID,
    body: CommentIn,
    p: Principal = Depends(current_principal),
):
    await ensure_flag("projects", p)
    text_ = body.body.strip()
    if not text_:
        raise problem(422, "Write something first.", "body")
    async with psession(p) as db:
        await _load(db, p, project_id, "contributor", archived_ok=False)
        if (
            await db.execute(
                text("SELECT 1 FROM project_issues WHERE id=:i AND project_id=:p"),
                {"i": issue_id, "p": project_id},
            )
        ).first() is None:
            raise problem(404, "We could not find that issue.")
        await core._event(
            db, p.org_id, project_id, issue_id, "comment", actor=p.user_id, body=text_
        )
    await core.announce_comment(p.org_id, issue_id, p.user_id, text_)
    return {"ok": True}
