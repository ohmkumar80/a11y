"""Which results a project report or VPAT covers (ADR 0033), and the evidence a project VPAT is drafted from.

A *result* is one page of one audit that was audited (a ``scan_pages`` row with status OK). A report is built from a fixed list of results,
chosen when the report is requested and stored on it, so it can be explained and rebuilt later whatever happens to the project afterwards."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .rules import get_registry
from .vpat import default_criteria

MAX_RESULTS = 1000
DEFAULT_DAYS = 30


class ScopeError(Exception):
    """The scope cannot be turned into a report. The message is shown to the person as it is."""

    def __init__(self, message: str, code: str = "bad_scope") -> None:
        super().__init__(message)
        self.message, self.code = message, code


@dataclass
class ResolvedScope:
    mode: str  # audit | latest | pages
    result_ids: list[uuid.UUID]
    scan_ids: list[uuid.UUID]
    pages_found: int
    days: int | None
    first_at: datetime | None
    last_at: datetime | None
    stale: int
    audit_id: uuid.UUID | None = None
    page_ids: list[uuid.UUID] = field(default_factory=list)

    def as_json(self) -> dict:
        return {
            "mode": self.mode,
            "audit_id": str(self.audit_id) if self.audit_id else None,
            "days": self.days,
            "page_ids": [str(p) for p in self.page_ids],
            "pages_found": self.pages_found,
            "results": len(self.result_ids),
            "audits": len(self.scan_ids),
            "first_at": self.first_at.isoformat() if self.first_at else None,
            "last_at": self.last_at.isoformat() if self.last_at else None,
            "stale": self.stale,
        }


async def _pages_found(db: AsyncSession, project_id: uuid.UUID) -> int:
    return (
        await db.execute(
            text("SELECT count(*) FROM project_pages WHERE project_id=:p AND removed_at IS NULL"),
            {"p": project_id},
        )
    ).scalar_one()


async def latest_results(
    db: AsyncSession, project_id: uuid.UUID, urls: list[str] | None = None
) -> list:
    """The most recent result for each address, from the project's audits that have ended."""
    return (
        await db.execute(
            text(
                "SELECT DISTINCT ON (sp.url) sp.id, sp.scan_id, sp.url, sp.scanned_at FROM scan_pages sp "
                "JOIN scan_jobs j ON j.id = sp.scan_id WHERE j.project_id = :p AND sp.status = 'OK' AND j.status IN ('SUCCEEDED', 'FAILED') "
                "AND (CAST(:urls AS text[]) IS NULL OR sp.url = ANY(CAST(:urls AS text[]))) ORDER BY sp.url, sp.scanned_at DESC"
            ),
            {"p": project_id, "urls": urls},
        )
    ).all()


async def resolve_scope(
    db: AsyncSession,
    project_id: uuid.UUID,
    *,
    mode: str,
    now: datetime,
    audit_id: uuid.UUID | None = None,
    days: int | None = None,
    page_ids: list[uuid.UUID] | None = None,
) -> ResolvedScope:
    """Turn a person's choice into the list of results a report will use. Raises ScopeError with a plain message."""
    found = await _pages_found(db, project_id)
    if mode == "audit":
        if audit_id is None:
            raise ScopeError("Choose the audit to report on.")
        job = (
            await db.execute(
                text("SELECT id, status FROM scan_jobs WHERE id=:i AND project_id=:p"),
                {"i": audit_id, "p": project_id},
            )
        ).first()
        if job is None:
            raise ScopeError("That audit is not in this project.", "audit_not_found")
        if job.status in ("QUEUED", "RUNNING"):
            raise ScopeError("That audit is still running. Wait for it to finish.", "audit_running")
        rows = (
            await db.execute(
                text(
                    "SELECT id, scan_id, url, scanned_at FROM scan_pages WHERE scan_id=:i AND status='OK' ORDER BY url"
                ),
                {"i": audit_id},
            )
        ).all()
        days = None
    elif mode in ("latest", "pages"):
        days = DEFAULT_DAYS if days is None else days
        if not 1 <= days <= 3650:
            raise ScopeError("Choose a number of days between 1 and 3650.", "bad_days")
        urls = None
        if mode == "pages":
            if not page_ids:
                raise ScopeError("Choose pages on the Pages tab first.", "no_pages_chosen")
            urls = [
                r[0]
                for r in (
                    await db.execute(
                        text(
                            "SELECT url FROM project_pages WHERE project_id=:p AND id = ANY(CAST(:ids AS uuid[]))"
                        ),
                        {"p": project_id, "ids": page_ids},
                    )
                ).all()
            ]
            if not urls:
                raise ScopeError("None of the chosen pages are in this project.", "no_pages_chosen")
        rows = await latest_results(db, project_id, urls)
    else:
        raise ScopeError("Unknown scope.")
    if not rows:
        raise ScopeError(
            "There are no audited pages to report on yet."
            if mode != "pages"
            else "None of the chosen pages has been audited yet.",
            "no_results",
        )
    if len(rows) > MAX_RESULTS:
        raise ScopeError(
            f"A report can cover up to {MAX_RESULTS} pages. This scope has {len(rows)}; choose fewer pages.",
            "too_many_results",
        )
    cutoff = now - timedelta(days=days) if days else None
    stale = sum(1 for r in rows if cutoff and r.scanned_at < cutoff)
    return ResolvedScope(
        mode=mode,
        result_ids=[r.id for r in rows],
        scan_ids=sorted({r.scan_id for r in rows}, key=str),
        pages_found=found,
        days=days,
        first_at=min(r.scanned_at for r in rows),
        last_at=max(r.scanned_at for r in rows),
        stale=stale,
        audit_id=audit_id,
        page_ids=page_ids or [],
    )


