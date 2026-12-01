# ruff: noqa: F811
"""The AI tools hub (plan 3.23, ADR 0028)."""

import json
import uuid

import pytest
from a11y_core import ai_tools
from a11y_core.ai.adapters import ADAPTERS
from a11y_core.ai.types import ProviderAdapter, RawResult
from a11y_core.config import Scope, get_config

from .conftest import make_org, sql, super_admin_headers
from .test_ai_gateway import model, prov
from .test_billing import auth
from .test_documents import _clean_settings, put_setting  # noqa: F401
from .test_reports_api import add_member
from .test_settings import _clean  # noqa: F401

URL = "/tools"


class Scripted(ProviderAdapter):
    """Answers from a queue (or a function) and records what it was asked."""

    def __init__(self) -> None:
        self.replies: list = []
        self.calls: list[dict] = []

    async def complete(self, provider, model, params, req):
        self.calls.append(
            {"task": req.task, "messages": req.messages, "json": req.json_mode, "org": req.org_id}
        )
        r = self.replies.pop(0) if self.replies else "ok"
        if isinstance(r, Exception):
            raise r
        return RawResult(r, 10, 5)

    async def test_connection(self, provider, model=None):
        return None


@pytest.fixture
def ai(monkeypatch):
    s = Scripted()
    monkeypatch.setitem(ADAPTERS, "fake", s)
    yield s


async def _wipe():
    await sql("DELETE FROM ai_usage WHERE task_key LIKE 'tool_%' OR task_key = 'alt_text'")
    # The admin route saves with its own comment, so the shared cleanup (which looks for 'test-') would miss it.
    await sql("DELETE FROM setting_versions WHERE key IN ('tools.catalog', 'tools.standards')")
    r = get_config()._r()
    for k in await r.keys("cfg:*"):
        await r.delete(k)


@pytest.fixture(autouse=True)
async def _tool_clean():
    await _wipe()
    yield
    await _wipe()


TASKS = [
    "tool_text",
    "tool_translate",
    "tool_edit",
    "tool_prompt",
    "tool_assessment",
    "tool_standards",
    "alt_text",
]


async def models_for(*tasks, vision=False):
    """The platform has a model for these tasks."""
    cfg = get_config()
    await cfg.save(
        "ai.providers", Scope.GLOBAL, "", {"items": [prov("p")]}, comment="test-ai", actor=None
    )
    caps = ("text", "vision", "json") if vision else ("text", "json")
    await cfg.save(
        "ai.models",
        Scope.GLOBAL,
        "",
        {"items": [model("m", "p", caps=caps)]},
        comment="test-ai",
        actor=None,
    )
    for t in tasks:
        await cfg.save(
            f"ai.route.{t}",
            Scope.GLOBAL,
            "",
            {"primary_model_id": "m"},
            comment="test-ai",
            actor=None,
        )


async def run(client, org, user, tool, inputs, role="COMPANY_ADMIN"):
    return await client.post(
        f"{URL}/{tool}/run", headers=auth(org, user, role), json={"inputs": inputs}
    )


async def growth():
    org, user, _ = await make_org(plan="GROWTH")
    return org, user


# --- the catalogue and who may use what ---------------------------------------------------------------------------------


async def test_the_hub_lists_every_tool_with_a_reason_when_one_is_not_available(client, ai):
    org, user = await growth()
    d = (await client.get(URL, headers=auth(org, user))).json()
    tools = {t["id"]: t for t in d["tools"]}
    assert [t["id"] for t in d["tools"]] == list(ai_tools.HUB_ORDER) and len(tools) == 10
    assert (
        tools["assessments"]["reason"] == "not_in_plan"
        and tools["assessments"]["available"] is False
    )
    assert tools["images"]["reason"] == "coming_soon" and tools["video"]["reason"] == "coming_soon"
    # in the plan, but no model chosen yet
    assert (
        tools["text"]["reason"] == "not_configured" and "administrator" in tools["text"]["message"]
    )
    # the accessibility service needs no model to be offered
    assert tools["accessibility"]["available"] is True
    assert (await client.get(URL)).status_code == 401
    await models_for("tool_text")
    d = (await client.get(URL, headers=auth(org, user))).json()
    t = {x["id"]: x for x in d["tools"]}["text"]
    assert t["available"] is True and t["limit"] == 200 and t["used"] == 0


