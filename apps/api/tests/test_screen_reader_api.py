# ruff: noqa: F811
"""Screen reader readings through a real audit: saved with the page, served privately, and switched on only when the setting, the flag and the plan allow it."""

import uuid

import pytest
from a11y_core.config import Scope, get_config
from a11y_core.config.definitions import ScanEngines
from a11y_web_audit.scanner import ScanOptions, scan_site
from a11y_web_audit.tasks import _screen_reader_on, run_scan

from .conftest import make_org, sql
from .test_billing import auth
from .test_scans_api import PORTS, _cfg_reset, create, dev, high_ports, site  # noqa: F401  (fixtures)

READ = ScanOptions(
    page_timeout_s=20,
    settle_ms=100,
    politeness_delay_ms=0,
    reveal_max_ms=0,
    ports=PORTS,
    screenshot=True,
    screen_reader=True,
)


@pytest.fixture(autouse=True)
async def _no_real_ai(monkeypatch):
    """These tests are about saving and serving the reading. The AI step has its own tests with a stub; here it must never reach a real model,
    whatever the machine running the tests has configured."""
    from a11y_web_audit import tasks

    async def nothing(*a, **k):
        return None

    monkeypatch.setattr(tasks, "_check_readings", nothing)


@pytest.fixture(autouse=True)
async def _clean_settings():
    async def wipe():
        await sql("DELETE FROM setting_versions WHERE comment LIKE 'test-%'")
        r = get_config()._r()
        for k in await r.keys("cfg:*"):
            await r.delete(k)

    await wipe()
    yield
    await wipe()


async def audited(client, site, page, opts=READ):
    org, user, _ = await make_org(plan="GROWTH")
    h = auth(org, user)
    sid = uuid.UUID((await create(client, h, f"{site}/{page}")).json()["id"])
    assert await run_scan(org, sid, opts_override=opts) == "SUCCEEDED"
    pid = (await client.get(f"/scans/{sid}", headers=h)).json()["pages"][0]["id"]
    return org, user, sid, pid, h


async def test_a_reading_is_saved_with_the_page_and_served_with_its_anomalies(client, site, dev):
    org, user, sid, pid, h = await audited(client, site, "sr-bad.html")
    summary = (await client.get(f"/scans/{sid}/readings", headers=h)).json()["pages"]
    assert len(summary) == 1 and summary[0]["page_id"] == pid and summary[0]["status"] == "OK"
    assert summary[0]["tier"] == 1 and summary[0]["label"] == "automated screen reader simulation"
    assert summary[0]["anomalies"] >= 7 and summary[0]["counts"]["unnamed_control"] == 2

    r = (await client.get(f"/scans/{sid}/pages/{pid}/reading", headers=h)).json()
    assert (
        r["reader"]["name"] == "virtual-screen-reader" and r["step_count"] == len(r["steps"]) > 10
    )
    assert r["steps"][0]["phrase"] == "main" and "tree" not in r
    severities = [a["severity"] for a in r["anomalies"]]
    assert severities == sorted(severities, key=["critical", "serious", "moderate", "minor"].index)
    first = r["anomalies"][0]
    assert first["type"] == "unnamed_control" and first["sc"]
    assert (
        first["ai"]["status"] == "pending" and first["outcome"] == "needs_review"
    )  # nothing has asked the AI yet
    assert first["review"]["status"] == "none" and first["xpath"].startswith("/html[1]")

    tree = (await client.get(f"/scans/{sid}/pages/{pid}/reading?tree=true", headers=h)).json()[
        "tree"
    ]
    assert 'heading "Shop"' in tree


async def test_page_text_that_starts_with_end_of_is_text_and_real_end_markers_are_not(
    client, site, dev
):
    org, user, sid, pid, h = await audited(client, site, "sr-endof.html")
    r = (await client.get(f"/scans/{sid}/pages/{pid}/reading", headers=h)).json()
    steps = r["steps"]
    text = [s for s in steps if "end of season sale" in s["phrase"]]
    assert text and all(s["kind"] == "text" for s in text)  # page content, so it is spoken text
    ends = [s for s in steps if s["kind"] == "end"]
    assert ends and ends[-1]["phrase"] == "end of document"
    assert all(s["phrase"].startswith("end of ") for s in ends)
    assert any(s["phrase"] == "end of list" for s in ends)
    # The sentence is spoken, so it is not reported as shown but not spoken.
    assert not any(
        a["type"] == "visible_not_spoken" and "end of season" in (a["shown"] or "")
        for a in r["anomalies"]
    )