# --- project VPAT --------------------------------------------------------------------------------------------------------------------
async def load_results_evidence(
    db: AsyncSession, result_ids: list[uuid.UUID]
) -> tuple[dict[str, dict], int]:
    """Per criterion: failures, pages with a failure, items to review, over exactly these results."""
    rows = (
        await db.execute(
            text(
                "SELECT sc, kind, count(*) AS n, count(DISTINCT page_id) AS p FROM "
                "(SELECT unnest(sc) AS sc, kind, page_id FROM scan_findings WHERE page_id = ANY(CAST(:r AS uuid[]))) x GROUP BY sc, kind"
            ),
            {"r": result_ids},
        )
    ).all()
    per: dict[str, dict] = {}
    for r in rows:
        e = per.setdefault(r.sc, {"failures": 0, "pages": 0, "review": 0})
        if r.kind == "violation":
            e["failures"], e["pages"] = r.n, r.p
        elif r.kind == "needs_review":
            e["review"] = r.n
    return per, len(result_ids)


async def create_project_draft(
    db: AsyncSession,
    org_id: uuid.UUID,
    project_id: uuid.UUID,
    standard_id: str,
    edition: str,
    user_id: uuid.UUID | None,
    *,
    product: dict,
    now: datetime,
    rebuild: bool = False,
) -> tuple[uuid.UUID, ResolvedScope]:
    """The project's VPAT draft for a standard and edition, built from the latest result of every audited page. Returns the existing draft
    unless ``rebuild`` is set; a rebuild replaces the drafted rows and is refused for a signed-off VPAT (reopen it first)."""
    reg = get_registry()
    scope = await resolve_scope(db, project_id, mode="latest", now=now, days=3650)
    existing = (
        await db.execute(
            text(
                "SELECT id, status FROM vpat_reports WHERE project_id=:p AND standard=:s AND edition=:e FOR UPDATE"
            ),
            {"p": project_id, "s": standard_id, "e": edition},
        )
    ).first()
    if existing and not rebuild:
        return existing.id, scope
    if existing and existing.status == "SIGNED_OFF":
        raise ScopeError(
            "This VPAT is signed off. Reopen it before rebuilding it from the latest results.",
            "vpat_locked",
        )
    per, scanned = await load_results_evidence(db, scope.result_ids)
    rows = default_criteria(reg, standard_id, per, scanned)
    params = {
        "o": org_id, "p": project_id, "st": standard_id, "e": edition, "u": user_id, "m": reg.review["status"],
        "pr": json.dumps({"name": product.get("name", ""), "version": product.get("version", ""), "description": "", "contact": product.get("contact", ""), "notes": ""}),
        "c": json.dumps([r.model_dump() for r in rows]),
        "scans": scope.scan_ids, "res": scope.result_ids,
    }  # fmt: skip
    if existing:
        await db.execute(
            text(
                "UPDATE vpat_reports SET criteria=CAST(:c AS jsonb), scan_ids=CAST(:scans AS uuid[]), result_ids=CAST(:res AS uuid[]), "
                "mapping_review=:m, updated_at=now() WHERE id=:i"
            ),
            params | {"i": existing.id},
        )
        return existing.id, scope
    vid = uuid.uuid4()
    await db.execute(
        text(
            "INSERT INTO vpat_reports (id, organization_id, project_id, standard, edition, product, criteria, mapping_review, created_by, scan_ids, result_ids) "
            "VALUES (:i, :o, :p, :st, :e, CAST(:pr AS jsonb), CAST(:c AS jsonb), :m, :u, CAST(:scans AS uuid[]), CAST(:res AS uuid[]))"
        ),
        params | {"i": vid},
    )
    return vid, scope
