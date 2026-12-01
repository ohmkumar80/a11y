# ruff: noqa: F811
"""An organisation administrator's view of its own AI use (ADR 0028)."""

from a11y_core.config import Scope

from .conftest import make_org, sql
from .test_billing import auth
from .test_documents import _clean_settings, put_setting  # noqa: F401
from .test_reports_api import add_member
from .test_settings import _clean  # noqa: F401

URL = "/org/ai-usage"


async def usage(org, task, *, status="ok", byok=False, tin=100, tout=50, cost=0.5, days_ago=0):
    await sql(
        "INSERT INTO ai_usage (id, organization_id, task_key, provider_id, model_id, status, byok, tokens_in, tokens_out, cost_usd, created_at) "
        "VALUES (gen_random_uuid(), $1, $2, 'p', 'm', $3, $4, $5, $6, $7, now() - make_interval(days => $8))",
        org,
        task,
        status,
        byok,
        tin,
        tout,
        cost,
        days_ago,
    )


async def test_an_administrator_sees_their_own_usage_by_work_and_by_day(client):
    org, admin, _ = await make_org(plan="GROWTH")
    other, _, _ = await make_org(plan="GROWTH")
    await usage(org, "tool_text")
    await usage(org, "tool_text")
    await usage(org, "code_fix", status="error", tin=0, tout=0)
    await usage(org, "code_fix", byok=True, tin=1000, tout=500)
    await usage(other, "tool_text", tin=99999)  # someone else's: never counted
    d = (await client.get(URL, headers=auth(org, admin))).json()
    assert d["total"] == {
        "calls": 4,
        "errors": 1,
        "tokens_in": 1200,
        "tokens_out": 600,
        "own_calls": 1,
        "own_tokens": 1500,
    }
    names = {t["task"]: t for t in d["by_task"]}
    assert names["tool_text"]["name"] == "Writing Studio" and names["tool_text"]["calls"] == 2
    assert names["code_fix"]["name"] == "Code fixes" and names["code_fix"]["errors"] == 1
    assert d["daily"] and d["days"] == 30


async def test_what_the_platform_paid_is_never_shown_to_a_customer(client):
    org, admin, _ = await make_org(plan="GROWTH")
    await usage(org, "tool_text", cost=7.77)
    r = await client.get(URL, headers=auth(org, admin))
    assert "7.77" not in r.text and "cost" not in r.text.lower()


async def test_tool_limits_show_the_month_so_far_and_names_follow_the_administrators_wording(
    client,
):
    org, admin, _ = await make_org(plan="GROWTH")
    await put_setting(
        "tools.catalog",
        Scope.ORG,
        str(org),
        items=[
            {
                "id": "text",
                "label": "Draft Desk",
                "enabled": True,
                "plans": ["GROWTH"],
                "limits": [{"id": "GROWTH", "limit": 5}],
            }
        ],
    )
    await sql(
        "INSERT INTO tool_runs (id, organization_id, user_id, tool, status, expires_at) "
        "SELECT gen_random_uuid(), $1, $2, 'text', 'READY', now() + interval '1 day' FROM generate_series(1, 3)",
        org,
        admin,
    )
    d = (await client.get(URL, headers=auth(org, admin))).json()
    t = {x["id"]: x for x in d["tools"]}["text"]
    assert t["name"] == "Draft Desk" and t["used_this_month"] == 3 and t["limit"] == 5
    assert d["people"][0]["runs"] == 3
    assert {x["id"] for x in d["tools"]} == {
        "assessments",
        "text",
        "translations",
        "editing",
        "standards",
        "accessibility",
        "promptly",
    }


async def test_the_period_is_respected_and_validated(client):
    org, admin, _ = await make_org(plan="GROWTH")
    await usage(org, "tool_text", days_ago=40)
    assert (await client.get(f"{URL}?days=30", headers=auth(org, admin))).json()["total"][
        "calls"
    ] == 0
    assert (await client.get(f"{URL}?days=90", headers=auth(org, admin))).json()["total"][
        "calls"
    ] == 1
    assert (await client.get(f"{URL}?days=0", headers=auth(org, admin))).status_code == 422


async def test_members_and_signed_out_visitors_cannot_see_it(client):
    org, admin, _ = await make_org(plan="GROWTH")
    member = await add_member(org)
    assert (await client.get(URL, headers=auth(org, member, "STANDARD_USER"))).status_code == 403
    assert (await client.get(URL)).status_code == 401
