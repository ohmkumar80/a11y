# ruff: noqa: F811  (fixtures imported from test_project_pages are redefined as test arguments)
"""Slice C (ADR 0032): choosing pages, the cost preview, and auditing exactly the chosen pages with one credit per page audited.

The credit rules are the risky part, so they are tested against the real scanner and the real ledger: a credit is kept for each page
that got a result and returned for every other page, however the audit ended."""

import asyncio
import uuid

from a11y_core import billing
from a11y_core.db import tenant_session
from a11y_core.scan_jobs import sweep_orphaned_reservations, sweep_stuck_scans
from a11y_web_audit import scanner as scanner_mod
from a11y_web_audit.scanner import ScanOptions
from a11y_web_audit.tasks import run_scan

from .conftest import make_org, sql
from .test_billing import auth
from .test_project_pages import (  # noqa: F401  (fixtures)
    PORTS,
    dev,
    high_ports,
    html,
    project_for,
    site,
    verify_host,
)
from .test_projects import add_user
from .test_settings import _clean  # noqa: F401

FAST = ScanOptions(
    page_timeout_s=20, settle_ms=100, politeness_delay_ms=0, ports=PORTS, reveal_max_ms=0
)


async def used(org):
    r = await sql(
        "SELECT used FROM usage_ledger WHERE organization_id=$1 AND feature_key='urls_monthly'", org
    )
    return r[0]["used"] if r else 0


async def add_pages(client, h, pid, site, paths):
    r = await client.post(
        f"/projects/{pid}/pages", json={"urls": [site.base + p for p in paths]}, headers=h
    )
    assert r.json()["added"] == len(paths), r.text
    listing = (await client.get(f"/projects/{pid}/pages?limit=200", headers=h)).json()["pages"]
    return {p["url"].removeprefix(site.base): p["id"] for p in listing}


async def start(client, h, pid, ids, **kw):
    return await client.post(f"/projects/{pid}/audits", json={"page_ids": ids, **kw}, headers=h)


async def run(org, scan_id):
    return await run_scan(org, uuid.UUID(scan_id), opts_override=FAST)


async def detail(client, h, scan_id):
    return (await client.get(f"/scans/{scan_id}", headers=h)).json()


async def reservation(org, scan_id):
    """(status, credits kept). A reservation settled in part records what was earned in `charged`; its `amount` never changes."""
    r = await sql(
        "SELECT status, amount, charged FROM usage_reservations WHERE organization_id=$1 AND job_id=$2",
        org,
        str(scan_id),
    )
    if not r:
        return None
    return r[0]["status"], (r[0]["charged"] if r[0]["charged"] is not None else r[0]["amount"])


# --- one credit per page audited ------------------------------------------------------------------------------------------------
async def test_one_credit_per_page_audited_and_the_rest_come_back(client, site):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await project_for(org, site)
    ids = await add_pages(client, h, pid, site, ["/a", "/b", "/c", "/nope"])  # /nope answers 404
    r = await start(client, h, pid, list(ids.values()))
    assert r.status_code == 202, r.text
    sid = r.json()["id"]
    assert (
        r.json()["credits_reserved"] == 4 and await used(org) == 4
    )  # reserved up front, in one step
    assert await run(org, sid) == "SUCCEEDED"
    assert await used(org) == 3  # the page that could not be audited was returned
    assert await reservation(org, sid) == ("COMMITTED", 3)
    d = await detail(client, h, sid)
    assert d["mode"] == "pages" and d["credits_charged"] == 3 and d["project_id"] == str(pid)
    states = {x["url"].removeprefix(site.base): x["state"] for x in d["selected"]}
    assert states == {"/a": "done", "/b": "done", "/c": "done", "/nope": "failed"}
    assert next(x for x in d["selected"] if x["url"].endswith("/nope"))["error_code"] == "http_404"
    assert {p["url"].removeprefix(site.base) for p in d["pages"]} == {
        "/a",
        "/b",
        "/c",
        "/nope",
    }  # exactly the chosen pages, no links followed