async def test_enterprise_gets_every_built_tool_and_a_trial_gets_none_of_the_writing_tools(
    client, ai
):
    await models_for(*TASKS)
    ent, eu, _ = await make_org(plan="ENTERPRISE")
    d = {t["id"]: t for t in (await client.get(URL, headers=auth(ent, eu))).json()["tools"]}
    assert all(
        d[i]["available"]
        for i in (
            "text",
            "translations",
            "editing",
            "promptly",
            "assessments",
            "standards",
            "accessibility",
        )
    )
    assert all(
        d[i]["limit"] is None for i in ("text", "assessments")
    )  # unlimited on Enterprise by default
    tr, tu, _ = await make_org(plan="TRIAL", trial_days=10)
    d = {t["id"]: t for t in (await client.get(URL, headers=auth(tr, tu))).json()["tools"]}
    assert d["text"]["reason"] == "not_in_plan" and d["accessibility"]["available"] is True


async def test_an_administrator_decides_which_plans_get_a_tool_and_the_limit(client, ai):
    await models_for(*TASKS)
    org, user = await growth()
    sa = super_admin_headers()
    page = (await client.get("/admin/ai-tools", headers=sa)).json()
    assert page["plans"] == ["TRIAL", "STARTER", "GROWTH", "ENTERPRISE"]
    by = {t["id"]: t for t in page["tools"]}
    assert by["text"]["model_set"] is True and by["images"]["built"] is False
    items = [t["entry"] for t in page["tools"]]
    for e in items:
        if e["id"] == "assessments":
            e["plans"] = ["GROWTH", "ENTERPRISE"]
            e["limits"] = [{"id": "GROWTH", "limit": 1}]
        if e["id"] == "text":
            e["enabled"] = False
    assert (
        await client.put("/admin/ai-tools", headers=sa, json={"items": items})
    ).status_code == 200
    d = {t["id"]: t for t in (await client.get(URL, headers=auth(org, user))).json()["tools"]}
    assert d["assessments"]["available"] is True and d["assessments"]["limit"] == 1
    assert d["text"]["reason"] == "switched_off"
    r = await run(client, org, user, "text", {"prompt": "hello"})
    assert r.status_code == 403 and r.json()["code"] == "switched_off"
    # the limit holds
    src = {
        "source": "Plants make food from light, water and air. This is called photosynthesis.",
        "question_types": ["true_false"],
    }
    ai.replies = [
        json.dumps(
            {
                "title": "T",
                "questions": [
                    {"type": "true_false", "question": "Plants use light?", "answer": "true"}
                ],
            }
        )
    ]
    assert (await run(client, org, user, "assessments", src)).status_code == 200
    r = await run(client, org, user, "assessments", src)
    assert r.status_code == 429 and r.json()["code"] == "limit_reached"


async def test_the_admin_matrix_refuses_nonsense_and_is_for_platform_admins_only(client):
    sa = super_admin_headers()
    bad = [{"id": "not-a-tool", "enabled": True, "plans": [], "limits": []}]
    assert (await client.put("/admin/ai-tools", headers=sa, json={"items": bad})).status_code == 422
    dup = [{"id": "text", "plans": ["GROWTH", "GROWTH"]}]
    assert (await client.put("/admin/ai-tools", headers=sa, json={"items": dup})).status_code == 422
    org, user = await growth()
    assert (await client.get("/admin/ai-tools", headers=auth(org, user))).status_code == 403
    assert (
        await client.put("/admin/ai-tools", headers=auth(org, user), json={"items": []})
    ).status_code == 403


async def test_one_organisation_can_be_given_a_different_set_of_tools(client, ai):
    await models_for(*TASKS)
    a, ua = await growth()
    b, ub = await growth()
    await put_setting(
        "tools.catalog",
        Scope.ORG,
        str(a),
        items=[{"id": "standards", "enabled": True, "plans": ["GROWTH"], "limits": []}],
    )
    da = {t["id"]: t for t in (await client.get(URL, headers=auth(a, ua))).json()["tools"]}
    db = {t["id"]: t for t in (await client.get(URL, headers=auth(b, ub))).json()["tools"]}
    assert da["standards"]["available"] is True and db["standards"]["reason"] == "not_in_plan"


async def test_the_master_switch_turns_every_tool_off_with_a_plain_message(client, ai):
    await models_for(*TASKS)
    org, user = await growth()
    await put_setting("flags", Scope.ORG, str(org), ai_tools=False)
    d = (await client.get(URL, headers=auth(org, user))).json()
    assert d["enabled"] is False and all(t["reason"] == "flag_off" for t in d["tools"])
    r = await run(client, org, user, "text", {"prompt": "hi"})
    assert r.status_code == 403 and r.json()["code"] == "feature_disabled"


