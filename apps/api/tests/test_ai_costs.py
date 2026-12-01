# ruff: noqa: F811
"""The AI cost view for platform administrators (plan 3.11.2 FinOps, story US-235)."""

import csv
import io

from a11y_core.ai import LLMRequest, Message, get_gateway
from a11y_core.config import Scope, get_config

from .conftest import make_org, sql, super_admin_headers
from .test_ai_gateway import model, prov
from .test_billing import auth
from .test_documents import _clean_settings  # noqa: F401
from .test_settings import _clean  # noqa: F401

URL = "/admin/ai-costs"


async def setup_models(*, price_in=0.0, price_out=0.0, fallback=False):
    cfg = get_config()
    await cfg.save(
        "ai.providers",
        Scope.GLOBAL,
        "",
        {"items": [prov("a"), prov("b")]},
        comment="test-ai",
        actor=None,
    )
    items = [
        {**model("main", "a"), "input_cost_per_1m": price_in, "output_cost_per_1m": price_out},
        {**model("backup", "b"), "input_cost_per_1m": 1.0, "output_cost_per_1m": 2.0},
    ]
    if fallback:
        items[0]["model_name"] = "fail"  # the main model always fails, so the backup answers
    await cfg.save("ai.models", Scope.GLOBAL, "", {"items": items}, comment="test-ai", actor=None)
    await cfg.save(
        "ai.route.code_fix",
        Scope.GLOBAL,
        "",
        {"primary_model_id": "main", "fallback_model_ids": ["backup"]},
        comment="test-ai",
        actor=None,
    )


async def call(org, task="code_fix"):
    return await get_gateway().complete(LLMRequest(task, [Message("user", "x" * 400)], org_id=org))


async def clean():
    await sql("DELETE FROM ai_usage WHERE task_key IN ('code_fix', 'tool_text')")


async def test_cost_tokens_calls_and_rates_by_task_model_and_organisation():
    await clean()
    await setup_models(price_in=2.0, price_out=4.0)
    a, ua, _ = await make_org(plan="GROWTH")
    b, ub, _ = await make_org(plan="GROWTH")
    for _ in range(3):
        await call(a)
    await call(b)
    import httpx
    from httpx import ASGITransport

    from a11y_api.main import app

    async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r = await c.get(URL, headers=super_admin_headers())
    assert r.status_code == 200, r.text
    d = r.json()
    t = {x["task"]: x for x in d["by_task"]}["code_fix"]
    assert t["calls"] >= 4 and t["errors"] == 0 and t["cost_usd"] > 0 and t["tokens_in"] > 0
    m = next(x for x in d["by_model"] if x["model"] == "main")
    assert m["calls"] >= 4 and m["cost_usd"] > 0 and m["provider"] == "a"
    orgs = {x["organization_id"]: x for x in d["by_organisation"]}
    assert orgs[str(a)]["calls"] == 3 and orgs[str(b)]["calls"] == 1
    assert orgs[str(a)]["cost_usd"] > orgs[str(b)]["cost_usd"]  # three calls cost more than one
    assert d["total"]["calls"] >= 4 and d["daily"] and d["days"] == 30
    await clean()


async def test_a_fallback_and_an_error_are_counted_separately():
    await clean()
    await setup_models(fallback=True)
    org, user, _ = await make_org(plan="GROWTH")
    await call(org)  # main fails, backup answers
    import httpx
    from httpx import ASGITransport

    from a11y_api.main import app

    async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        d = (await c.get(URL, headers=super_admin_headers())).json()
    o = next(x for x in d["by_organisation"] if x["organization_id"] == str(org))
    assert (
        o["calls"] == 2 and o["errors"] == 1 and o["fallbacks"] == 1
    )  # two attempts: one failed, one answered by the backup
    assert o["error_rate"] == 0.5 and o["fallback_rate"] == 1.0
    main = next(x for x in d["by_model"] if x["model"] == "main")
    backup = next(x for x in d["by_model"] if x["model"] == "backup")
    assert main["errors"] >= 1 and backup["fallbacks"] >= 1
    await clean()


