# ruff: noqa: S608  (the only text put into the SQL is a constant; every value is a bound parameter)
"""An organisation administrator's view of their own AI use (plan 3.23, ADR 0028).

Shows how much AI the organisation used, for which work, on which days and by whom (tool runs), and how far each AI tool is
into its monthly limit. It shows USAGE (calls, tokens, runs), not what the platform paid: our cost per call is our own business
and is not the customer's price. Calls made on the organisation's own AI account are shown as their own. Only totals: never
prompts, answers or file names."""

from a11y_core import ai_tools, billing
from a11y_core.db import tenant_session
from fastapi import APIRouter, Depends, Query
from sqlalchemy import text

from ..deps import require_company_admin
from ..security import Principal

router = APIRouter(prefix="/org/ai-usage", tags=["org"])

# Plain names for work that is not one of the AI tools.
TASK_NAMES = {
    "code_fix": "Code fixes",
    "code_fix_escalate": "Harder code fixes",
    "code_fix_validate": "Checking code fixes",
    "alt_text": "Alternative text for pictures",
    "vision_audit": "Looking at screenshots",
    "doc_fix_suggest": "Document fix drafts",
    "doc_layout": "Document layout",
    "vpat_narrative": "Report wording",
    "mathml": "Maths",
    "focus_anomaly": "Keyboard focus checks",
    "ad_script": "Audio description scripts",
    "sr_verify": "Screen reader checks",
    "sr_diff_summary": "Screen reader change summaries",
}


def _name(task: str, labels: dict[str, str]) -> str:
    return labels.get(task) or TASK_NAMES.get(task) or task.replace("_", " ").capitalize()


@router.get("")
async def read(days: int = Query(30, ge=1, le=365), p: Principal = Depends(require_company_admin)):
    async with tenant_session(p.org_id) as db:
        plan = (await billing.load_subscription(db)).plan_id
    av = await ai_tools.availability_all(p.org_id, plan)
    from a11y_core.config import get_config  # noqa: PLC0415

    entries = ai_tools.resolve_entries(
        (await get_config().effective("tools.catalog", org_id=p.org_id)).value
    )
    labels = {
        t.task: ai_tools.label_of(tid, entries[tid])
        for tid, t in ai_tools.TOOLS.items()
        if t.task and t.task.startswith("tool_")
    }
    window = "created_at >= now() - make_interval(days => :d)"
    q = {"d": days}
    async with tenant_session(p.org_id) as db:
        total = (
            await db.execute(
                text(
                    "SELECT count(*) AS calls, count(*) FILTER (WHERE status <> 'ok') AS errors, "
                    "coalesce(sum(tokens_in), 0) AS tin, coalesce(sum(tokens_out), 0) AS tout, "
                    "count(*) FILTER (WHERE byok) AS own_calls, "
                    "coalesce(sum(tokens_in + tokens_out) FILTER (WHERE byok), 0) AS own_tokens "
                    f"FROM ai_usage WHERE {window}"
                ),
                q,
            )
        ).one()
        by_task = (
            await db.execute(
                text(
                    "SELECT task_key, count(*) AS calls, count(*) FILTER (WHERE status <> 'ok') AS errors, "
                    "coalesce(sum(tokens_in + tokens_out), 0) AS tokens FROM ai_usage "
                    f"WHERE {window} GROUP BY task_key ORDER BY tokens DESC, calls DESC"
                ),
                q,
            )
        ).all()
        daily = (
            await db.execute(
                text(
                    "SELECT date_trunc('day', created_at)::date AS day, count(*) AS calls, "
                    "coalesce(sum(tokens_in + tokens_out), 0) AS tokens FROM ai_usage "
                    f"WHERE {window} GROUP BY 1 ORDER BY 1"
                ),
                q,
            )
        ).all()
        people = (
            await db.execute(
                text(
                    "SELECT coalesce(u.email, '(removed)') AS who, count(*) AS runs FROM tool_runs r "
                    "LEFT JOIN users u ON u.id = r.user_id "
                    f"WHERE r.status = 'READY' AND r.{window} GROUP BY u.email ORDER BY runs DESC LIMIT 10"
                ),
                q,
            )
        ).all()
    return {
        "days": days,
        "total": {
            "calls": int(total.calls),
            "errors": int(total.errors),
            "tokens_in": int(total.tin),
            "tokens_out": int(total.tout),
            "own_calls": int(total.own_calls),
            "own_tokens": int(total.own_tokens),
        },
        "by_task": [
            {
                "task": r.task_key,
                "name": _name(r.task_key, labels),
                "calls": int(r.calls),
                "errors": int(r.errors),
                "tokens": int(r.tokens),
            }
            for r in by_task
        ],
        "daily": [
            {"day": r.day.isoformat(), "calls": int(r.calls), "tokens": int(r.tokens)}
            for r in daily
        ],
        # Monthly limits are per calendar month whatever period is shown.
        "tools": [
            {
                "id": tid,
                "name": ai_tools.label_of(tid, entries[tid]),
                "available": av[tid].ok,
                "reason": av[tid].reason,
                "used_this_month": av[tid].used,
                "limit": av[tid].limit,
            }
            for tid in ai_tools.HUB_ORDER
            if ai_tools.TOOLS[tid].built
        ],
        "people": [{"who": r.who, "runs": int(r.runs)} for r in people],
    }