async def test_only_the_chosen_pages_are_visited(client, site):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await project_for(org, site)
    site.routes["/"] = (200, html("Home", ["/a", "/b", "/c"]))
    ids = await add_pages(client, h, pid, site, ["/"])
    sid = (await start(client, h, pid, [ids["/"]])).json()["id"]
    await run(org, sid)
    d = await detail(client, h, sid)
    assert [p["url"].removeprefix(site.base) for p in d["pages"]] == [
        "/"
    ]  # its links were not followed
    assert await used(org) == 1


async def test_an_audit_where_nothing_could_be_audited_costs_nothing(client, site):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await project_for(org, site)
    ids = await add_pages(client, h, pid, site, ["/x1", "/x2"])  # both 404
    sid = (await start(client, h, pid, list(ids.values()))).json()["id"]
    assert await run(org, sid) == "FAILED"
    assert await used(org) == 0 and await reservation(org, sid) == ("RELEASED", 2)
    d = await detail(client, h, sid)
    assert (
        d["status"] == "FAILED"
        and "No credits were used" in d["error_detail"]
        and d["credits_charged"] == 0
    )


async def test_a_page_the_platform_could_not_audit_is_returned(client, site, monkeypatch):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await project_for(org, site)
    ids = await add_pages(client, h, pid, site, ["/a", "/b"])
    real = scanner_mod.scan_page

    async def flaky(browser, url, opts, guard=None):
        if url.endswith("/b"):
            r = scanner_mod.PageResult(
                url=url,
                status="FAILED",
                error_code="engines_failed",
                error_detail="The accessibility engines could not run on this page.",
            )
            return r
        return await real(browser, url, opts, guard)

    monkeypatch.setattr(scanner_mod, "scan_page", flaky)
    sid = (await start(client, h, pid, list(ids.values()))).json()["id"]
    assert await run(org, sid) == "SUCCEEDED"
    assert await used(org) == 1 and await reservation(org, sid) == ("COMMITTED", 1)
    states = {
        x["url"].removeprefix(site.base): x["state"]
        for x in (await detail(client, h, sid))["selected"]
    }
    assert states == {"/a": "done", "/b": "failed"}


async def test_a_worker_crash_keeps_credits_only_for_pages_that_got_a_result(
    client, site, monkeypatch
):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await project_for(org, site)
    ids = await add_pages(client, h, pid, site, ["/a", "/b", "/c", "/d"])
    real = scanner_mod.scan_page

    async def crash_on_c(browser, url, opts, guard=None):
        if url.endswith("/c"):
            raise RuntimeError("the browser died")
        return await real(browser, url, opts, guard)

    monkeypatch.setattr(scanner_mod, "scan_page", crash_on_c)
    sid = (await start(client, h, pid, list(ids.values()))).json()["id"]
    assert await run(org, sid) == "FAILED"
    assert await used(org) == 2 and await reservation(org, sid) == (
        "COMMITTED",
        2,
    )  # /a and /b were audited
    d = await detail(client, h, sid)
    assert d["status"] == "FAILED" and d["credits_charged"] == 2
    assert sorted(x["state"] for x in d["selected"]) == [
        "done",
        "done",
        "not_reached",
        "not_reached",
    ]


async def test_the_stuck_scan_sweeper_settles_an_audit_page_by_page():
    org, admin, _ = await make_org()
    pid = uuid.uuid4()
    await sql(
        "INSERT INTO projects (id, organization_id, name, slug) VALUES ($1,$2,'P','p')", pid, org
    )
    sid = uuid.uuid4()
    async with tenant_session(org) as db:
        await billing.reserve(db, org, "urls_monthly", str(sid), 5)
    await sql(
        "INSERT INTO scan_jobs (id, organization_id, start_url, mode, max_pages, standards, project_id, status, started_at, heartbeat_at) "
        "VALUES ($1,$2,'https://e.com/a','pages',5,ARRAY['WCAG_2_2_AA'],$3,'RUNNING', now() - interval '1 hour', now() - interval '1 hour')",
        sid, org, pid,
    )  # fmt: skip
    for i in range(2):
        await sql(
            "INSERT INTO scan_pages (id, organization_id, scan_id, url, status) VALUES (gen_random_uuid(), $1, $2, $3, 'OK')",
            org, sid, f"https://e.com/{i}",
        )  # fmt: skip
    assert await used(org) == 5
    assert await sweep_stuck_scans() >= 1
    assert await used(org) == 2 and await reservation(org, sid) == ("COMMITTED", 2)