async def test_the_reading_is_private_to_the_organisation(client, site, dev):
    org, user, sid, pid, h = await audited(client, site, "sr-good.html")
    org2, user2, _ = await make_org(plan="GROWTH")
    h2 = auth(org2, user2)
    assert (await client.get(f"/scans/{sid}/pages/{pid}/reading", headers=h2)).status_code == 404
    assert (await client.get(f"/scans/{sid}/readings", headers=h2)).status_code == 404
    assert (await client.get(f"/scans/{sid}/readings")).status_code == 401
    assert (
        await client.get(f"/scans/{sid}/pages/{uuid.uuid4()}/reading", headers=h)
    ).status_code == 404


async def test_a_page_without_a_reading_says_so(client, site, dev):
    off = ScanOptions(**{**READ.__dict__, "screen_reader": False})
    org, user, sid, pid, h = await audited(client, site, "sr-good.html", opts=off)
    assert (await client.get(f"/scans/{sid}/readings", headers=h)).json() == {"pages": []}
    r = await client.get(f"/scans/{sid}/pages/{pid}/reading", headers=h)
    assert r.status_code == 404 and "No screen reader reading" in r.json()["detail"]


async def test_the_flag_switches_the_reading_endpoints_off_cleanly(client, site, dev):
    org, user, sid, pid, h = await audited(client, site, "sr-good.html")
    await get_config().save(
        "flags",
        Scope.ORG,
        str(org),
        {"screen_reader_audit": False},
        comment="test-flag",
        actor=None,
    )
    r = await client.get(f"/scans/{sid}/readings", headers=h)
    assert r.status_code == 403 and r.json()["code"] == "feature_disabled"


async def test_only_the_first_pages_of_a_scan_get_a_reading(site, dev):
    urls = [f"{site}/sr-good.html", f"{site}/sr-bad.html", f"{site}/good.html"]
    opts = ScanOptions(**{**READ.__dict__, "screen_reader_max_pages": 2})
    got = await scan_site(urls[0], max_pages=3, opts=opts, only_urls=urls)
    assert [r.reading is not None for r in got] == [True, True, False]
    assert all(r.status == "OK" for r in got)


async def test_the_reading_runs_only_when_the_setting_the_flag_and_the_plan_allow_it(dev):
    org, user, _ = await make_org(plan="TRIAL")
    on = ScanEngines()
    assert await _screen_reader_on(org, "TRIAL", on) is True  # every plan has it in the free phase
    assert await _screen_reader_on(org, "TRIAL", ScanEngines(screen_reader=False)) is False
    assert await _screen_reader_on(org, "TRIAL", ScanEngines(screen_reader_pages=0)) is False
    await get_config().save(
        "flags",
        Scope.ORG,
        str(org),
        {"screen_reader_audit": False},
        comment="test-flag",
        actor=None,
    )
    assert await _screen_reader_on(org, "TRIAL", on) is False


async def test_a_normal_audit_takes_the_reading_without_any_override(
    client, site, dev, monkeypatch
):
    """The path customers use: no options are passed in, so settings, flag and plan decide. Only the allowed ports are widened for the local server."""
    from functools import partial

    from a11y_web_audit import tasks

    monkeypatch.setattr(tasks, "ScanOptions", partial(ScanOptions, ports=PORTS, reveal_max_ms=0))
    org, user, _ = await make_org(plan="STARTER")
    h = auth(org, user)
    sid = uuid.UUID((await create(client, h, f"{site}/sr-bad.html")).json()["id"])
    assert await run_scan(org, sid) == "SUCCEEDED"
    summary = (await client.get(f"/scans/{sid}/readings", headers=h)).json()["pages"]
    assert len(summary) == 1 and summary[0]["status"] == "OK" and summary[0]["anomalies"] >= 7
