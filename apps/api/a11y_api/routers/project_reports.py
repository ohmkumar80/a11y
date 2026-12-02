"""The consolidated report for a project and the project VPAT (ADR 0033, PROJECT_PLAN 3.25 slice D).

A person picks a scope (one audit, the latest result for each page, or chosen pages); it is turned into a fixed list of results when the
report is requested, so the report can be explained later. The files are rendered by the docs worker and gated like every other report."""

import uuid
from datetime import UTC, datetime

from a11y_core import billing
from a11y_core.models import AuditLog
from a11y_core.project_reports import ScopeError, create_project_draft, resolve_scope
from a11y_core.rules import get_registry
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import text

from ..deps import current_principal, ensure_flag, require_company_admin
from ..projects import load_project, problem, psession
from ..security import Principal
from .reports import _create_report, _report_json
from .scans import DEFAULT_STANDARD

router = APIRouter(prefix="/projects", tags=["projects"])


class ScopeIn(BaseModel):
    mode: str = Field(pattern="^(audit|latest|pages)$")
    audit_id: uuid.UUID | None = None
    days: int | None = Field(None, ge=1, le=3650)
    page_ids: list[uuid.UUID] | None = Field(None, max_length=1000)


class ProjectReportIn(BaseModel):
    kind: str = Field(pattern="^(project_pdf|project_docx|project_csv)$")
    standard: str | None = Field(None, max_length=40)
    scope: ScopeIn
    regenerate: bool = False


class ProjectVpatIn(BaseModel):
    standard: str = Field(max_length=40)
    edition: str = Field(pattern="^(WCAG|508|EU|INT)$")
    rebuild: bool = False


def _scope_error(e: ScopeError):
    status = 409 if e.code in ("audit_running", "vpat_locked") else 422
    return problem(status, e.message, code=e.code)


def _standard(chosen: str | None, defaults: list[str]) -> str:
    s = chosen or (defaults[0] if defaults else DEFAULT_STANDARD)
    if s not in get_registry().standards:
        raise problem(422, f"Unknown standard {s}.", "standard")
    return s


async def _scope(db, project_id: uuid.UUID, sc: ScopeIn):
    try:
        return await resolve_scope(
            db,
            project_id,
            mode=sc.mode,
            now=datetime.now(UTC),
            audit_id=sc.audit_id,
            days=sc.days,
            page_ids=sc.page_ids,
        )
    except ScopeError as e:
        raise _scope_error(e) from None


@router.post("/{project_id}/reports/preview")
async def preview_report(
    project_id: uuid.UUID, body: ScopeIn, p: Principal = Depends(current_principal)
):
    """What a report with this scope would cover, before it is requested."""
    await ensure_flag("projects", p)
    async with psession(p) as db:
        await load_project(db, p, project_id, allow_archived=True)
        scope = await _scope(db, project_id, body)
    return scope.as_json()


@router.post("/{project_id}/reports", status_code=202)
async def create_project_report(
    project_id: uuid.UUID, body: ProjectReportIn, p: Principal = Depends(current_principal)
):
    await ensure_flag("projects", p)
    async with psession(p) as db:
        project, _ = await load_project(db, p, project_id, "contributor", allow_archived=True)
        await billing.require_writable(db)
        scope = await _scope(db, project_id, body.scope)
    standard = _standard(body.standard, project.standards)
    rid, reused = await _create_report(
        p,
        None,
        body.kind,
        standard,
        None,
        regenerate=body.regenerate,
        project_id=project_id,
        scope=scope.as_json(),
        scan_ids=scope.scan_ids,
        result_ids=scope.result_ids,
    )
    return {"id": str(rid), "status": "QUEUED", "reused": reused, "scope": scope.as_json()}


@router.get("/{project_id}/reports")
async def list_project_reports(
    project_id: uuid.UUID,
    limit: int = Query(50, ge=1, le=100),
    p: Principal = Depends(current_principal),
):
    await ensure_flag("projects", p)
    async with psession(p) as db:
        await load_project(db, p, project_id, allow_archived=True)
        rows = (
            await db.execute(
                text(
                    "SELECT id, scan_id, project_id, scope, vpat_id, kind, standard, status, error_code, error_detail, size_bytes, template_version, "
                    "validation, created_at, finished_at FROM reports WHERE project_id=:p ORDER BY created_at DESC LIMIT :l"
                ),
                {"p": project_id, "l": limit},
            )
        ).all()
    return [_report_json(r) for r in rows]


# --- the project VPAT (same sign-off rule as a scan's VPAT: only organisation administrators, and never exported before sign-off) ---------
@router.post("/{project_id}/vpat", status_code=201)
async def open_project_vpat(
    project_id: uuid.UUID, body: ProjectVpatIn, p: Principal = Depends(require_company_admin)
):
    """The project's VPAT draft, from the latest result of every audited page. Returns the existing draft unless ``rebuild`` is set."""
    await ensure_flag("vpat", p)
    await ensure_flag("projects", p)
    standard = _standard(body.standard, [])
    async with psession(p) as db:
        project, _ = await load_project(db, p, project_id, "manager")
        await billing.require_writable(db)
        info = project.product_info or {}
        try:
            vid, scope = await create_project_draft(
                db,
                p.org_id,
                project_id,
                standard,
                body.edition,
                p.user_id,
                product={
                    "name": info.get("name") or project.name,
                    "version": info.get("version", ""),
                    "contact": info.get("contact", ""),
                },
                now=datetime.now(UTC),
                rebuild=body.rebuild,
            )
        except ScopeError as e:
            raise _scope_error(e) from None
        db.add(
            AuditLog(
                organization_id=p.org_id,
                actor_user_id=p.user_id,
                action="project.vpat_rebuilt" if body.rebuild else "project.vpat_opened",
                detail={
                    "project_id": str(project_id),
                    "vpat_id": str(vid),
                    "pages": len(scope.result_ids),
                },
            )
        )
    return {"id": str(vid), "pages": len(scope.result_ids), "audits": len(scope.scan_ids)}


@router.get("/{project_id}/vpats")
async def list_project_vpats(project_id: uuid.UUID, p: Principal = Depends(require_company_admin)):
    await ensure_flag("projects", p)
    async with psession(p) as db:
        await load_project(db, p, project_id, allow_archived=True)
        rows = (
            await db.execute(
                text(
                    "SELECT id, standard, edition, status, updated_at, cardinality(result_ids) AS pages, cardinality(scan_ids) AS audits "
                    "FROM vpat_reports WHERE project_id=:p ORDER BY updated_at DESC"
                ),
                {"p": project_id},
            )
        ).all()
    return [
        {
            "id": str(r.id),
            "standard": r.standard,
            "edition": r.edition,
            "status": r.status,
            "updated_at": r.updated_at,
            "pages": r.pages,
            "audits": r.audits,
        }
        for r in rows
    ]