# --- the writing tools ----------------------------------------------------------------------------------------------------


async def test_generate_text_sends_the_choices_and_keeps_the_result(client, ai):
    await models_for("tool_text")
    org, user = await growth()
    ai.replies = ["Dear team, the launch is on Friday."]
    r = await run(
        client,
        org,
        user,
        "text",
        {
            "prompt": "Announce the launch",
            "tone": "friendly",
            "length": "short",
            "audience": "staff",
        },
    )
    assert r.status_code == 200, r.text
    d = r.json()
    assert (
        d["output"] == {"text": "Dear team, the launch is on Friday."}
        and d["tokens_in"] == 10
        and d["byok"] is False
    )
    sent = ai.calls[0]
    assert sent["task"] == "tool_text" and sent["org"] == org
    user_msg = sent["messages"][-1].content
    assert (
        "Announce the launch" in user_msg
        and "friendly" in user_msg
        and "about 100 words" in user_msg
        and "staff" in user_msg
    )
    row = (
        await sql(
            "SELECT status, tool, inputs, model_id, tokens_out FROM tool_runs WHERE organization_id=$1",
            org,
        )
    )[0]
    assert (
        row["status"] == "READY"
        and row["tool"] == "text"
        and row["model_id"] == "m"
        and row["tokens_out"] == 5
    )
    assert json.loads(row["inputs"])["prompt"] == "Announce the launch"
    assert (await client.get(URL, headers=auth(org, user))).json()["tools"][2]["used"] == 1


async def test_a_tool_without_a_model_says_so_and_nothing_is_counted(client, ai):
    org, user = await growth()
    r = await run(client, org, user, "text", {"prompt": "hi"})
    assert r.status_code == 503 and r.json()["code"] == "not_configured"
    assert await sql("SELECT 1 FROM tool_runs WHERE organization_id=$1", org) == []


async def test_translate_and_edit_give_the_model_their_instructions(client, ai):
    await models_for("tool_translate", "tool_edit")
    org, user = await growth()
    ai.replies = ["Bonjour le monde", "Short."]
    r = await run(
        client,
        org,
        user,
        "translations",
        {"text": "Hello world", "target_language": "French", "source_language": "English"},
    )
    assert r.json()["output"]["text"] == "Bonjour le monde"
    sys_msg = ai.calls[0]["messages"][0].content
    assert "from English into French" in sys_msg and "Keep the structure" in sys_msg
    r = await run(
        client,
        org,
        user,
        "editing",
        {"text": "A very long sentence.", "action": "plain_language", "reading_level": "grade 6"},
    )
    assert r.json()["output"]["text"] == "Short."
    sys_msg = ai.calls[1]["messages"][0].content
    assert "plain language" in sys_msg and "grade 6" in sys_msg


async def test_a_code_fence_around_the_answer_is_removed(client, ai):
    await models_for("tool_text")
    org, user = await growth()
    ai.replies = ["```\nHello there\n```"]
    assert (await run(client, org, user, "text", {"prompt": "hi"})).json()["output"][
        "text"
    ] == "Hello there"


@pytest.mark.parametrize(
    "tool,inputs,field",
    [
        ("text", {"prompt": ""}, "prompt"),
        ("text", {"prompt": "x" * 4001}, "prompt"),
        ("text", {"prompt": "hi", "tone": "angry"}, "tone"),
        ("translations", {"text": "hi"}, "target_language"),
        ("editing", {"text": "hi", "action": "delete_everything"}, "action"),
        ("accessibility", {"image_base64": "x" * 30, "media_type": "image/svg+xml"}, "media_type"),
    ],
)
async def test_bad_input_is_refused_with_the_field_and_costs_nothing(
    client, ai, tool, inputs, field
):
    await models_for(*TASKS, vision=True)
    org, user, _ = await make_org(plan="ENTERPRISE")
    r = await run(client, org, user, tool, inputs)
    assert r.status_code == 422 and r.json()["field"] == field
    assert ai.calls == []


async def test_promptly_returns_a_prompt_and_tips(client, ai):
    await models_for("tool_prompt")
    org, user = await growth()
    ai.replies = [
        json.dumps(
            {
                "prompt": "You are a tutor. Explain [topic] to a [age]-year-old.",
                "notes": ["Fill in the brackets", "Add an example"],
            }
        )
    ]
    r = await run(
        client, org, user, "promptly", {"goal": "explain a topic to a child", "use_for": "text"}
    )
    assert (
        r.json()["output"]["prompt"].startswith("You are a tutor")
        and len(r.json()["output"]["notes"]) == 2
    )
    assert ai.calls[0]["json"] is True


