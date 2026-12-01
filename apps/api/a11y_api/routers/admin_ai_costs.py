# ruff: noqa: S608  (the only text put into the SQL is this module's own constant column lists; every value is a bound parameter)
"""Super Admin: what AI costs, and where (plan 3.11.2 FinOps, story US-235).

Cost, tokens, calls, errors, fallbacks and latency by task, model and organisation, with a daily series, for a period of 1 to 365
days. Every provider attempt is a row (failures included), so error and fallback rates are real.

* **Cost is what the platform paid.** Calls made on an organisation's own account (BYOK) are counted as calls and tokens but cost us
  nothing, so they are shown separately and never added to our spend.
* **A cost is only as good as the price.** Model prices start at 0, so a model that was used but has no price is listed under
  "prices missing" and its cost shows as 0. Prices can be set here.
* Every cross-tenant read is audit-logged. Only totals are shown: no prompts, no answers, no file names."""

import csv
import io

from a11y_core.config import GuardrailError, Scope, get_config
from a11y_core.db import admin_session
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import text

from ..deps import require_super_admin
from ..security import Principal

router = APIRouter(prefix="/admin/ai-costs", tags=["admin"])

WINDOW = "created_at >= now() - make_interval(days => :d)"
MEASURES = (
    "count(*) AS calls, count(*) FILTER (WHERE status = 'ok') AS ok, "
    "count(*) FILTER (WHERE status <> 'ok') AS errors, "
    "count(*) FILTER (WHERE fell_back AND status = 'ok') AS fallbacks, "
    "count(*) FILTER (WHERE byok) AS own_calls, "
    "coalesce(sum(tokens_in), 0) AS tokens_in, coalesce(sum(tokens_out), 0) AS tokens_out, "
    "coalesce(sum(tokens_in + tokens_out) FILTER (WHERE byok), 0) AS own_tokens, "
    "coalesce(sum(cost_usd) FILTER (WHERE NOT byok), 0) AS cost, "
    "coalesce(avg(latency_ms) FILTER (WHERE status = 'ok'), 0) AS avg_ms"
)


def _row(r) -> dict:
    calls, ok = int(r.calls), int(r.ok)
    cost = float(r.cost)
    return {
        "calls": calls,
        "ok": ok,
        "errors": int(r.errors),
        "error_rate": round(int(r.errors) / calls, 4) if calls else 0,
        "fallbacks": int(r.fallbacks),
        "fallback_rate": round(int(r.fallbacks) / ok, 4) if ok else 0,
        "own_calls": int(r.own_calls),
        "tokens_in": int(r.tokens_in),
        "tokens_out": int(r.tokens_out),
        "own_tokens": int(r.own_tokens),
        "cost_usd": round(cost, 4),
        "cost_per_call_usd": round(cost / max(ok - int(r.own_calls), 1), 6) if cost else 0,
        "avg_latency_ms": int(r.avg_ms),
    }


async def _report(db, days: int) -> dict:
    p = {"d": days}
    q = lambda sql: db.execute(text(sql), p)  # noqa: E731
    total = (await q(f"SELECT {MEASURES} FROM ai_usage WHERE {WINDOW}")).one()
    p95 = (
        await q(
            f"SELECT percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms) FROM ai_usage "
            f"WHERE {WINDOW} AND status = 'ok'"
        )
    ).scalar_one_or_none()
    by_task = (
        await q(
            f"SELECT task_key, {MEASURES} FROM ai_usage WHERE {WINDOW} GROUP BY task_key ORDER BY cost DESC, calls DESC"
        )
    ).all()
    by_model = (
        await q(
            f"SELECT provider_id, model_id, {MEASURES} FROM ai_usage WHERE {WINDOW} "
            "GROUP BY provider_id, model_id ORDER BY cost DESC, calls DESC"
        )
    ).all()
    by_org = (
        await q(
            f"SELECT a.*, coalesce(o.name, '(deleted)') AS name FROM (SELECT organization_id, {MEASURES} "
            f"FROM ai_usage WHERE {WINDOW} GROUP BY organization_id) a "
            "LEFT JOIN organizations o ON o.id = a.organization_id ORDER BY a.cost DESC, a.calls DESC LIMIT 100"
        )
    ).all()
    daily = (
        await q(
            "SELECT date_trunc('day', created_at)::date AS day, count(*) AS calls, "
            "coalesce(sum(cost_usd) FILTER (WHERE NOT byok), 0) AS cost, "
            "count(*) FILTER (WHERE status <> 'ok') AS errors FROM ai_usage "
            f"WHERE {WINDOW} GROUP BY 1 ORDER BY 1"
        )
    ).all()
    runs = {
        r.tool: int(r.n)
        for r in (
            await q(
                f"SELECT tool, count(*) AS n FROM tool_runs WHERE status = 'READY' AND {WINDOW} GROUP BY tool"
            )
        ).all()
    }
    return {
        "days": days,
        "total": {**_row(total), "p95_latency_ms": int(p95 or 0)},
        "by_task": [{"task": r.task_key, **_row(r)} for r in by_task],
        "by_model": [{"provider": r.provider_id, "model": r.model_id, **_row(r)} for r in by_model],
        "by_organisation": [
            {"organization_id": str(r.organization_id), "organization": r.name, **_row(r)}
            for r in by_org
        ],
        "daily": [
            {
                "day": r.day.isoformat(),
                "calls": int(r.calls),
                "errors": int(r.errors),
                "cost_usd": round(float(r.cost), 4),
            }
            for r in daily
        ],
        "tool_runs": runs,
    }


