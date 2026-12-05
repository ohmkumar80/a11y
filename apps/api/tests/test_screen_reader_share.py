# ruff: noqa: F811
"""The screen reader audit on a shared link (ADR 0037, ADR 0034): confirmed problems only, labelled as a simulation, and nothing taken from the pages."""

import json
import uuid

from a11y_core import flags

from .conftest import make_org, sql
from .test_billing import auth
from .test_project_issues import BTN, IMG, A, B, audit
from .test_project_share import make_link
from .test_projects import add_project

SECRET = "PRIVATE-PAGE-TEXT-DO-NOT-SHOW"
LABEL = "automated screen reader simulation"


async def add_reading(org, scan, page_url, anomalies, *, status="OK"):
    """One page's reading and its anomalies, written straight to the tables (the capture itself is tested elsewhere)."""
    page = (await sql("SELECT id FROM scan_pages WHERE scan_id=$1 AND url=$2", scan, page_url))[0][
        "id"
    ]
    rid = uuid.uuid4()
    await sql(
        "INSERT INTO page_readings (id, organization_id, scan_id, page_id, status, tier, label, truncated) VALUES ($1,$2,$3,$4,$5,1,$6,false)",
        rid, org, scan, page, status, LABEL,
    )  # fmt: skip
    for i, a in enumerate(anomalies):
        await sql(
            "INSERT INTO reading_anomalies (id, organization_id, scan_id, page_id, reading_id, key, type, severity, sc, xpath, message, spoken, shown, "
            "ai_status, ai_verdict, ai_confidence, ai_reason, review_status, review_note) "
            "VALUES (gen_random_uuid(),$1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11::jsonb,$12,$13,$14,$15,$16,$17,$18)",
            org, scan, page, rid, f"k{i}", a["type"], a.get("severity", "serious"), a.get("sc", ["4.1.2"]),
            a.get("xpath", "/html[1]/body[1]/button[1]"), a.get("message", f"A button is spoken with no name. {SECRET}"),
            json.dumps(a.get("spoken", [SECRET])), a.get("shown"),
            a.get("ai_status", "pending"), a.get("ai_verdict"), a.get("ai_confidence"), a.get("ai_reason", SECRET if a.get("ai_status") == "checked" else None),
            a.get("review_status", "none"), a.get("review_note"),
        )  # fmt: skip


CONFIRMED = {
    "type": "unnamed_control",
    "ai_status": "checked",
    "ai_verdict": "confirmed",
    "ai_confidence": 0.9,
}


async def shared(client, org, h, pid):
    token = (await make_link(client, h, pid))["token"]
    r = await client.get(f"/share/{token}")
    assert r.status_code == 200, r.text
    return r


async def test_a_shared_link_lists_confirmed_screen_reader_problems_and_nothing_from_the_pages(
    client,
):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await add_project(org, "Main site", host="example.com")
    scan = await audit(org, pid, {A: [IMG, BTN], B: [IMG]}, days_ago=1)
    # The same suspect on both pages is one place on two pages. A second kind was confirmed by a person.
    await add_reading(org, scan, A, [
        CONFIRMED,
        {"type": "generic_name", "severity": "minor", "sc": ["2.4.4"]},  # nobody has settled it: not shown
        {"type": "name_mismatch", "severity": "moderate", "sc": ["2.5.3"], "xpath": "/html[1]/body[1]/a[1]", "review_status": "confirmed", "review_note": SECRET},
    ])  # fmt: skip
    await add_reading(org, scan, B, [
        CONFIRMED,
        {"type": "order_mismatch", "sc": ["1.3.2", "2.4.3"], "review_status": "dismissed"},
    ])  # fmt: skip
    r = await shared(client, org, h, pid)
    sr = r.json()["screen_reader"]
    assert sr["label"] == LABEL and sr["problems"] == 2
    assert sr["pages_read"] == 2 and sr["pages_failed"] == 0
    kinds = {k["title"]: k for k in sr["by_kind"]}
    assert set(kinds) == {
        "A control or image is spoken with no name",
        "The spoken name does not contain the label that is shown",
    }
    nameless = kinds["A control or image is spoken with no name"]
    assert nameless["places"] == 1 and nameless["pages"] == 2 and nameless["severity"] == "serious"
    assert nameless["criteria"] == ["WCAG 4.1.2"] and sorted(nameless["page_urls"]) == [A, B]
    assert [k["severity"] for k in sr["by_kind"]] == ["serious", "moderate"]  # worst first
    assert "not a test with NVDA, JAWS, VoiceOver or TalkBack" in sr["note"]
    # Nothing from the pages or from the team, and nothing still waiting for a person.
    raw = json.dumps(sr)
    assert SECRET not in raw and "to_review" not in raw and "generic" not in raw.lower()
    assert SECRET not in r.text


async def test_a_page_that_could_not_be_read_is_counted_and_a_project_without_readings_shows_nothing(
    client,
):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await add_project(org, "Main site", host="example.com")
    scan = await audit(org, pid, {A: [IMG], B: [IMG]}, days_ago=1)
    assert (await shared(client, org, h, pid)).json()["screen_reader"] is None
    await add_reading(org, scan, A, [CONFIRMED])
    await add_reading(org, scan, B, [], status="FAILED")
    sr = (await shared(client, org, h, pid)).json()["screen_reader"]
    assert sr["pages_read"] == 1 and sr["pages_failed"] == 1 and sr["problems"] == 1


async def test_the_screen_reader_block_follows_the_feature_flag(client, monkeypatch):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await add_project(org, "Main site", host="example.com")
    scan = await audit(org, pid, {A: [IMG]}, days_ago=1)
    await add_reading(org, scan, A, [CONFIRMED])
    token = (await make_link(client, h, pid))["token"]
    assert (await client.get(f"/share/{token}")).json()["screen_reader"]["problems"] == 1
    real = flags.enabled

    async def without_screen_reader(name, **kw):
        return False if name == "screen_reader_audit" else await real(name, **kw)

    monkeypatch.setattr(flags, "enabled", without_screen_reader)
    body = (await client.get(f"/share/{token}")).json()
    assert body["screen_reader"] is None and body["issues"]  # the rest of the page is unchanged
