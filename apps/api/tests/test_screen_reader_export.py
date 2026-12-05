# ruff: noqa: F811
"""The screen reader log that testers download (ADR 0037): plain text and JSON, labelled as a simulation, private to the organisation."""

import json
import uuid
from types import SimpleNamespace

import pytest
from a11y_core import sr_export
from a11y_web_audit import tasks

from .conftest import make_org, sql
from .test_billing import auth
from .test_scans_api import dev, high_ports, site  # noqa: F401  (fixtures)
from .test_screen_reader_api import audited


@pytest.fixture(autouse=True)
async def _no_real_ai(monkeypatch):
    async def nothing(*a, **k):
        return None

    monkeypatch.setattr(tasks, "_check_readings", nothing)


def anomaly(**kw):
    base = dict(
        type="unnamed_control", severity="serious", sc=["4.1.2"], xpath="/html[1]/body[1]/button[1]",
        message="A button is spoken with no name.", spoken=["heading, Shop", "button"], shown=None, step_index=1,
        ai_status="pending", ai_verdict=None, ai_confidence=None, ai_reason=None, ai_suggestion=None,
        ai_unavailable_reason=None, review_status="none", review_note=None,
    )  # fmt: skip
    base.update(kw)
    return SimpleNamespace(**base)


def test_the_log_says_how_each_problem_was_settled_and_that_it_is_a_simulation():
    pages = [
        {
            "url": "https://www.example.com/", "status": "OK", "step_count": 3, "truncated": True, "reason": "max_steps",
            "reader": "virtual-screen-reader 0.33.0",
            "steps": [{"i": 0, "phrase": "main"}, {"i": 1, "phrase": "button"}, {"i": 2, "phrase": "end of main"}],
            "anomalies": [
                anomaly(),
                anomaly(ai_status="checked", ai_verdict="confirmed", ai_confidence=0.9, ai_reason="Heard only button.", ai_suggestion="Search"),
                anomaly(review_status="dismissed", review_note="Decorative"),
                anomaly(ai_status="unavailable", ai_unavailable_reason="blocked_by_data_policy"),
            ],
        },
        {"url": "https://www.example.com/x", "status": "FAILED", "error_code": "capture_failed", "steps": [], "anomalies": []},
    ]  # fmt: skip
    head = {
        "id": "abc",
        "url": "https://www.example.com/",
        "created_at": "2026-12-05T00:00:00+00:00",
    }
    t = sr_export.to_text(head, pages, more_pages=2)
    assert (
        "automated screen reader simulation" in t
        and "not a test with NVDA, JAWS, VoiceOver or TalkBack" in t
    )
    assert "(and 2 more that are not included)" in t and "stopped early (max_steps)" in t
    assert "    2  button" in t and "    3  end of main" in t
    assert (
        "[TO REVIEW] serious: A control or image is spoken with no name at step 2 (WCAG 4.1.2)" in t
    )
    assert (
        "[PROBLEM]" in t
        and "The AI check says a problem (90% sure): Heard only button." in t
        and "Suggested: Search" in t
    )
    assert "[DISMISSED]" in t and 'A person dismissed it: "Decorative"' in t
    assert (
        "Not checked by the AI: the organisation's data policy does not allow AI on page content"
        in t
    )
    assert "No reading was made of this page (capture_failed)" in t
    j = json.loads(sr_export.to_json(head, pages, more_pages=2))
    assert j["label"] == "automated screen reader simulation" and j["pages_not_included"] == 2
    assert [p["outcome"] for p in j["pages"][0]["problems"]] == [
        "needs_review",
        "finding",
        "dismissed",
        "needs_review",
    ]
    assert j["pages"][0]["steps"][1] == {"n": 2, "kind": None, "phrase": "button"}
    assert "accessibility_tree" not in j["pages"][0]


def test_text_from_the_page_cannot_forge_lines_or_hide_in_the_log():
    evil = "ok\x00\x07\x1b[31m fake"
    pages = [
        {"url": "https://x.test/", "status": "OK", "steps": [{"i": 0, "phrase": evil}], "step_count": 1,
         "anomalies": [anomaly(message=evil, spoken=[evil], shown=evil)]},
    ]  # fmt: skip
    t = sr_export.to_text({"id": "a", "url": "https://x.test/", "created_at": "t"}, pages)
    assert not any(ord(c) < 32 and c not in "\n" for c in t)
    assert "ok" in t and "fake" in t


async def test_a_tester_can_download_the_log_as_text_and_as_json(client, site, dev):
    org, user, sid, pid, h = await audited(client, site, "sr-bad.html")
    r = await client.get(f"/scans/{sid}/readings/export", headers=h)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    assert f'filename="screen-reader-log-{str(sid)[:8]}.txt"' in r.headers["content-disposition"]
    assert (
        r.headers["x-content-type-options"] == "nosniff"
        and "no-store" in r.headers["cache-control"]
    )
    t = r.text
    assert "automated screen reader simulation" in t and f"{site}/sr-bad.html" in t
    assert "heading, Shop, level 1" in t or "heading, Shop" in t
    assert (
        "[TO REVIEW]" in t and "A control or image is spoken with no name" in t
    )  # nothing has asked the AI yet
    assert "The spoken order differs from the visual order" in t

    j = (await client.get(f"/scans/{sid}/readings/export?format=json", headers=h)).json()
    assert j["tier"] == 1 and j["pages"][0]["steps_total"] == len(j["pages"][0]["steps"]) > 10
    assert {"unnamed_control", "order_mismatch"} <= {a["type"] for a in j["pages"][0]["problems"]}
    assert "accessibility_tree" not in j["pages"][0]
    full = (
        await client.get(f"/scans/{sid}/readings/export?format=json&tree=true", headers=h)
    ).json()
    assert 'heading "Shop"' in full["pages"][0]["accessibility_tree"]

    one = await client.get(f"/scans/{sid}/readings/export?page_id={pid}", headers=h)
    assert one.status_code == 200
    assert (
        await client.get(f"/scans/{sid}/readings/export?page_id={uuid.uuid4()}", headers=h)
    ).status_code == 404
    assert (
        await client.get(f"/scans/{sid}/readings/export?format=pdf", headers=h)
    ).status_code == 422
    rows = await sql(
        "SELECT detail FROM audit_log WHERE action='screen_reader.log_downloaded' AND organization_id=$1",
        org,
    )
    assert len(rows) >= 3


async def test_the_log_is_private_and_the_anomaly_list_carries_titles(client, site, dev):
    org, user, sid, pid, h = await audited(client, site, "sr-bad.html")
    org2, user2, _ = await make_org(plan="GROWTH")
    h2 = auth(org2, user2)
    assert (await client.get(f"/scans/{sid}/readings/export", headers=h2)).status_code == 404
    assert (await client.get(f"/scans/{sid}/readings/export")).status_code == 401
    got = (await client.get(f"/scans/{sid}/anomalies", headers=h)).json()["anomalies"]
    assert all(a["title"] for a in got) and "A control or image is spoken with no name" in {
        a["title"] for a in got
    }