# --- checked output ---------------------------------------------------------------------------------------------------------


def q(**kw):
    return {
        "type": "multiple_choice",
        "question": "What do plants need to make food?",
        "options": ["Light", "Sand", "Plastic", "Glass"],
        "answer": "Light",
        "explanation": "They use light.",
        **kw,
    }


async def test_assessment_questions_are_checked_and_bad_ones_dropped(client, ai):
    await models_for("tool_assessment")
    org, user, _ = await make_org(plan="ENTERPRISE")
    good = q(answer="A")  # a letter is turned into the option's text
    bad_answer = q(answer="Not an option")
    two_options = q(options=["a", "b"])
    tf = {
        "type": "true_false",
        "question": "Plants need light to make food.",
        "answer": "TRUE",
        "explanation": "Yes.",
    }
    ai.replies = [json.dumps({"title": "Plants", "questions": [good, bad_answer, two_options, tf]})]
    r = await run(
        client,
        org,
        user,
        "assessments",
        {
            "source": "Plants use light to make food.",
            "question_types": ["multiple_choice", "true_false"],
            "count": 5,
        },
    )
    out = r.json()["output"]
    assert (
        [x["answer"] for x in out["questions"]] == ["Light", "True"]
        and out["dropped"] == 2
        and out["requested"] == 5
    )
    assert "Check every question" in out["note"]
    assert ai.calls[0]["json"] is True and "ONLY the material" in ai.calls[0]["messages"][0].content


async def test_a_question_type_that_was_not_asked_for_is_dropped(client, ai):
    await models_for("tool_assessment")
    org, user, _ = await make_org(plan="ENTERPRISE")
    ai.replies = [
        json.dumps(
            {
                "title": "T",
                "questions": [
                    q(),
                    {
                        "type": "short_answer",
                        "question": "Name one thing plants need.",
                        "answer": "Light",
                    },
                ],
            }
        )
    ]
    out = (
        await run(
            client,
            org,
            user,
            "assessments",
            {"source": "Plants need light.", "question_types": ["short_answer"]},
        )
    ).json()["output"]
    assert [x["type"] for x in out["questions"]] == ["short_answer"]


async def test_an_unusable_answer_gets_one_repair_attempt_then_fails_without_counting(client, ai):
    await models_for("tool_assessment")
    org, user, _ = await make_org(plan="ENTERPRISE")
    ai.replies = [
        "Sure! Here are some questions...",
        json.dumps({"title": "T", "questions": [q()]}),
    ]
    r = await run(client, org, user, "assessments", {"source": "Plants need light."})
    assert r.status_code == 200 and len(ai.calls) == 2
    assert "not usable" in ai.calls[1]["messages"][-1].content
    # twice wrong: the run fails, is recorded as failed, and does not count
    ai.calls.clear()
    ai.replies = ["no json", "still no json"]
    r = await run(client, org, user, "assessments", {"source": "Plants need light."})
    assert r.status_code == 502 and r.json()["code"] == "bad_output" and len(ai.calls) == 2
    rows = await sql(
        "SELECT status FROM tool_runs WHERE organization_id=$1 ORDER BY created_at", org
    )
    assert [x["status"] for x in rows] == ["READY", "FAILED"]
    used = {t["id"]: t for t in (await client.get(URL, headers=auth(org, user))).json()["tools"]}[
        "assessments"
    ]["used"]
    assert used == 1


STD = {
    "frameworks": [
        {
            "id": "demo",
            "label": "Demo standards",
            "items": [
                {"code": "D.1", "title": "Plants make food using light"},
                {"code": "D.2", "title": "Fractions"},
            ],
        },
        {"id": "free", "label": "Free text standards", "items": []},
    ]
}


async def test_standards_codes_must_be_in_the_catalogue_when_there_is_one(client, ai):
    await models_for("tool_standards")
    await put_setting("tools.standards", Scope.GLOBAL, "", **STD)
    org, user, _ = await make_org(plan="ENTERPRISE")
    ai.replies = [
        json.dumps(
            {
                "matches": [
                    {
                        "code": "d.1",
                        "title": "x",
                        "reason": "Covers photosynthesis",
                        "confidence": "HIGH",
                    },
                    {"code": "Z.9", "title": "Invented", "reason": "?", "confidence": "high"},
                ]
            }
        )
    ]
    r = await run(
        client, org, user, "standards", {"content": "Plants use light.", "framework": "demo"}
    )
    out = r.json()["output"]
    assert out["verified"] is True and out["rejected"] == 1
    assert out["matches"] == [
        {
            "code": "D.1",
            "title": "Plants make food using light",
            "reason": "Covers photosynthesis",
            "confidence": "high",
        }
    ]
    assert "D.1: Plants make food using light" in ai.calls[0]["messages"][0].content