async def test_the_orphan_sweeper_settles_a_finished_audit_page_by_page():
    org, admin, _ = await make_org()
    pid = uuid.uuid4()
    await sql(
        "INSERT INTO projects (id, organization_id, name, slug) VALUES ($1,$2,'P','p')", pid, org
    )
    sid = uuid.uuid4()
    async with tenant_session(org) as db:
        await billing.reserve(db, org, "urls_monthly", str(sid), 4)
    await sql(
        "INSERT INTO scan_jobs (id, organization_id, start_url, mode, max_pages, standards, project_id, status, finished_at) "
        "VALUES ($1,$2,'https://e.com/a','pages',4,ARRAY['WCAG_2_2_AA'],$3,'SUCCEEDED', now())",
        sid, org, pid,
    )  # fmt: skip
    await sql(
        "INSERT INTO scan_pages (id, organization_id, scan_id, url, status) VALUES (gen_random_uuid(), $1, $2, 'https://e.com/a', 'OK')",
        org,
        sid,
    )
    await sql(
        "UPDATE usage_reservations SET created_at = now() - interval '3 hours' WHERE job_id=$1",
        str(sid),
    )
    await sweep_orphaned_reservations()
    assert await used(org) == 1 and await reservation(org, sid) == ("COMMITTED", 1)


# --- the preview, and what is allowed --------------------------------------------------------------------------------------------
async def test_the_preview_shows_pages_credits_and_the_balance_before_anything_is_reserved(
    client, site
):
    org, admin, _ = await make_org(plan="TRIAL", trial_days=5)  # 10 audit credits a month
    h = auth(org, admin)
    pid = await project_for(org, site)
    ids = await add_pages(client, h, pid, site, ["/a", "/b", "/c"])
    r = (
        await client.post(
            f"/projects/{pid}/audits/preview", json={"page_ids": list(ids.values())}, headers=h
        )
    ).json()
    assert r["pages"] == 3 and r["credits"] == 3 and r["can_start"] and r["problems"] == []
    assert r["balance"] == {"unlimited": False, "limit": 10, "used": 0, "left": 10, "left_after": 7}
    assert "returned" in r["note"] and r["standards"] == ["WCAG_2_2_AA"]
    assert await used(org) == 0  # a preview reserves nothing
    await sql(
        "INSERT INTO usage_ledger (organization_id, feature_key, period_start, used) VALUES ($1,'urls_monthly',$2,8) ON CONFLICT (organization_id, feature_key, period_start) DO UPDATE SET used=8",
        org,
        billing.period_start(),
    )
    r = (
        await client.post(
            f"/projects/{pid}/audits/preview", json={"page_ids": list(ids.values())}, headers=h
        )
    ).json()
    assert (
        not r["can_start"]
        and r["problems"][0]["code"] == "not_enough_credits"
        and "2 left" in r["problems"][0]["detail"]
    )
    jobs = (await sql("SELECT count(*) n FROM scan_jobs WHERE organization_id=$1", org))[0]["n"]
    over = await start(client, h, pid, list(ids.values()))
    assert over.status_code == 402 and over.json()["code"] == "quota_exceeded"
    assert (await sql("SELECT count(*) n FROM scan_jobs WHERE organization_id=$1", org))[0][
        "n"
    ] == jobs  # nothing was created
    assert await used(org) == 8


async def test_two_audits_started_together_cannot_both_take_the_last_credits(client, site):
    org, admin, _ = await make_org(plan="TRIAL", trial_days=5)  # 10 credits
    h = auth(org, admin)
    pid = await project_for(org, site)
    await verify_host(org)  # more than 5 pages at once needs a verified site
    paths = [f"/p{i}" for i in range(6)]
    ids = await add_pages(client, h, pid, site, paths)
    a, b = list(ids.values())[:6], list(ids.values())[:6]
    r1, r2 = await asyncio.gather(start(client, h, pid, a), start(client, h, pid, b))
    assert sorted([r1.status_code, r2.status_code]) == [202, 402]
    assert await used(org) == 6


