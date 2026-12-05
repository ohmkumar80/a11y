"""Screen reader readings of audited pages (ADR 0037): what a virtual screen reader said, the browser's accessibility tree, and the
anomalies the checks found, with the AI verdict and a person's review when there is one.

Tier 1 evidence: every response says so (``label``), because a reading is a simulation and must never be shown as a real screen reader."""

import uuid

from a11y_core.db import tenant_session
from fastapi import APIRouter, Depends, Query
from sqlalchemy import text

from ..deps import current_principal, ensure_flag
from ..projects import ensure_scan_visible, problem
from ..security import Principal

router = APIRouter(prefix="/scans", tags=["screen reader"])


def anomaly_json(r) -> dict:
    return {
        "id": str(r.id),
        "key": r.key,
        "type": r.type,
        "severity": r.severity,
        "sc": list(r.sc or []),
        "xpath": r.xpath,
        "tag": r.tag,
        "rect": r.rect,
        "step_index": r.step_index,
        "message": r.message,
        "spoken": r.spoken,
        "shown": r.shown,
        "ai": {
            "status": r.ai_status,
            "verdict": r.ai_verdict,
            "confidence": float(r.ai_confidence) if r.ai_confidence is not None else None,
            "reason": r.ai_reason,
            "suggestion": r.ai_suggestion,
            "model": r.ai_model,
            "unavailable_reason": r.ai_unavailable_reason,
        },
        "review": {
            "status": r.review_status,
            "note": r.review_note,
            "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else None,
        },
    }


@router.get("/{scan_id}/readings")
async def readings(scan_id: uuid.UUID, p: Principal = Depends(current_principal)):
    """One line per page that has a reading: how it went and how many anomalies it holds, by type."""
    await ensure_flag("screen_reader_audit", p)
    await ensure_scan_visible(p, scan_id)
    async with tenant_session(p.org_id) as db:
        rows = (
            await db.execute(
                text(
                    "SELECT r.page_id, pg.url, r.status, r.error_code, r.step_count, r.truncated, r.reason, r.counts, r.tier, r.label, "
                    "(SELECT count(*) FROM reading_anomalies a WHERE a.reading_id = r.id) AS anomalies "
                    "FROM page_readings r JOIN scan_pages pg ON pg.id = r.page_id WHERE r.scan_id=:s ORDER BY pg.scanned_at"
                ),
                {"s": scan_id},
            )
        ).all()
    return {
        "pages": [
            {
                "page_id": str(r.page_id),
                "url": r.url,
                "status": r.status,
                "error_code": r.error_code,
                "steps": r.step_count,
                "truncated": r.truncated,
                "reason": r.reason,
                "counts": r.counts,
                "anomalies": r.anomalies,
                "tier": r.tier,
                "label": r.label,
            }
            for r in rows
        ]
    }


@router.get("/{scan_id}/pages/{page_id}/reading")
async def reading(
    scan_id: uuid.UUID,
    page_id: uuid.UUID,
    tree: bool = Query(False, description="Include the browser's accessibility tree (large)"),
    p: Principal = Depends(current_principal),
):
    await ensure_flag("screen_reader_audit", p)
    await ensure_scan_visible(p, scan_id)
    async with tenant_session(p.org_id) as db:
        r = (
            await db.execute(
                text(
                    "SELECT id, status, error_code, tier, label, reader_name, reader_version, steps, step_count, truncated, reason, "
                    "duration_ms, counts, capped, created_at" + (", tree" if tree else "") + " "
                    "FROM page_readings WHERE scan_id=:s AND page_id=:p"
                ),
                {"s": scan_id, "p": page_id},
            )
        ).first()
        if r is None:
            raise problem(404, "No screen reader reading was taken for this page.")
        anomalies = (
            await db.execute(
                text(
                    "SELECT * FROM reading_anomalies WHERE reading_id=:r ORDER BY "
                    "CASE severity WHEN 'critical' THEN 0 WHEN 'serious' THEN 1 WHEN 'moderate' THEN 2 ELSE 3 END, step_index NULLS LAST"
                ),
                {"r": r.id},
            )
        ).all()
    out = {
        "status": r.status,
        "error_code": r.error_code,
        "tier": r.tier,
        "label": r.label,
        "reader": {"name": r.reader_name, "version": r.reader_version},
        "steps": r.steps,
        "step_count": r.step_count,
        "truncated": r.truncated,
        "reason": r.reason,
        "duration_ms": r.duration_ms,
        "counts": r.counts,
        "capped": r.capped,
        "anomalies": [anomaly_json(a) for a in anomalies],
    }
    if tree:
        out["tree"] = r.tree
    return out
