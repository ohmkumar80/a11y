"""AI-drafted fix suggestions for a document: start a run, read its result (ADR 0026).

A run is a background job on the documents worker (it reads the file and may show pictures to a model). It stores only
*suggestions*; the fix page puts them into the form for a person to check, and nothing changes in the file until a person builds
a fix. A run needs no document pages: building the fixed copy is what uses them."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from . import data_policy, document_fixes
from .celery_app import celery_app
from .config import get_config
from .db import tenant_session
from .models import DocumentAIRun

log = logging.getLogger(__name__)
STALE = timedelta(minutes=30)  # a long document can take a while: 200 images at a few seconds each


class AIRunRefused(Exception):
    def __init__(self, http_status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.http_status, self.code, self.message = http_status, code, message


async def policy(org_id: uuid.UUID, plan_id: str | None = None):
    plan_id = plan_id or await data_policy.plan_of(org_id)
    return (await get_config().effective("documents.ai_fix", org_id=org_id, plan_id=plan_id)).value


async def availability(org_id: uuid.UUID) -> dict:
    """Whether the fix page may offer 'Suggest fixes with AI', and if not, why (in plain words)."""
    plan_id = await data_policy.plan_of(org_id)
    cfg = await policy(org_id, plan_id)
    if not cfg.enabled:
        return {"available": False, "why": "AI suggestions are switched off for your account."}
    eff = await data_policy.effective(org_id, plan_id)
    if not eff.ai_on_documents:
        return {
            "available": False,
            "why": "Your data policy does not let AI read your documents. An administrator can change this on the data policy page.",
            "policy_blocked": True,
        }
    return {"available": True, "why": ""}


async def latest(org_id: uuid.UUID, doc_id: uuid.UUID) -> DocumentAIRun | None:
    """The newest run for a document. A run that never finished (a crash) is marked failed here, so nothing waits forever."""
    async with tenant_session(org_id) as db:
        run = (
            await db.execute(
                select(DocumentAIRun)
                .where(DocumentAIRun.document_id == doc_id)
                .order_by(DocumentAIRun.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if (
            run is not None
            and run.status in ("QUEUED", "RUNNING")
            and run.updated_at < datetime.now(UTC) - STALE
        ):
            run.status = "FAILED"
            run.error_code = "timed_out"
            run.error_detail = "The suggestions took too long and were stopped. Please try again."
            run.finished_at = run.updated_at = datetime.now(UTC)
        return run


async def start(org_id: uuid.UUID, user_id: uuid.UUID | None, doc_id: uuid.UUID) -> DocumentAIRun:
    avail = await availability(org_id)
    if not avail["available"]:
        raise AIRunRefused(
            403,
            "ai_blocked_by_policy" if avail.get("policy_blocked") else "ai_disabled",
            avail["why"],
        )
    async with tenant_session(org_id) as db:
        try:
            _doc, audit = await document_fixes._editable(db, doc_id)
        except document_fixes.FixRefused as r:
            raise AIRunRefused(r.http_status, r.code, r.message) from None
        run = DocumentAIRun(
            id=uuid.uuid4(),
            organization_id=org_id,
            document_id=doc_id,
            audit_id=audit.id,
            status="QUEUED",
            created_by=user_id,
        )
        db.add(run)
        try:
            await db.flush()
        except IntegrityError:
            raise AIRunRefused(
                409, "ai_running", "Suggestions are already being made for this document."
            ) from None
    try:
        celery_app.send_task("docs.suggest_fixes", args=[str(org_id), str(run.id)], queue="docs")
    except Exception:  # noqa: BLE001
        log.warning("could not enqueue AI run %s", run.id)
        async with tenant_session(org_id) as db:
            r = await db.get(DocumentAIRun, run.id)
            r.status, r.error_code = "FAILED", "queue_unavailable"
            r.error_detail = "We could not start this just now. Please try again in a moment."
            r.finished_at = r.updated_at = datetime.now(UTC)
        raise AIRunRefused(
            503, "queue_unavailable", "We could not start this just now. Please try again."
        ) from None
    return run
