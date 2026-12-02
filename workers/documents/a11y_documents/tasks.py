"""The ``docs.render_report`` Celery task: renders ONE report and stores it only if it passes its gate.

Gates (PROJECT_PLAN 2.5): PDF -> veraPDF PDF/UA-1; DOCX -> structural accessibility check; CSV -> schema check.
A file that fails its gate is never stored or offered: the report becomes FAILED with a plain explanation.
Idempotent: a finished report is never re-rendered, so a redelivered task cannot change a file that was already
delivered (a template change affects NEW reports only)."""

from __future__ import annotations

import asyncio
import hashlib
import io
import logging
import uuid
from types import SimpleNamespace

from a11y_core.celery_app import celery_app
from a11y_core.db import dispose_engines, tenant_session
from a11y_core.models import Report
from a11y_core.vpat import VpatCriterion
from sqlalchemy import text, update

from .csv_export import PROJECT_COLUMNS, build_csv, build_project_csv, check_csv
from .data import load_audit_data
from .docx_check import check_docx
from .docx_export import audit_docx, project_docx, vpat_docx
from .pdf import ReportTemplateError, render_pdf_ua
from .project_data import _merge, load_project_report
from .registry import TEMPLATES, render_html
from .verapdf import VeraPdfUnavailable, validate_pdf_ua
from .vpat import build_doc

log = logging.getLogger(__name__)
MAX_BYTES = 25 * 1024 * 1024
GATE_FAILED = "We could not produce a file that passes our accessibility checks, so we did not deliver it. Our team has been notified."


class GateFailed(Exception):
    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


def _docx_bytes(doc) -> bytes:
    b = io.BytesIO()
    doc.save(b)
    return b.getvalue()


async def _produce(db, org_id: uuid.UUID, rep) -> tuple[bytes, str, dict]:
    """(content, template version, validation summary) for a report row; raises GateFailed."""
    org_name = (await db.execute(text("SELECT name FROM organizations"))).scalar_one()
    kind = rep.kind
    if kind.startswith("project"):  # the consolidated report for a project (ADR 0033)
        if kind == "project_csv":
            data = await build_project_csv(db, rep)
            if problems := check_csv(data, PROJECT_COLUMNS):
                raise GateFailed(problems)
            return data, "csv@v2", {"gate": "csv-schema", "passed": True}
        d = await load_project_report(db, rep, organization=org_name)
        tv = TEMPLATES["project_report"].version_id
        d.template_version = tv
        if kind == "project_docx":
            data = _docx_bytes(project_docx(d))
            if problems := check_docx(data):
                raise GateFailed(problems)
            return data, tv, {"gate": "docx-structure", "passed": True}
        pdf, validation = _pdf(render_html("project_report", d))
        return pdf, tv, validation
    if kind.startswith("audit"):
        if kind == "audit_csv":
            data = await build_csv(db, rep.scan_id, rep.standard)
            if problems := check_csv(data):
                raise GateFailed(problems)
            return data, "csv@v1", {"gate": "csv-schema", "passed": True}
        d = await load_audit_data(db, rep.scan_id, rep.standard, organization=org_name)
        tv = TEMPLATES["audit_report"].version_id
        d.template_version = tv
        if kind == "audit_docx":
            data = _docx_bytes(audit_docx(d))
            if problems := check_docx(data):
                raise GateFailed(problems)
            return data, tv, {"gate": "docx-structure", "passed": True}
        pdf, validation = _pdf(render_html("audit_report", d))
        return pdf, tv, validation
    # VPAT: needs a signed-off draft
    v = (
        await db.execute(text("SELECT * FROM vpat_reports WHERE id=:i"), {"i": rep.vpat_id})
    ).first()
    if v is not None and v.project_id is not None:
        # A project VPAT is drafted from the latest result of every audited page, which can come from several audits.
        proj = (
            await db.execute(text("SELECT base_url FROM projects WHERE id=:p"), {"p": v.project_id})
        ).first()
        used = (
            await db.execute(
                text(
                    "SELECT engine_versions, rules_version FROM scan_jobs WHERE id = ANY(CAST(:s AS uuid[]))"
                ),
                {"s": list(v.scan_ids)},
            )
        ).all()
        scan = (
            SimpleNamespace(
                start_url=(proj.base_url if proj else "") or "",
                engine_versions=_merge([u.engine_versions for u in used]),
                rules_version=" and ".join(
                    sorted({u.rules_version for u in used if u.rules_version})
                ),
            )
            if proj
            else None
        )
    else:
        scan = (
            await db.execute(text("SELECT * FROM scan_jobs WHERE id=:i"), {"i": rep.scan_id})
        ).first()
    if v is None or scan is None or v.status != "SIGNED_OFF":
        raise GateFailed(["the VPAT has not been signed off"])
    doc = build_doc(v, scan, org_name, [VpatCriterion(**c) for c in v.criteria])
    tv = TEMPLATES["vpat"].version_id
    doc.template_version = tv
    if kind == "vpat_docx":
        data = _docx_bytes(vpat_docx(doc))
        if problems := check_docx(data):
            raise GateFailed(problems)
        return data, tv, {"gate": "docx-structure", "passed": True}
    pdf, validation = _pdf(render_html("vpat", doc))
    return pdf, tv, validation


