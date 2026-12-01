"""The AI tools hub for signed-in people (plan 3.23, ADR 0028).

Any member of an organisation may use a tool its plan includes. What each plan gets, and the monthly limits, are settings an
administrator edits (`tools.catalog`); this router only applies them. A tool that is not available is still listed, with the
reason in words, so people are never left wondering where it went."""

import uuid

from a11y_core import ai_tools, billing, flags
from a11y_core.config import get_config
from a11y_core.db import tenant_session
from a11y_core.models import ToolRun
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select

from ..deps import current_principal, ensure_flag
from ..security import Principal

router = APIRouter(prefix="/tools", tags=["tools"])


class RunIn(BaseModel):
    inputs: dict


def _problem(e: ai_tools.ToolRefused) -> HTTPException:
    return HTTPException(e.http, detail={"detail": e.message, "code": e.code, **e.extra})


async def _plan(org_id: uuid.UUID) -> str:
    async with tenant_session(org_id) as db:
        return (await billing.load_subscription(db)).plan_id


@router.get("")
async def catalogue(p: Principal = Depends(current_principal)):
    plan = await _plan(p.org_id)
    on = await flags.enabled("ai_tools", org_id=p.org_id, plan_id=plan)
    av = await ai_tools.availability_all(p.org_id, plan)
    entries = ai_tools.resolve_entries(
        (await get_config().effective("tools.catalog", org_id=p.org_id)).value
    )
    std = (await get_config().effective("tools.standards", org_id=p.org_id)).value
    return {
        "enabled": on,
        "upgrade_url": billing.UPGRADE_PATH,
        "tools": [
            {
                "id": tid,
                "label": ai_tools.label_of(tid, entries[tid]),
                "blurb": ai_tools.TOOLS[tid].blurb,
                "group": ai_tools.TOOLS[tid].group,
                "available": av[tid].ok,
                "reason": av[tid].reason,
                "message": av[tid].message,
                "used": av[tid].used,
                "limit": av[tid].limit,
            }
            for tid in ai_tools.HUB_ORDER
        ],
        "frameworks": [
            {"id": f.id, "label": f.label, "verified": bool(f.items)} for f in std.frameworks
        ],
    }


@router.post("/{tool_id}/run")
async def run(tool_id: str, body: RunIn, p: Principal = Depends(current_principal)):
    await ensure_flag("ai_tools", p)
    plan = await _plan(p.org_id)
    try:
        return await ai_tools.run_tool(p.org_id, p.user_id, plan, tool_id, body.inputs)
    except ai_tools.ToolRefused as e:
        raise _problem(e) from None


@router.get("/runs")
async def runs(tool: str | None = None, p: Principal = Depends(current_principal)):
    """The caller's own recent results (administrators see everyone's in the organisation)."""
    await ensure_flag("ai_tools", p)
    who = None if p.role == "COMPANY_ADMIN" else p.user_id
    rows = await ai_tools.list_runs(p.org_id, who, tool)
    return {"items": [ai_tools.run_json(r, full=True) for r in rows]}


@router.delete("/runs/{run_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_run(run_id: uuid.UUID, p: Principal = Depends(current_principal)):
    await ensure_flag("ai_tools", p)
    async with tenant_session(p.org_id) as db:
        r = (await db.execute(select(ToolRun).where(ToolRun.id == run_id))).scalar_one_or_none()
        if r is None or (p.role != "COMPANY_ADMIN" and r.user_id != p.user_id):
            raise HTTPException(404, detail={"detail": "That result was not found."})
        await db.delete(r)
