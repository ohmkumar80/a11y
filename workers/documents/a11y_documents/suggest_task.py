"""The ``docs.suggest_fixes`` task: draft fixes for a document with AI and store them as suggestions (ADR 0026).

Reads the file only through `documents.load_clean`. Writes nothing to the file and charges no pages. Idempotent: a finished run
is never changed by a redelivered task. If the organisation's data policy forbids AI on its documents the run fails closed with
the policy's own words, before anything is read."""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import UTC, datetime

from a11y_core import data_policy, doc_ai, documents
from a11y_core.celery_app import celery_app
from a11y_core.db import dispose_engines, tenant_session
from a11y_core.models import DocumentAIRun, DocumentAudit, DocumentStatus
from a11y_core.org_storage import OwnStorageError
from a11y_core.storage import StorageError

from .ai_suggest import AIBlocked, build_suggestions

log = logging.getLogger(__name__)
SYSTEM_FAULT = "We could not make suggestions because of a problem on our side. Nothing was changed. Please try again later."


async def _finish(org_id, run_id, *, status: str, result=None, code=None, detail=None) -> str:
    async with tenant_session(org_id) as db:
        r = await db.get(DocumentAIRun, run_id)
        if r is None or r.status in ("READY", "FAILED"):
            return r.status if r else "GONE"
        r.status = status
        r.result = result or {}
        r.error_code, r.error_detail = code, detail
        r.finished_at = r.updated_at = datetime.now(UTC)
    return status


async def run_suggest(org_id: uuid.UUID, run_id: uuid.UUID, gateway=None) -> str:
    async with tenant_session(org_id) as db:
        r = await db.get(DocumentAIRun, run_id)
        if r is None or r.status in ("READY", "FAILED"):
            return r.status if r else "GONE"
        r.status, r.started_at, r.updated_at = "RUNNING", datetime.now(UTC), datetime.now(UTC)
        doc = await documents.get_document(db, r.document_id)
        audit = await db.get(DocumentAudit, r.audit_id) if r.audit_id else None
        kind = doc.kind if doc is not None else "pdf"
        structure = dict(audit.structure or {}) if audit is not None else {}
        data = None
        own_msg = None
        if doc is not None and doc.status == DocumentStatus.CLEAN:
            try:
                data = await documents.load_clean(db, doc)
            except (documents.NotReadable, StorageError, ValueError) as e:
                log.error("AI run %s could not read its document: %s", run_id, e)
                data = b""
                if isinstance(e, OwnStorageError):
                    own_msg = e.user_message
    if data is None:
        return await _finish(
            org_id,
            run_id,
            status="FAILED",
            code="document_gone",
            detail="The file was deleted before suggestions could be made.",
        )
    if data == b"" or not structure:
        if own_msg:
            return await _finish(
                org_id, run_id, status="FAILED", code="own_storage", detail=own_msg
            )
        return await _finish(
            org_id, run_id, status="FAILED", code="system_fault", detail=SYSTEM_FAULT
        )
    try:
        plan_id = await data_policy.plan_of(org_id)
        cfg = await doc_ai.policy(org_id, plan_id)
        found = await build_suggestions(kind, data, structure, cfg, org_id, plan_id, gateway)
    except AIBlocked as e:
        return await _finish(org_id, run_id, status="FAILED", code=e.reason, detail=e.message)
    except Exception:  # noqa: BLE001
        log.exception("AI run %s crashed", run_id)
        return await _finish(
            org_id, run_id, status="FAILED", code="system_fault", detail=SYSTEM_FAULT
        )
    return await _finish(org_id, run_id, status="READY", result=found.as_dict())


@celery_app.task(name="docs.suggest_fixes")
def suggest_fixes_task(org_id: str, run_id: str) -> str:
    async def run() -> str:
        try:
            return await run_suggest(uuid.UUID(org_id), uuid.UUID(run_id))
        finally:
            await dispose_engines()

    return asyncio.run(run())
