"""Super Admin: which plans get which AI tool, monthly limits, and whether each tool has a model (plan 3.23, ADR 0028).

The matrix is one setting, `tools.catalog`, so it is versioned, audited and can be rolled back like every setting. A single
organisation can be given a different set in Settings (organisation scope). Models for each tool are chosen in the AI tab
(`ai.route.tool_*`)."""

from a11y_core import ai_tools
from a11y_core.ai.gateway import effective_primary
from a11y_core.config import GuardrailError, Scope, get_config
from a11y_core.db import admin_session
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import text

from ..deps import require_super_admin
from ..security import Principal

router = APIRouter(prefix="/admin/ai-tools", tags=["admin"])


class CatalogIn(BaseModel):
    items: list[dict]


@router.get("")
async def read(p: Principal = Depends(require_super_admin)):
    cfg = get_config()
    entries = ai_tools.resolve_entries((await cfg.effective("tools.catalog")).value)
    async with admin_session(
        actor_user_id=p.user_id, reason="AI tools overview", action="admin.read"
    ) as db:
        plans = [r.id for r in (await db.execute(text("SELECT id FROM plans ORDER BY id"))).all()]
        usage = {
            r.tool: int(r.n)
            for r in (
                await db.execute(
                    text(
                        "SELECT tool, count(*) AS n FROM tool_runs WHERE status = 'READY' "
                        "AND created_at >= date_trunc('month', now()) GROUP BY tool"
                    )
                )
            ).all()
        }
    order = [x for x in ("TRIAL", "STARTER", "GROWTH", "ENTERPRISE") if x in plans] + [
        x for x in plans if x not in ("TRIAL", "STARTER", "GROWTH", "ENTERPRISE")
    ]
    tools = []
    for tid in ai_tools.HUB_ORDER:
        t = ai_tools.TOOLS[tid]
        primary = await effective_primary(cfg, t.task) if t.task else None
        tools.append(
            {
                "id": tid,
                "label": ai_tools.label_of(tid, entries[tid]),
                "default_label": t.label,
                "built": t.built,
                "task": t.task,
                "model_set": bool(primary),
                "runs_this_month": usage.get(tid, 0),
                "entry": entries[tid].model_dump(mode="json"),
            }
        )
    return {"plans": order, "tools": tools}


@router.put("")
async def write(body: CatalogIn, p: Principal = Depends(require_super_admin)):
    try:
        row = await get_config().save(
            "tools.catalog",
            Scope.GLOBAL,
            "",
            {"items": body.items},
            comment="Changed in the AI tools tab",
            actor=p.user_id,
        )
    except GuardrailError as e:
        raise HTTPException(422, detail={"detail": str(e), "field": "items"}) from None
    return {"version": row.version}
