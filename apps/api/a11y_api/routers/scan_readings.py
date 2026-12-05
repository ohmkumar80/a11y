"""Screen reader readings of audited pages (ADR 0037): what a virtual screen reader said, the browser's accessibility tree, and the
anomalies the checks found, with the AI verdict and a person's review when there is one.

Tier 1 evidence: every response says so (``label``), because a reading is a simulation and must never be shown as a real screen reader."""

import json
import uuid
from typing import Literal

from a11y_core import sr_diff, sr_export
from a11y_core.db import tenant_session
from a11y_core.models import AuditLog
from a11y_core.sr_verify import CONFIDENCE_MIN, TITLES, outcome
from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import text

from ..deps import current_principal, ensure_flag
from ..projects import ensure_scan_visible, load_project, problem, psession
from ..security import Principal

router = APIRouter(prefix="/scans", tags=["screen reader"])


def anomaly_json(r) -> dict:
    return {
        "outcome": outcome(r.ai_status, r.ai_verdict, r.ai_confidence, r.review_status),
        "has_picture": bool(getattr(r, "has_crop", False)),
        "id": str(r.id),
        "key": r.key,
        "type": r.type,
        "title": TITLES.get(r.type, r.type),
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


@router.get("/{scan_id}/readings/export")
async def readings_export(
    scan_id: uuid.UUID,
    file_format: Literal["txt", "json"] = Query("txt", alias="format"),
    page_id: uuid.UUID | None = Query(
        None, description="Only this page. Default: every page that has a reading"
    ),
    tree: bool = Query(
        False,
        description="JSON only: include the browser's accessibility tree of each page (large)",
    ),
    p: Principal = Depends(current_principal),
):
    """The screen reader log for testers: what was spoken on each page, step by step, with the problems found and how each was settled.
    A text file to read or a JSON file for tools. Labelled as an automated simulation inside the file."""
    await ensure_flag("screen_reader_audit", p)
    await ensure_scan_visible(p, scan_id)
    async with tenant_session(p.org_id) as db:
        scan = (
            await db.execute(
                text("SELECT id, start_url, created_at FROM scan_jobs WHERE id=:i"), {"i": scan_id}
            )
        ).first()
        params = {"s": scan_id, "pg": page_id}
        total = (
            await db.execute(
                text(
                    "SELECT count(*) FROM page_readings r "
                    "WHERE r.scan_id=:s AND (CAST(:pg AS uuid) IS NULL OR r.page_id = CAST(:pg AS uuid))"
                ),
                params,
            )
        ).scalar_one()
        if total == 0:
            raise problem(404, "No screen reader reading was taken for this audit.")
        readings = (
            await db.execute(
                text(
                    "SELECT r.id, r.status, r.error_code, r.steps, r.step_count, r.truncated, r.reason, r.reader_name, r.reader_version, "
                    "r.tree, pg.url FROM page_readings r JOIN scan_pages pg ON pg.id = r.page_id "
                    "WHERE r.scan_id=:s AND (CAST(:pg AS uuid) IS NULL OR r.page_id = CAST(:pg AS uuid)) "
                    "ORDER BY pg.url LIMIT :n"
                ),
                {**params, "n": sr_export.MAX_PAGES},
            )
        ).all()
        rows = (
            await db.execute(
                text(
                    "SELECT reading_id, type, severity, sc, xpath, message, spoken, shown, step_index, ai_status, ai_verdict, ai_confidence, "
                    "ai_reason, ai_suggestion, ai_unavailable_reason, review_status, review_note FROM reading_anomalies "
                    "WHERE reading_id = ANY(CAST(:ids AS uuid[])) ORDER BY step_index NULLS LAST"
                ),
                {"ids": [r.id for r in readings]},
            )
        ).all()
        db.add(
            AuditLog(
                organization_id=p.org_id,
                actor_user_id=p.user_id,
                action="screen_reader.log_downloaded",
                detail={"scan_id": str(scan_id), "format": file_format, "pages": len(readings)},
            )
        )
    by_reading: dict = {}
    for a in rows:
        by_reading.setdefault(a.reading_id, []).append(a)
    pages = [
        {
            "url": r.url,
            "status": r.status,
            "error_code": r.error_code,
            "steps": r.steps or [],
            "step_count": r.step_count,
            "truncated": r.truncated,
            "reason": r.reason,
            "reader": f"{r.reader_name} {r.reader_version}" if r.reader_name else None,
            "tree": r.tree if tree else None,
            "anomalies": by_reading.get(r.id, []),
        }
        for r in readings
    ]
    head = {"id": str(scan.id), "url": scan.start_url, "created_at": scan.created_at.isoformat()}
    more = max(0, total - len(pages))
    if file_format == "json":
        body, media = sr_export.to_json(head, pages, more_pages=more, tree=tree), "application/json"
    else:
        body, media = sr_export.to_text(head, pages, more_pages=more), "text/plain; charset=utf-8"
    name = f"screen-reader-log-{str(scan_id)[:8]}.{file_format}"
    return Response(
        body.encode("utf-8"),
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/{scan_id}/readings/diff")
async def readings_diff(
    scan_id: uuid.UUID,
    against: uuid.UUID | None = Query(
        None,
        description="The earlier audit to compare with. Default: the previous audit of the same site in the project.",
    ),
    summary: bool = Query(
        False,
        description="Also write a short summary with an AI model, if the organisation's policy allows",
    ),
    p: Principal = Depends(current_principal),
):
    """What changed for screen reader users since an earlier audit: phrases newly spoken or no longer spoken, and problems that are new or
    fixed, page by page (pages match by address). The comparison is made by code; the summary is optional and never changes the numbers."""
    await ensure_flag("screen_reader_audit", p)
    await ensure_scan_visible(p, scan_id)
    if against is not None:
        await ensure_scan_visible(p, against)
    async with tenant_session(p.org_id) as db:
        cur = (
            await db.execute(
                text("SELECT project_id, start_url, created_at FROM scan_jobs WHERE id=:i"),
                {"i": scan_id},
            )
        ).first()
        if against is None:
            against = (
                await db.execute(
                    text(
                        "SELECT j.id FROM scan_jobs j WHERE j.project_id IS NOT DISTINCT FROM :p AND j.start_url=:u AND j.id <> :i "
                        "AND j.created_at < :c AND j.status='SUCCEEDED' AND EXISTS (SELECT 1 FROM page_readings r WHERE r.scan_id = j.id) "
                        "ORDER BY j.created_at DESC LIMIT 1"
                    ),
                    {"p": cur.project_id, "u": cur.start_url, "i": scan_id, "c": cur.created_at},
                )
            ).scalar()
            if against is None:
                raise problem(
                    404,
                    "There is no earlier audit of this site with a screen reader reading to compare with.",
                )
        new_pages = await sr_diff.load_pages(db, scan_id)
        old_pages = await sr_diff.load_pages(db, against)
    out = {
        "against": str(against),
        "label": "automated screen reader simulation",
        **sr_diff.diff_readings(old_pages, new_pages),
    }
    if summary:
        out["summary"] = await sr_diff.summarize(p.org_id, scan_id, out)
    return out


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
                    "SELECT id, key, type, severity, sc, xpath, tag, rect, step_index, message, spoken, shown, ai_status, ai_verdict, ai_confidence, ai_reason, "
                    "ai_suggestion, ai_model, ai_unavailable_reason, review_status, review_note, reviewed_at, (crop IS NOT NULL) AS has_crop "
                    "FROM reading_anomalies WHERE reading_id=:r ORDER BY "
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


@router.get("/{scan_id}/anomalies")
async def anomalies(
    scan_id: uuid.UUID,
    outcome_filter: Literal["finding", "dismissed", "needs_review"] | None = Query(
        None, alias="outcome"
    ),
    p: Principal = Depends(current_principal),
):
    """Every anomaly of the audit with what it counts as: a ``finding`` (the AI was confident it is a problem, or a person confirmed
    it), ``dismissed``, or ``needs_review`` (the AI was unsure or not used): the list a person works through."""
    await ensure_flag("screen_reader_audit", p)
    await ensure_scan_visible(p, scan_id)
    async with tenant_session(p.org_id) as db:
        rows = (
            await db.execute(
                text(
                    "SELECT a.id, a.key, a.type, a.severity, a.sc, a.xpath, a.tag, a.rect, a.step_index, a.message, a.spoken, a.shown, "
                    "a.ai_status, a.ai_verdict, a.ai_confidence, a.ai_reason, a.ai_suggestion, a.ai_model, a.ai_unavailable_reason, "
                    "a.review_status, a.review_note, a.reviewed_at, (a.crop IS NOT NULL) AS has_crop, a.page_id, pg.url "
                    "FROM reading_anomalies a JOIN scan_pages pg ON pg.id = a.page_id WHERE a.scan_id=:s "
                    "ORDER BY CASE a.severity WHEN 'critical' THEN 0 WHEN 'serious' THEN 1 WHEN 'moderate' THEN 2 ELSE 3 END, pg.scanned_at, a.step_index NULLS LAST"
                ),
                {"s": scan_id},
            )
        ).all()
    items = [{**anomaly_json(r), "page_id": str(r.page_id), "url": r.url} for r in rows]
    counts = {"finding": 0, "dismissed": 0, "needs_review": 0}
    for i in items:
        counts[i["outcome"]] += 1
    if outcome_filter:
        items = [i for i in items if i["outcome"] == outcome_filter]
    return {"counts": counts, "anomalies": items}


class ReviewIn(BaseModel):
    decision: Literal["confirmed", "dismissed", "reset"]
    note: str | None = Field(None, max_length=1000)


@router.patch("/{scan_id}/anomalies/{anomaly_id}/review")
async def review_anomaly(
    scan_id: uuid.UUID,
    anomaly_id: uuid.UUID,
    body: ReviewIn,
    p: Principal = Depends(current_principal),
):
    """A person settles an anomaly: ``confirmed`` (it is a finding), ``dismissed`` (it is not), or ``reset`` (back to the AI's answer).
    The same decision applies to the same suspect on the other pages of this audit, so a header is judged once."""
    await ensure_flag("screen_reader_audit", p)
    await ensure_scan_visible(p, scan_id)
    async with psession(p) as db:  # knows who is acting, which a project's visibility depends on
        project_id = (
            await db.execute(text("SELECT project_id FROM scan_jobs WHERE id=:i"), {"i": scan_id})
        ).scalar()
        if project_id is not None:
            # A decision here changes what the reports count as a problem, so it needs the role that changes an audit's results,
            # and an archived project is read-only. A viewer can read the readings but not settle them.
            await load_project(db, p, project_id, "contributor")
        a = (
            await db.execute(
                text(
                    "SELECT type, xpath, message, spoken, shown FROM reading_anomalies WHERE id=:a AND scan_id=:s"
                ),
                {"a": anomaly_id, "s": scan_id},
            )
        ).first()
        if a is None:
            raise problem(404, "We could not find that anomaly.")
        # The same suspect on another page: the same kind, place, words, spoken context and shown text (see sr_verify.group_key).
        same = {
            "s": scan_id,
            "t": a.type,
            "x": a.xpath,
            "m": a.message,
            "sp": json.dumps(a.spoken or []),
            "sh": a.shown,
        }
        if body.decision == "reset":
            res = await db.execute(
                text(
                    # Back to what the AI left: 'needed' when it looked and could not settle it (see sr_verify._save), else 'none'.
                    "UPDATE reading_anomalies SET review_note=NULL, reviewed_by=NULL, reviewed_at=NULL, review_status = "
                    "CASE WHEN ai_status = 'checked' AND NOT (ai_verdict IN ('confirmed', 'not_a_problem') "
                    "AND ai_confidence >= CAST(:cmin AS float8)) THEN 'needed' ELSE 'none' END "
                    "WHERE scan_id=:s AND type=:t AND xpath=:x AND message=:m "
                    "AND spoken = CAST(:sp AS jsonb) AND shown IS NOT DISTINCT FROM :sh"
                ),
                {**same, "cmin": CONFIDENCE_MIN},
            )
        else:
            res = await db.execute(
                text(
                    "UPDATE reading_anomalies SET review_status=:st, review_note=:n, reviewed_by=:u, reviewed_at=now() "
                    "WHERE scan_id=:s AND type=:t AND xpath=:x AND message=:m "
                    "AND spoken = CAST(:sp AS jsonb) AND shown IS NOT DISTINCT FROM :sh"
                ),
                {"st": body.decision, "n": body.note, "u": p.user_id, **same},
            )
        db.add(
            AuditLog(
                organization_id=p.org_id,
                actor_user_id=p.user_id,
                action="screen_reader.anomaly_reviewed",
                detail={
                    "scan_id": str(scan_id),
                    "anomaly_id": str(anomaly_id),
                    "decision": body.decision,
                },
            )
        )
    return {"decision": body.decision, "updated": res.rowcount}


@router.get("/{scan_id}/anomalies/{anomaly_id}/picture")
async def anomaly_picture(
    scan_id: uuid.UUID, anomaly_id: uuid.UUID, p: Principal = Depends(current_principal)
):
    """The small picture of the element taken during the audit. Private to the organisation."""
    await ensure_flag("screen_reader_audit", p)
    await ensure_scan_visible(p, scan_id)
    async with tenant_session(p.org_id) as db:
        row = (
            await db.execute(
                text("SELECT crop FROM reading_anomalies WHERE id=:a AND scan_id=:s"),
                {"a": anomaly_id, "s": scan_id},
            )
        ).first()
    if row is None or row.crop is None:
        raise problem(404, "No picture was saved for this anomaly.")
    return Response(
        bytes(row.crop),
        media_type="image/jpeg",
        headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"},
    )