async def test_a_model_that_was_used_without_a_price_is_called_out_and_prices_can_be_set(client):
    await clean()
    await setup_models()  # main has no price
    org, user, _ = await make_org(plan="GROWTH")
    await call(org)
    sa = super_admin_headers()
    d = (await client.get(URL, headers=sa)).json()
    assert [x["model"] for x in d["prices_missing"]] == ["main"]
    assert {p["model_id"]: p["input_per_1m"] for p in d["prices"]}["backup"] == 1.0
    r = await client.put(
        f"{URL}/prices",
        headers=sa,
        json={
            "prices": [{"model_id": "main", "input_per_1m": 0.5, "output_per_1m": 1.5}],
            "comment": "test-ai",
        },
    )
    assert r.status_code == 200
    d = (await client.get(URL, headers=sa)).json()
    assert d["prices_missing"] == []
    models = {p["model_id"]: p for p in d["prices"]}
    assert (
        models["main"]["output_per_1m"] == 1.5 and models["backup"]["input_per_1m"] == 1.0
    )  # others untouched
    bad = await client.put(
        f"{URL}/prices",
        headers=sa,
        json={
            "prices": [{"model_id": "ghost", "input_per_1m": 1, "output_per_1m": 1}],
            "comment": "x",
        },
    )
    assert bad.status_code == 422
    neg = await client.put(
        f"{URL}/prices",
        headers=sa,
        json={
            "prices": [{"model_id": "main", "input_per_1m": -1, "output_per_1m": 1}],
            "comment": "x",
        },
    )
    assert neg.status_code == 422
    await clean()


async def test_an_organisations_own_account_is_counted_as_calls_but_never_as_our_cost(client):
    await clean()
    org, user, _ = await make_org(plan="ENTERPRISE")
    await sql(
        "INSERT INTO ai_usage (id, organization_id, task_key, provider_id, model_id, status, byok, tokens_in, tokens_out, cost_usd, latency_ms) "
        "VALUES (gen_random_uuid(), $1, 'code_fix', 'own-text', 'own-text', 'ok', true, 1000, 500, 9.99, 120)",
        org,
    )
    d = (await client.get(URL, headers=super_admin_headers())).json()
    o = next(x for x in d["by_organisation"] if x["organization_id"] == str(org))
    assert o["own_calls"] == 1 and o["own_tokens"] == 1500 and o["cost_usd"] == 0
    assert d["prices_missing"] == [] or all(
        x["provider"] != "own-text" for x in d["prices_missing"]
    )
    await clean()


async def test_the_period_is_respected_and_validated(client):
    await clean()
    org, user, _ = await make_org(plan="GROWTH")
    await sql(
        "INSERT INTO ai_usage (id, organization_id, task_key, provider_id, model_id, status, tokens_in, cost_usd, created_at) "
        "VALUES (gen_random_uuid(), $1, 'code_fix', 'a', 'main', 'ok', 10, 1, now() - interval '40 days')",
        org,
    )
    sa = super_admin_headers()
    short = (await client.get(f"{URL}?days=30", headers=sa)).json()
    assert all(x["organization_id"] != str(org) for x in short["by_organisation"])
    long = (await client.get(f"{URL}?days=90", headers=sa)).json()
    assert any(x["organization_id"] == str(org) for x in long["by_organisation"])
    assert (await client.get(f"{URL}?days=0", headers=sa)).status_code == 422
    assert (await client.get(f"{URL}?days=999", headers=sa)).status_code == 422
    await clean()


async def test_the_csv_matches_the_page_and_cannot_run_as_a_formula(client):
    await clean()
    await setup_models(price_in=2.0, price_out=4.0)
    org, user, _ = await make_org(name="test-=HYPERLINK(1)", plan="GROWTH")
    await sql("UPDATE organizations SET name = '=HYPERLINK(\"x\")' WHERE id = $1", org)
    await call(org)
    sa = super_admin_headers()
    r = await client.get(f"{URL}/export.csv?group=organisation", headers=sa)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(r.text)))
    assert rows[0][0] == "organization" and "cost_usd" in rows[0]
    mine = [x for x in rows[1:] if "HYPERLINK" in x[0]]
    assert mine and mine[0][0].startswith("'=")  # a spreadsheet would otherwise run it
    task = list(
        csv.reader(io.StringIO((await client.get(f"{URL}/export.csv?group=task", headers=sa)).text))
    )
    assert task[0][0] == "task" and any(x[0] == "code_fix" for x in task[1:])
    assert (await client.get(f"{URL}/export.csv?group=nope", headers=sa)).status_code == 422
    await clean()


async def test_only_platform_administrators_can_see_costs(client):
    org, user, _ = await make_org(plan="ENTERPRISE")
    assert (await client.get(URL, headers=auth(org, user))).status_code == 403
    assert (await client.get(URL)).status_code == 401
    assert (await client.get(f"{URL}/export.csv", headers=auth(org, user))).status_code == 403
    assert (
        await client.put(
            f"{URL}/prices", headers=auth(org, user), json={"prices": [], "comment": "x"}
        )
    ).status_code == 403