async def test_without_a_catalogue_every_code_is_marked_unverified(client, ai):
    await models_for("tool_standards")
    await put_setting("tools.standards", Scope.GLOBAL, "", **STD)
    org, user, _ = await make_org(plan="ENTERPRISE")
    ai.replies = [
        json.dumps(
            {
                "matches": [
                    {"code": "ABC.1", "title": "Something", "reason": "r", "confidence": "low"}
                ]
            }
        )
    ]
    out = (
        await run(client, org, user, "standards", {"content": "Content", "framework": "free"})
    ).json()["output"]
    assert (
        out["verified"] is False
        and "NOT checked" in out["note"]
        and out["matches"][0]["code"] == "ABC.1"
    )
    r = await run(client, org, user, "standards", {"content": "Content", "framework": "nope"})
    assert r.status_code == 422 and r.json()["code"] == "unknown_framework"
    d = (await client.get(URL, headers=auth(org, user))).json()
    assert {f["id"]: f["verified"] for f in d["frameworks"]} == {"demo": True, "free": False}


async def test_alt_text_goes_to_a_vision_model_and_decorative_is_recognised(client, ai):
    await models_for("alt_text", vision=True)
    org, user = await growth()
    pic = {
        "image_base64": "iVBORw0KGgo" + "A" * 40,
        "media_type": "image/png",
        "context": "A page about plants",
    }
    ai.replies = ["A green seedling growing from soil.", "DECORATIVE"]
    r = await run(client, org, user, "accessibility", pic)
    assert r.json()["output"] == {
        "text": "A green seedling growing from soil.",
        "decorative": False,
    }
    sent = ai.calls[0]["messages"][-1]
    assert (
        sent.images
        and sent.images[0][0] == "image/png"
        and "A page about plants" in ai.calls[0]["messages"][0].content
    )
    r = await run(client, org, user, "accessibility", pic)
    assert r.json()["output"] == {"text": "", "decorative": True}
    # the picture itself is not kept
    row = (
        await sql(
            "SELECT inputs FROM tool_runs WHERE organization_id=$1 ORDER BY created_at LIMIT 1", org
        )
    )[0]
    assert json.loads(row["inputs"])["image_base64"] == "(not kept)"


async def test_tools_use_the_organisations_own_models_and_respect_own_models_only(client, ai):
    await models_for("tool_text")
    org, user, _ = await make_org(plan="ENTERPRISE")
    # The organisation has only an image model of its own, and asked for its own models only: a text tool has nothing to use.
    slot = {
        "id": "image",
        "provider_type": "openai_compatible",
        "base_url": "https://models.example.com/v1",
        "model_name": "v",
    }
    await put_setting(
        "ai.byok", Scope.ORG, str(org), enabled=True, own_models_only=True, slots=[slot]
    )
    r = await run(client, org, user, "text", {"prompt": "hi"}, role="COMPANY_ADMIN")
    assert r.status_code == 409 and r.json()["code"] == "own_models_only"
    assert ai.calls == []  # never handed to the platform's model


# --- history, isolation, retention ----------------------------------------------------------------------------------------


async def test_people_see_their_own_results_and_administrators_see_everyones(client, ai):
    await models_for("tool_text")
    org, admin = await growth()
    member = await add_member(org)
    ai.replies = ["by admin", "by member"]
    await run(client, org, admin, "text", {"prompt": "one"})
    await run(client, org, member, "text", {"prompt": "two"}, role="STANDARD_USER")
    mine = (await client.get(f"{URL}/runs", headers=auth(org, member, "STANDARD_USER"))).json()[
        "items"
    ]
    assert [i["output"]["text"] for i in mine] == ["by member"]
    everyone = (await client.get(f"{URL}/runs?tool=text", headers=auth(org, admin))).json()["items"]
    assert {i["output"]["text"] for i in everyone} == {"by admin", "by member"}
    rid = mine[0]["id"]
    assert (await client.delete(f"{URL}/runs/{rid}", headers=auth(org, admin))).status_code == 204
    assert (await client.delete(f"{URL}/runs/{rid}", headers=auth(org, admin))).status_code == 404


