# ruff: noqa: S608  (the only text put into the SQL is this module's own constants; every value is a bound parameter)
"""Read-only share links for people outside the organisation (ADR 0034, US-379).

Managers and organisation administrators create and withdraw links. The public endpoints show a project's health, its issues with their status and its
finished reports, and nothing that could identify or change anything: no people, no assignees, no comments, no reasons, no activity, no settings.
The token is shown once. Only its hash is stored. Every answer says "not found" for a token that is wrong, expired or withdrawn."""

import hashlib
import re
import secrets
import time
import uuid
from datetime import UTC, datetime, timedelta

from a11y_core import flags, project_issues, sr_summary
from a11y_core.db import tenant_session
from a11y_core.models import AuditLog
from a11y_core.settings import get_settings
from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from redis.asyncio import Redis
from sqlalchemy import text

from ..deps import current_principal, ensure_flag
from ..projects import load_project, problem, psession
from ..security import Principal

router = APIRouter(tags=["projects"])
PREFIX = "a11yshare"
MAX_DAYS = 90
MAX_ACTIVE = 10
PER_MINUTE = 60
TOKEN_RE = re.compile(r"^a11yshare_([0-9a-f]{32})_[A-Za-z0-9_-]{32,100}$")
NOT_FOUND = "This link is not valid, has expired or was withdrawn."
PRIVATE = {
    "Cache-Control": "no-store",
    "X-Robots-Tag": "noindex, nofollow",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}


# ADR 0036: findings from signed-in pages keep a short piece of each page's code, which can hold what the test account sees.
SIGNED_IN_NOTICE = (
    "This project audits pages behind a sign-in. A shared view lists those pages' addresses and short pieces of their code. "
    "Share it only with people you would trust with what the test account can see."
)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class LinkIn(BaseModel):
    label: str = Field(min_length=1, max_length=100)
    days: int = Field(30, ge=1, le=MAX_DAYS)


def _state(r) -> str:
    if r.revoked_at is not None:
        return "revoked"
    return "expired" if r.expires_at <= datetime.now(UTC) else "active"


# --- managing links ----------------------------------------------------------------------------------------------------------------------
@router.post("/projects/{project_id}/share-links", status_code=status.HTTP_201_CREATED)
async def create_link(
    project_id: uuid.UUID, body: LinkIn, p: Principal = Depends(current_principal)
):
    await ensure_flag("projects", p)
    label = " ".join(body.label.split())
    if not label:
        raise problem(422, "Give the link a name, for example the name of the auditor.", "label")
    token = f"{PREFIX}_{p.org_id.hex}_{secrets.token_urlsafe(32)}"
    lid = uuid.uuid4()
    expires = datetime.now(UTC) + timedelta(days=body.days)
    async with psession(p) as db:
        await load_project(db, p, project_id, "manager")
        active = (
            await db.execute(
                text(
                    "SELECT count(*) FROM project_share_links WHERE project_id=:p AND revoked_at IS NULL AND expires_at > now()"
                ),
                {"p": project_id},
            )
        ).scalar_one()
        if active >= MAX_ACTIVE:
            raise problem(
                409,
                f"A project can have {MAX_ACTIVE} active share links. Withdraw one first.",
                code="too_many_links",
            )
        await db.execute(
            text(
                "INSERT INTO project_share_links (id, organization_id, project_id, label, token_hash, created_by, expires_at) VALUES (:i, :o, :p, :l, :h, :u, :e)"
            ),
            {
                "i": lid,
                "o": p.org_id,
                "p": project_id,
                "l": label,
                "h": hash_token(token),
                "u": p.user_id,
                "e": expires,
            },
        )
        db.add(
            AuditLog(
                organization_id=p.org_id,
                actor_user_id=p.user_id,
                action="project.share_created",
                detail={
                    "project_id": str(project_id),
                    "link_id": str(lid),
                    "label": label,
                    "days": body.days,
                },
            )
        )
    return {
        "id": str(lid),
        "token": token,
        "path": f"/share#{token}",
        "expires_at": expires,
        "notice": "Copy the link now. It cannot be shown again; if you lose it, withdraw it and make a new one.",
    }


@router.get("/projects/{project_id}/share-links")
async def list_links(project_id: uuid.UUID, p: Principal = Depends(current_principal)):
    await ensure_flag("projects", p)
    async with psession(p) as db:
        await load_project(db, p, project_id, "manager", allow_archived=True)
        rows = (
            await db.execute(
                text(
                    "SELECT l.id, l.label, l.created_at, l.expires_at, l.revoked_at, l.last_used_at, l.use_count, u.email AS creator "
                    "FROM project_share_links l LEFT JOIN users u ON u.id = l.created_by WHERE l.project_id=:p ORDER BY l.created_at DESC LIMIT 100"
                ),
                {"p": project_id},
            )
        ).all()
        has_login = (
            await db.execute(
                text("SELECT 1 FROM project_logins WHERE project_id=:p"), {"p": project_id}
            )
        ).first() is not None
    return {
        "max_days": MAX_DAYS,
        "max_active": MAX_ACTIVE,
        "signed_in_notice": SIGNED_IN_NOTICE if has_login else None,
        "links": [
            {
                "id": str(r.id),
                "label": r.label,
                "state": _state(r),
                "created_at": r.created_at,
                "expires_at": r.expires_at,
                "last_used_at": r.last_used_at,
                "use_count": r.use_count,
                "created_by": r.creator,
            }
            for r in rows
        ],
    }