async def test_pages_that_cannot_be_audited_are_skipped_and_not_charged(client, site):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await project_for(org, site)
    ids = await add_pages(client, h, pid, site, ["/a", "/b", "/c"])
    await sql(
        "UPDATE project_pages SET excluded=true, excluded_by='manual' WHERE id=$1",
        uuid.UUID(ids["/b"]),
    )
    await sql(
        "UPDATE project_pages SET http_status=404, error_code='http_404' WHERE id=$1",
        uuid.UUID(ids["/c"]),
    )
    r = (
        await client.post(
            f"/projects/{pid}/audits/preview",
            json={"page_ids": list(ids.values()) + [str(uuid.uuid4())]},
            headers=h,
        )
    ).json()
    assert r["pages"] == 1 and r["skipped_count"] == 3
    assert {s["reason"] for s in r["skipped"]} >= {
        "It is excluded.",
        "It could not be read when it was last visited.",
        "That page is not in this project.",
    }
    sid = (await start(client, h, pid, list(ids.values()))).json()
    assert sid["pages"] == 1 and await used(org) == 1
    none = await start(client, h, pid, [ids["/b"]])
    assert none.status_code == 422 and none.json()["code"] == "no_pages"


async def test_limits_per_audit_and_the_verified_site_rule(client, site):
    org, admin, _ = await make_org(
        plan="TRIAL", trial_days=5
    )  # pages_per_scan = 25; unverified sites: 5 pages
    h = auth(org, admin)
    pid = await project_for(org, site)
    ids = await add_pages(client, h, pid, site, [f"/q{i}" for i in range(7)])
    r = await start(client, h, pid, list(ids.values()))
    assert (
        r.status_code == 403
        and r.json()["code"] == "domain_not_verified"
        and r.json()["host"] == "127.0.0.1"
    )
    assert await used(org) == 0
    await verify_host(org)
    await sql(
        "UPDATE plan_entitlements SET limit_value=6 WHERE plan_id='TRIAL' AND feature_key='pages_per_scan'"
    )
    try:
        r = await start(client, h, pid, list(ids.values()))
        assert (
            r.status_code == 422
            and r.json()["code"] == "too_many_pages"
            and "6 pages" in r.json()["detail"]
        )
        assert (await start(client, h, pid, list(ids.values())[:6])).status_code == 202
    finally:
        await sql(
            "UPDATE plan_entitlements SET limit_value=25 WHERE plan_id='TRIAL' AND feature_key='pages_per_scan'"
        )


# --- choosing -------------------------------------------------------------------------------------------------------------------------
async def crawled(client, org, h, site):
    from .test_project_pages import crawl

    site.routes["/blog/x"] = (200, html("Post X"))
    site.routes["/blog/y"] = (200, html("Post Y"))
    site.routes["/"] = (200, html("Home", ["/a", "/b", "/c", "/blog/x", "/blog/y", "/gone"]))
    pid = await project_for(org, site)
    await crawl(client, org, h, pid)
    return pid


async def test_select_all_matching_and_one_page_per_template(client, site):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await crawled(client, org, h, site)
    allm = (await client.get(f"/projects/{pid}/pages/select", headers=h)).json()
    assert (
        allm["matching"] == 6 and allm["not_auditable"] == 1
    )  # the page that is gone (404) cannot be chosen
    blog = (await client.get(f"/projects/{pid}/pages/select?section=blog", headers=h)).json()
    assert blog["count"] == 2
    q = (await client.get(f"/projects/{pid}/pages/select?q=post", headers=h)).json()
    assert q["count"] == 2
    one = (
        await client.get(f"/projects/{pid}/pages/select?one_per_template=true", headers=h)
    ).json()
    listing = {
        p["id"]: p
        for p in (await client.get(f"/projects/{pid}/pages?limit=200", headers=h)).json()["pages"]
    }
    keys = [listing[i]["template_key"] for i in one["ids"]]
    assert len(keys) == len(set(keys)) == 2  # the article layout and the table layout
    # The page nearest the home page stands for its template.
    assert listing[one["ids"][0]]["depth"] is not None
    assert one["count"] < allm["count"]
    tpl = [listing[i]["template_key"] for i in allm["ids"]]
    assert len(set(tpl)) == len(one["ids"])


