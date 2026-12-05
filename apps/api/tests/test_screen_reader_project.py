# ruff: noqa: F811
"""The screen reader audit on a project's overview and in its list of audits (ADR 0037): the same counts as the report, and nothing from the pages."""

import json

from a11y_core import flags

from .conftest import make_org
from .test_billing import auth
from .test_project_issues import IMG, A, B, audit
from .test_projects import add_project
from .test_screen_reader_share import CONFIRMED, SECRET, add_reading

TO_REVIEW = {"type": "generic_name", "severity": "minor", "sc": ["2.4.4"]}
DISMISSED = {"type": "order_mismatch", "sc": ["1.3.2"], "review_status": "dismissed"}


async def test_the_overview_shows_the_screen_reader_results_of_the_last_audit(client):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await add_project(org, "Main site", host="example.com")
    assert (await client.get(f"/projects/{pid}/overview", headers=h)).json()[
        "screen_reader"
    ] is None  # no audit yet
    scan = await audit(org, pid, {A: [IMG], B: [IMG]}, days_ago=1)
    assert (await client.get(f"/projects/{pid}/overview", headers=h)).json()[
        "screen_reader"
    ] is None  # an audit that ran without a reading
    await add_reading(org, scan, A, [CONFIRMED, TO_REVIEW])
    await add_reading(org, scan, B, [CONFIRMED, DISMISSED], status="OK")
    r = await client.get(f"/projects/{pid}/overview", headers=h)
    sr = r.json()["screen_reader"]
    assert sr["audit_id"] == str(scan) and sr["label"] == "automated screen reader simulation"
    assert sr["counts"] == {
        "problems": 1,
        "to_review": 1,
        "dismissed": 1,
    }  # the same suspect on two pages is one place
    assert sr["pages_read"] == 2 and sr["pages_failed"] == 0
    assert [(k["title"], k["places"], k["pages"]) for k in sr["by_kind"]] == [
        ("A control or image is spoken with no name", 1, 2)
    ]
    assert SECRET not in r.text and "page_urls" not in json.dumps(sr)


async def test_each_audit_in_the_list_carries_its_own_screen_reader_counts(client):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await add_project(org, "Main site", host="example.com")
    old = await audit(org, pid, {A: [IMG]}, days_ago=5)
    new = await audit(org, pid, {A: [IMG], B: [IMG]}, days_ago=1)
    bare = await audit(org, pid, {A: [IMG]}, days_ago=3)  # ran without a reading
    await add_reading(org, old, A, [CONFIRMED, TO_REVIEW])
    await add_reading(org, new, A, [CONFIRMED])
    await add_reading(org, new, B, [], status="FAILED")
    scans = (await client.get(f"/projects/{pid}/audits", headers=h)).json()["scans"]
    by_id = {s["id"]: s["screen_reader"] for s in scans}
    assert by_id[str(new)] == {"problems": 1, "to_review": 0, "pages_failed": 1}
    assert by_id[str(old)] == {"problems": 1, "to_review": 1, "pages_failed": 0}
    assert by_id[str(bare)] is None


async def test_the_project_screens_leave_the_screen_reader_out_when_the_feature_is_off(
    client, monkeypatch
):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await add_project(org, "Main site", host="example.com")
    scan = await audit(org, pid, {A: [IMG]}, days_ago=1)
    await add_reading(org, scan, A, [CONFIRMED])
    real = flags.enabled

    async def off(name, **kw):
        return False if name == "screen_reader_audit" else await real(name, **kw)

    monkeypatch.setattr(flags, "enabled", off)
    ov = await client.get(f"/projects/{pid}/overview", headers=h)
    audits = await client.get(f"/projects/{pid}/audits", headers=h)
    assert ov.status_code == 200 and ov.json()["screen_reader"] is None
    assert audits.status_code == 200 and audits.json()["scans"][0]["screen_reader"] is None