async def test_one_organisations_results_are_invisible_to_another(client, ai):
    await models_for("tool_text")
    a, ua = await growth()
    b, ub = await growth()
    ai.replies = ["secret of a"]
    run_id = (await run(client, a, ua, "text", {"prompt": "x"})).json()["id"]
    assert (await client.get(f"{URL}/runs", headers=auth(b, ub))).json()["items"] == []
    assert (await client.delete(f"{URL}/runs/{run_id}", headers=auth(b, ub))).status_code == 404
    # B's attempts did not remove it: it is still there for A.
    assert (await sql("SELECT count(*) AS n FROM tool_runs WHERE id=$1", uuid.UUID(run_id)))[0][
        "n"
    ] == 1


async def test_old_results_are_deleted_after_the_retention_period(client, ai):
    await models_for("tool_text")
    org, user = await growth()
    ai.replies = ["old", "new"]
    old = (await run(client, org, user, "text", {"prompt": "a"})).json()["id"]
    await run(client, org, user, "text", {"prompt": "b"})
    await sql(
        "UPDATE tool_runs SET expires_at = now() - interval '1 day' WHERE id=$1", uuid.UUID(old)
    )
    assert await ai_tools.purge_expired() >= 1
    left = await sql("SELECT id FROM tool_runs WHERE organization_id=$1", org)
    assert len(left) == 1 and str(left[0]["id"]) != old


async def test_running_tools_too_quickly_is_limited(client, ai):
    await models_for("tool_text")
    org, user = await growth()
    await sql(
        "INSERT INTO tool_runs (id, organization_id, tool, status, expires_at) "
        "SELECT gen_random_uuid(), $1, 'text', 'FAILED', now() + interval '1 day' FROM generate_series(1, 30)",
        org,
    )
    r = await run(client, org, user, "text", {"prompt": "hi"})
    assert r.status_code == 429 and r.json()["code"] == "rate_limited"


async def test_a_provider_outage_is_explained_and_not_counted(client, ai):
    from a11y_core.ai.types import ProviderError

    await models_for("tool_text")
    org, user = await growth()
    ai.replies = [ProviderError("down")]
    r = await run(client, org, user, "text", {"prompt": "hi"})
    assert r.status_code == 503 and r.json()["code"] == "ai_failed"
    assert await sql("SELECT 1 FROM tool_runs WHERE organization_id=$1", org) == []


async def test_each_tool_has_its_own_name_that_an_administrator_can_change(client, ai):
    await models_for(*TASKS)
    org, user = await growth()
    other, ou = await growth()
    names = {
        t["id"]: t["label"]
        for t in (await client.get(URL, headers=auth(org, user))).json()["tools"]
    }
    assert (
        names["text"] == "Writing Studio"
        and names["promptly"] == "Prompt Coach"
        and names["assessments"] == "Quiz Builder"
    )
    assert len(set(names.values())) == 10
    sa = super_admin_headers()
    page = (await client.get("/admin/ai-tools", headers=sa)).json()
    assert {t["id"]: t["default_label"] for t in page["tools"]}["text"] == "Writing Studio"
    items = [t["entry"] for t in page["tools"]]
    for e in items:
        if e["id"] == "text":
            e["label"] = "Draft Desk"
        if e["id"] == "promptly":
            e["label"] = "   "  # blank: the built-in name is used
    assert (
        await client.put("/admin/ai-tools", headers=sa, json={"items": items})
    ).status_code == 200
    d = {
        t["id"]: t["label"]
        for t in (await client.get(URL, headers=auth(org, user))).json()["tools"]
    }
    assert d["text"] == "Draft Desk" and d["promptly"] == "Prompt Coach"
    # a name that is too long is refused
    items[0]["label"] = "x" * 41
    assert (
        await client.put("/admin/ai-tools", headers=sa, json={"items": items})
    ).status_code == 422
    # one organisation can be given its own wording
    await put_setting(
        "tools.catalog",
        Scope.ORG,
        str(other),
        items=[
            {
                "id": "text",
                "label": "Studio Pad",
                "enabled": True,
                "plans": ["GROWTH"],
                "limits": [],
            }
        ],
    )
    o = {
        t["id"]: t["label"]
        for t in (await client.get(URL, headers=auth(other, ou))).json()["tools"]
    }
    assert o["text"] == "Studio Pad"