@router.delete(
    "/projects/{project_id}/share-links/{link_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def revoke_link(
    project_id: uuid.UUID, link_id: uuid.UUID, p: Principal = Depends(current_principal)
):
    await ensure_flag("projects", p)
    async with psession(p) as db:
        await load_project(db, p, project_id, "manager", allow_archived=True)
        done = (
            await db.execute(
                text(
                    "UPDATE project_share_links SET revoked_at = now() WHERE id=:i AND project_id=:p AND revoked_at IS NULL RETURNING id"
                ),
                {"i": link_id, "p": project_id},
            )
        ).first()
        if done is None:
            raise problem(404, "We could not find an active link with that id.")
        db.add(
            AuditLog(
                organization_id=p.org_id,
                actor_user_id=p.user_id,
                action="project.share_revoked",
                detail={"project_id": str(project_id), "link_id": str(link_id)},
            )
        )


# --- what the link shows ---------------------------------------------------------------------------------------------------------------------
async def _rate_limit(key: str) -> None:
    r = Redis.from_url(get_settings().redis_url)
    try:
        k = f"rl:share:{key}:{int(time.time() // 60)}"
        n = await r.incr(k)
        if n == 1:
            await r.expire(k, 90)
    except Exception:  # noqa: BLE001 - if Redis is down the link still works; the token is unguessable
        return
    finally:
        await r.aclose()
    if n > PER_MINUTE:
        raise HTTPException(
            429,
            detail={
                "detail": "Too many requests. Wait a minute and try again.",
                "code": "rate_limited",
            },
            headers={"Retry-After": "60", **PRIVATE},
        )


async def _open(token: str):
    """(organisation, link row) for a token that is valid now, else a generic 404."""
    m = TOKEN_RE.match(token or "")
    if not m:
        raise HTTPException(404, detail={"detail": NOT_FOUND}, headers=PRIVATE)
    org_id = uuid.UUID(hex=m.group(1))
    h = hash_token(token)
    await _rate_limit(h[:16])
    async with tenant_session(org_id, org_admin=True) as db:
        link = (
            await db.execute(
                text(
                    "SELECT l.id, l.project_id, l.expires_at, l.label FROM project_share_links l WHERE l.token_hash=:h AND l.revoked_at IS NULL AND l.expires_at > now()"
                ),
                {"h": h},
            )
        ).first()
        if link is None:
            raise HTTPException(404, detail={"detail": NOT_FOUND}, headers=PRIVATE)
        plan = (await db.execute(text("SELECT plan_id FROM subscriptions"))).scalar_one_or_none()
    if not await flags.enabled("projects", org_id=org_id, plan_id=plan):
        raise HTTPException(404, detail={"detail": NOT_FOUND}, headers=PRIVATE)
    return org_id, link


def _shared_screen_reader(sr: dict | None) -> dict | None:
    """What a shared link shows of the screen reader audit: confirmed problems only, by kind, with the criteria, the pages and the label.
    Not the items still waiting for a person, and nothing taken from the pages (no spoken text, names, reasons, notes or pictures)."""
    if sr is None:
        return None
    return {
        "label": sr["label"],
        "pages_read": sr["pages_read"],
        "pages_failed": sr["pages_failed"],
        "pages_cut_short": sr["pages_cut_short"],
        "problems": sr["counts"]["problems"],
        "by_kind": [
            {
                "title": k["title"],
                "severity": k["severity"],
                "criteria": [f"WCAG {c}" for c in k["sc"]],
                "places": k["places"],
                "pages": k["pages"],
                "page_urls": k["page_urls"],
                "pages_more": k["pages_more"],
            }
            for k in sr["problems_by_kind"]
        ],
        "note": "Made by a virtual screen reader that follows the page's accessibility information, with an AI check on the doubtful items. "
        "It is not a test with NVDA, JAWS, VoiceOver or TalkBack. Only problems that were confirmed are listed.",
    }