@router.get("")
async def read(days: int = Query(30, ge=1, le=365), p: Principal = Depends(require_super_admin)):
    cfg = get_config()
    models = {m.id: m for m in (await cfg.effective("ai.models")).value.items}
    async with admin_session(
        actor_user_id=p.user_id, reason="AI cost report", action="admin.read"
    ) as db:
        out = await _report(db, days)

    # A model that was used but has no price shows a cost of 0, which would read as "free". Say so.
    def unpriced(row: dict) -> bool:
        m = models.get(row["model"])
        paid = row["calls"] - row["own_calls"]
        return paid > 0 and (m is None or not (m.input_cost_per_1m or m.output_cost_per_1m))

    out["prices_missing"] = [
        {"model": r["model"], "provider": r["provider"], "calls": r["calls"] - r["own_calls"]}
        for r in out["by_model"]
        if unpriced(r)
    ]
    out["prices"] = [
        {
            "model_id": m.id,
            "label": f"{m.model_name} ({m.provider_id})",
            "input_per_1m": m.input_cost_per_1m,
            "output_per_1m": m.output_cost_per_1m,
        }
        for m in models.values()
    ]
    return out


@router.get("/export.csv")
async def export(
    group: str = Query("task", pattern="^(task|model|organisation)$"),
    days: int = Query(30, ge=1, le=365),
    p: Principal = Depends(require_super_admin),
):
    """The same figures as the page, one table as CSV (task, model or organisation)."""
    async with admin_session(
        actor_user_id=p.user_id, reason="AI cost export", action="admin.read"
    ) as db:
        rep = await _report(db, days)
    key, rows = {
        "task": ("task", rep["by_task"]),
        "model": ("model", rep["by_model"]),
        "organisation": ("organization", rep["by_organisation"]),
    }[group]
    cols = [
        "calls",
        "ok",
        "errors",
        "error_rate",
        "fallbacks",
        "fallback_rate",
        "own_calls",
        "tokens_in",
        "tokens_out",
        "own_tokens",
        "cost_usd",
        "cost_per_call_usd",
        "avg_latency_ms",
    ]
    head = [key, *(["provider"] if group == "model" else []), *cols]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(head)
    for r in rows:
        # A name that starts with = + - or @ would be run as a formula by a spreadsheet: prefix it.
        label = str(r[key])
        label = "'" + label if label[:1] in "=+-@" else label
        w.writerow([label, *([r["provider"]] if group == "model" else []), *(r[c] for c in cols)])
    return Response(
        buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="ai-cost-by-{group}-{days}d.csv"'},
    )


class Price(BaseModel):
    model_id: str = Field(max_length=60)
    input_per_1m: float = Field(ge=0, le=100_000)
    output_per_1m: float = Field(ge=0, le=100_000)


class PricesIn(BaseModel):
    prices: list[Price] = Field(max_length=200)
    comment: str = Field(min_length=1, max_length=500)


@router.put("/prices")
async def set_prices(body: PricesIn, p: Principal = Depends(require_super_admin)):
    """Set what each model costs per million tokens (dollars). Only prices change; everything else about the models is kept,
    and the change is versioned and audited like any setting."""
    cfg = get_config()
    cur = (await cfg.effective("ai.models")).value.model_dump(mode="json", by_alias=True)["items"]
    known = {m["id"] for m in cur}
    for pr in body.prices:
        if pr.model_id not in known:
            raise HTTPException(
                422, detail={"detail": f"There is no model {pr.model_id}.", "field": "prices"}
            )
    by_id = {pr.model_id: pr for pr in body.prices}
    for m in cur:
        if m["id"] in by_id:
            m["input_cost_per_1m"], m["output_cost_per_1m"] = (
                by_id[m["id"]].input_per_1m,
                by_id[m["id"]].output_per_1m,
            )
    try:
        row = await cfg.save(
            "ai.models", Scope.GLOBAL, "", {"items": cur}, comment=body.comment, actor=p.user_id
        )
    except GuardrailError as e:
        raise HTTPException(422, detail={"detail": str(e)}) from None
    return {"version": row.version}
