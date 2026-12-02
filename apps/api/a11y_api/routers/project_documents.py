"""Documents kept in a project (ADR 0034, US-382): upload straight into a documents project and list what it holds.

A document in a project is visible to the people who can see the project, on every route that names it (see ``ensure_document_visible``). Checking
a document, fixing it and asking for a review work exactly as they do for any document."""

import uuid

from a11y_core.models import Document, DocumentStatus
from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import select

from ..deps import current_principal, ensure_flag
from ..projects import load_project, problem, psession
from ..security import Principal
from .documents import _json, _latest_audits, _latest_reviews, receive_upload

router = APIRouter(prefix="/projects", tags=["projects"])


@router.get("/{project_id}/documents")
async def list_project_documents(
    project_id: uuid.UUID,
    limit: int = Query(100, ge=1, le=200),
    p: Principal = Depends(current_principal),
):
    await ensure_flag("projects", p)
    await ensure_flag("documents", p)
    async with psession(p) as db:
        project, _ = await load_project(db, p, project_id, allow_archived=True)
        docs = list(
            (
                await db.execute(
                    select(Document)
                    .where(
                        Document.project_id == project_id, Document.status != DocumentStatus.DELETED
                    )
                    .order_by(Document.created_at.desc())
                    .limit(limit)
                )
            ).scalars()
        )
        ids = [d.id for d in docs]
        latest = await _latest_audits(db, ids)
        reviews = await _latest_reviews(db, ids)
    rows = [_json(d, latest.get(d.id), reviews.get(d.id)) for d in docs]
    audited = [
        r for r in rows if r["latest_audit"] and r["latest_audit"].get("status") == "SUCCEEDED"
    ]
    return {
        "type": project.type,
        "documents": rows,
        "counts": {
            "total": len(rows),
            "ready": sum(1 for r in rows if r["ready"]),
            "audited": len(audited),
            "rejected": sum(1 for r in rows if r["status"] == "REJECTED"),
        },
    }


@router.post("/{project_id}/documents", status_code=status.HTTP_202_ACCEPTED)
async def upload_project_document(
    project_id: uuid.UUID,
    request: Request,
    filename: str = Query(..., min_length=1, max_length=255),
    p: Principal = Depends(current_principal),
):
    """Send the file itself as the request body, as for ``POST /documents``. It is kept in this project."""
    await ensure_flag("projects", p)
    async with psession(p) as db:
        project, _ = await load_project(db, p, project_id, "contributor")
    if project.type != "documents":
        raise problem(
            422,
            "This project is for a website. Documents are kept in a project made for documents.",
            code="not_a_documents_project",
        )
    return await receive_upload(request, filename, p, project_id)