def _pdf(html: str) -> tuple[bytes, dict]:
    pdf = render_pdf_ua(html)
    res = validate_pdf_ua(pdf)
    if not res.compliant:
        raise GateFailed([res.summary()])
    return pdf, {
        "gate": "veraPDF PDF/UA-1",
        "passed": True,
        "rules_passed": res.passed_rules,
        "version": res.tool_version,
    }


async def render_report(org_id: uuid.UUID, report_id: uuid.UUID) -> str:
    async with tenant_session(org_id) as db:
        rep = (
            await db.execute(text("SELECT * FROM reports WHERE id=:i FOR UPDATE"), {"i": report_id})
        ).first()
        if rep is None:
            return "MISSING"
        if rep.status in ("READY", "FAILED"):
            return rep.status
        await db.execute(text("UPDATE reports SET status='RUNNING' WHERE id=:i"), {"i": report_id})
    try:
        async with tenant_session(org_id) as db:
            rep = (
                await db.execute(text("SELECT * FROM reports WHERE id=:i"), {"i": report_id})
            ).first()
            content, tv, validation = await _produce(db, org_id, rep)
            if len(content) > MAX_BYTES:
                raise GateFailed([f"the file is larger than {MAX_BYTES // 1024 // 1024} MB"])
            await db.execute(
                update(Report)
                .where(Report.id == report_id)
                .values(
                    status="READY",
                    content=content,
                    size_bytes=len(content),
                    sha256=hashlib.sha256(content).hexdigest(),
                    template_version=tv,
                    validation=validation,
                    finished_at=text("now()"),
                    error_code=None,
                    error_detail=None,
                )
            )
        await _announce(org_id, report_id)
        return "READY"
    except (GateFailed, ReportTemplateError, VeraPdfUnavailable) as e:
        log.error("report %s failed its gate: %s", report_id, e)
        code, detail = (
            ("validation_failed", GATE_FAILED)
            if not isinstance(e, VeraPdfUnavailable)
            else (
                "validator_unavailable",
                "We could not check the file, so we did not deliver it. Please try again later.",
            )
        )
        return await _fail(org_id, report_id, code, detail)
    except Exception:  # noqa: BLE001 - anything else is OUR fault
        log.exception("report %s crashed", report_id)
        return await _fail(
            org_id, report_id, "system_error", "Something went wrong on our side. Please try again."
        )


async def _fail(org_id: uuid.UUID, report_id: uuid.UUID, code: str, detail: str) -> str:
    async with tenant_session(org_id) as db:
        await db.execute(
            text(
                "UPDATE reports SET status='FAILED', error_code=:c, error_detail=:d, finished_at=now() WHERE id=:i AND status IN ('QUEUED','RUNNING')"
            ),
            {"c": code, "d": detail, "i": report_id},
        )
    await _announce(org_id, report_id)
    return "FAILED"


async def _announce(org_id: uuid.UUID, report_id: uuid.UUID) -> None:
    """Tell the organisation's webhooks that a report is ready or could not be made (never raises)."""
    from a11y_core import webhooks  # noqa: PLC0415

    try:
        async with tenant_session(org_id) as db:
            r = (
                await db.execute(
                    text(
                        "SELECT id, scan_id, project_id, kind, standard, status, error_detail FROM reports WHERE id=:i"
                    ),
                    {"i": report_id},
                )
            ).first()
        if r is None or r.status not in ("READY", "FAILED"):
            return
        data = {
            "report_id": str(r.id),
            "scan_id": str(r.scan_id) if r.scan_id else None,
            "kind": r.kind,
            "standard": r.standard,
            "status": r.status,
        }
        if r.project_id:  # only for a project's report: the payload of a scan's report is unchanged
            data["project_id"] = str(r.project_id)
        if r.status == "READY":
            data["download_path"] = f"/v1/reports/{r.id}/download"
        else:
            data["reason"] = r.error_detail
        await webhooks.emit_event(
            org_id, "report.ready" if r.status == "READY" else "report.failed", data
        )
    except Exception:  # noqa: BLE001
        log.exception("could not announce report %s", report_id)


@celery_app.task(name="docs.render_report", acks_late=True, max_retries=0)
def render_report_task(org_id: str, report_id: str) -> str:
    async def run() -> str:
        try:
            return await render_report(uuid.UUID(org_id), uuid.UUID(report_id))
        finally:
            await dispose_engines()

    return asyncio.run(run())


# -- canary (PROJECT_PLAN 3.15): a sample report must still become an accessible PDF that passes PDF/UA ----------------------
async def run_canary() -> bool:
    from a11y_core import canaries

    from .pdf import render_pdf_ua
    from .registry import render_html
    from .samples import sample_audit_data, sample_project_report_data
    from .verapdf import validate_pdf_ua

    async def check() -> str:
        notes = []
        for name, sample in (
            ("audit_report", sample_audit_data),
            ("project_report", sample_project_report_data),
        ):
            pdf = await asyncio.to_thread(
                lambda n=name, f=sample: render_pdf_ua(render_html(n, f()))
            )
            result = await asyncio.to_thread(validate_pdf_ua, pdf)
            if not result.compliant:
                raise RuntimeError(f"{name}: {result.summary()}")
            notes.append(f"{name}: {result.summary()} ({len(pdf) // 1024} KB)")
        return "; ".join(notes)

    return await canaries.run_timed("docs_pdf", check)


@celery_app.task(name="docs.canary", max_retries=0)
def canary_task() -> bool:
    async def run() -> bool:
        try:
            return await run_canary()
        finally:
            await dispose_engines()

    return asyncio.run(run())