async def test_viewers_cannot_choose_or_audit_and_hidden_projects_do_not_exist(client, site):
    org, admin, _ = await make_org()
    viewer, viewer_h = await add_user(org)
    outsider, outsider_h = await add_user(org)
    pid = await project_for(org, site)
    hidden = await project_for(org, site, "members", [(viewer, "viewer")], name="Hidden")
    ids = await add_pages(client, auth(org, admin), pid, site, ["/a"])
    body = {"page_ids": list(ids.values())}
    for path in ("audits", "audits/preview"):
        assert (
            await client.post(f"/projects/{pid}/{path}", json=body, headers=viewer_h)
        ).status_code == 403
    assert (await client.get(f"/projects/{pid}/pages/select", headers=viewer_h)).status_code == 403
    for path in ("audits", "audits/preview"):
        assert (
            await client.post(f"/projects/{hidden}/{path}", json=body, headers=outsider_h)
        ).status_code == 404
    assert (
        await client.get(f"/projects/{hidden}/pages/select", headers=outsider_h)
    ).status_code == 404
    assert await used(org) == 0


# --- re-running failed pages ---------------------------------------------------------------------------------------------------------
async def test_failed_pages_can_be_re_run_alone_and_are_charged_when_they_succeed(client, site):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await project_for(org, site)
    ids = await add_pages(client, h, pid, site, ["/a", "/later"])  # /later does not exist yet
    first = (await start(client, h, pid, list(ids.values()))).json()["id"]
    await run(org, first)
    assert await used(org) == 1
    fp = (await client.get(f"/scans/{first}/failed-pages", headers=h)).json()
    assert fp["pages"] == 1 and fp["credits"] == 1 and fp["page_list"][0]["url"].endswith("/later")
    site.routes["/later"] = (200, html("Later"))
    r = await client.post(f"/scans/{first}/rerun", headers=h)
    assert r.status_code == 202, r.text
    second = r.json()["id"]
    assert await used(org) == 2  # reserved, not yet earned
    assert await run(org, second) == "SUCCEEDED"
    assert await used(org) == 2 and await reservation(org, second) == ("COMMITTED", 1)
    d = await detail(client, h, second)
    assert d["parent_scan_id"] == first and [
        x["url"].removeprefix(site.base) for x in d["selected"]
    ] == ["/later"]
    assert (await client.post(f"/scans/{second}/rerun", headers=h)).json()[
        "code"
    ] == "nothing_to_rerun"
    assert (await client.get(f"/scans/{first}", headers=h)).json()[
        "credits_charged"
    ] == 1  # the first audit is unchanged


async def test_a_running_audit_cannot_be_re_run_and_other_scans_cannot_either(client, site):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await project_for(org, site)
    ids = await add_pages(client, h, pid, site, ["/a"])
    sid = (await start(client, h, pid, list(ids.values()))).json()["id"]
    r = await client.post(f"/scans/{sid}/rerun", headers=h)
    assert r.status_code == 409 and r.json()["code"] == "scan_running"
    single = uuid.uuid4()
    await sql(
        "INSERT INTO scan_jobs (id, organization_id, start_url, standards, status, project_id) VALUES ($1,$2,'https://e.com/',ARRAY['WCAG_2_2_AA'],'SUCCEEDED',$3)",
        single,
        org,
        pid,
    )
    assert (await client.post(f"/scans/{single}/rerun", headers=h)).json()[
        "code"
    ] == "not_a_pages_audit"


async def test_the_audit_start_is_audited_and_the_person_is_told_when_it_finishes(
    client, site, monkeypatch
):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await project_for(org, site, name="Main site")
    ids = await add_pages(client, h, pid, site, ["/a", "/b"])
    sent = []
    from a11y_core import notify

    async def fake_emit(event, **kw):
        sent.append((event, kw["variables"]))

    monkeypatch.setattr(notify, "emit", fake_emit)
    sid = (await start(client, h, pid, list(ids.values()))).json()["id"]
    await run(org, sid)
    ev = (await client.get(f"/projects/{pid}/activity", headers=h)).json()["events"]
    assert "project.audit_started" in [e["action"] for e in ev]
    assert [e for e, _ in sent] == ["scan.completed"] and sent[0][1][
        "url"
    ] == "2 pages of Main site"