@router.get("/share/{token}")
async def view(token: str, response: Response):
    org_id, link = await _open(token)
    response.headers.update(PRIVATE)
    async with tenant_session(org_id, org_admin=True) as db:
        proj = (
            await db.execute(
                text("SELECT id, name, base_url, archived_at, branding FROM projects WHERE id=:p"),
                {"p": link.project_id},
            )
        ).first()
        if proj is None:
            raise HTTPException(404, detail={"detail": NOT_FOUND}, headers=PRIVATE)
        await project_issues.sync_pending(db, org_id, link.project_id)
        await db.execute(
            text(
                "UPDATE project_share_links SET last_used_at = now(), use_count = use_count + 1 WHERE id=:i"
            ),
            {"i": link.id},
        )
        issues = (
            await db.execute(
                text(
                    "SELECT title, rule, sc, severity, status, pages_now, first_seen_at, last_seen_at FROM project_issues WHERE project_id=:p "
                    "ORDER BY CASE status WHEN 'open' THEN 0 ELSE 1 END, CASE severity WHEN 'critical' THEN 0 WHEN 'serious' THEN 1 WHEN 'moderate' THEN 2 ELSE 3 END, pages_now DESC, title LIMIT 300"
                ),
                {"p": link.project_id},
            )
        ).all()
        counts = {
            r.status: r.n
            for r in (
                await db.execute(
                    text(
                        "SELECT status, count(*) AS n FROM project_issues WHERE project_id=:p GROUP BY status"
                    ),
                    {"p": link.project_id},
                )
            ).all()
        }
        sev = {
            r.severity: r.n
            for r in (
                await db.execute(
                    text(
                        "SELECT severity, count(*) AS n FROM project_issues WHERE project_id=:p AND status='open' GROUP BY severity"
                    ),
                    {"p": link.project_id},
                )
            ).all()
        }
        last = (
            await db.execute(
                text(
                    "SELECT id, finished_at, pages_scanned FROM scan_jobs WHERE project_id=:p AND status='SUCCEEDED' ORDER BY finished_at DESC NULLS LAST LIMIT 1"
                ),
                {"p": link.project_id},
            )
        ).first()
        reports = (
            await db.execute(
                text(
                    "SELECT id, kind, standard, created_at, size_bytes, scope FROM reports WHERE project_id=:p AND status='READY' ORDER BY created_at DESC LIMIT 50"
                ),
                {"p": link.project_id},
            )
        ).all()
        # ADR 0037: confirmed screen reader problems of the latest audit, with no text from the pages (see sr_summary).
        screen_reader = None
        if last is not None:
            plan = (
                await db.execute(text("SELECT plan_id FROM subscriptions"))
            ).scalar_one_or_none()
            if await flags.enabled("screen_reader_audit", org_id=org_id, plan_id=plan):
                screen_reader = await sr_summary.load(db, last.id, with_problems=True)
    return {
        "project": {
            "name": proj.name,
            "url": proj.base_url,
            "archived": proj.archived_at is not None,
            "organisation": (proj.branding or {}).get("organisation_name") or None,
        },
        "link": {"label": link.label, "expires_at": link.expires_at},
        "last_audit": {"finished_at": last.finished_at, "pages": last.pages_scanned}
        if last
        else None,
        "issue_counts": {k: counts.get(k, 0) for k in project_issues.STATUSES}
        | {"open_by_severity": {s: sev.get(s, 0) for s in project_issues.SEVERITIES}},
        "issues": [
            {
                "title": i.title,
                "rule": i.rule,
                "criteria": [f"WCAG {c}" for c in i.sc],
                "severity": i.severity,
                "status": i.status,
                "pages_now": i.pages_now,
                "first_seen_at": i.first_seen_at,
                "last_seen_at": i.last_seen_at,
            }
            for i in issues
        ],
        "reports": [
            {
                "id": str(r.id),
                "kind": r.kind,
                "standard": r.standard,
                "created_at": r.created_at,
                "size_bytes": r.size_bytes,
                "pages": (r.scope or {}).get("results"),
            }
            for r in reports
        ],
        "screen_reader": _shared_screen_reader(screen_reader),
        "disclaimer": "Automated tests cover only part of WCAG. This is not a statement of conformance.",
    }


MIME = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "csv": "text/csv; charset=utf-8",
}


@router.get("/share/{token}/reports/{report_id}")
async def download(token: str, report_id: uuid.UUID):
    org_id, link = await _open(token)
    async with tenant_session(org_id, org_admin=True) as db:
        r = (
            await db.execute(
                text(
                    "SELECT kind, status, content, created_at FROM reports WHERE id=:i AND project_id=:p"
                ),
                {"i": report_id, "p": link.project_id},
            )
        ).first()
        host = (
            await db.execute(
                text("SELECT coalesce(host, 'project') FROM projects WHERE id=:p"),
                {"p": link.project_id},
            )
        ).scalar_one()
    if r is None or r.status != "READY" or r.content is None:
        raise HTTPException(
            404, detail={"detail": "That report is not available."}, headers=PRIVATE
        )
    ext = r.kind.split("_")[1]
    name = f"a11y-{re.sub(r'[^a-z0-9.-]', '-', host.lower())}-{r.created_at:%Y-%m-%d}.{ext}"
    return Response(
        bytes(r.content),
        media_type=MIME[ext],
        headers={**PRIVATE, "Content-Disposition": f'attachment; filename="{name}"'},
    )
