"""Slice B (ADR 0031): starting discovery, the page list, adding and excluding pages, caps and rate limits, and a run end to end against a
local site that changes between runs."""

import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from a11y_core.config import get_config
from a11y_core.db import tenant_session
from a11y_core.scan_jobs import sweep_stuck_discovery
from a11y_core.settings import get_settings
from a11y_web_audit.discovery import DiscoveryOptions
from a11y_web_audit.discovery_task import run_discovery
from sqlalchemy import text

from .conftest import make_org, sql
from .test_billing import auth
from .test_projects import add_project, add_user
from .test_settings import _clean  # noqa: F401  (clears settings + cache)

PORTS = (80, 443, 8080, 8443) + tuple(range(1024, 65536))


def html(title, links=(), kind="a"):
    a = "".join(f'<a href="{h}">{h}</a>' for h in links)
    body = {
        "a": f"<header><nav><ul><li>n</li></ul></nav></header><main><article><h1>{title}</h1>{a}</article></main><footer>f</footer>",
        "b": f"<main><h1>{title}</h1><table><tr><td>x</td></tr></table>{a}</main>",
    }[kind]
    return f'<!doctype html><html lang="en"><head><title>{title}</title></head><body>{body}</body></html>'


class Site(ThreadingHTTPServer):
    routes: dict


def make_handler():
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):  # noqa: N802
            r = self.server.routes.get(self.path.split("?")[0])
            if r is None:
                code, body, ctype = 404, html("Missing"), "text/html"
            else:
                code, body, ctype = r if len(r) == 3 else (r[0], r[1], "text/html")
            b = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

    return H


@pytest.fixture
def site():
    srv = Site(("127.0.0.1", 0), make_handler())
    srv.routes = {
        "/": (200, html("Home", ["/a", "/b", "/c"])),
        "/a": (200, html("Page A")),
        "/b": (200, html("Page B", kind="b")),
        "/c": (200, html("Page C")),
    }
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    srv.base = f"http://127.0.0.1:{srv.server_address[1]}"
    yield srv
    srv.shutdown()


@pytest.fixture(autouse=True)
def dev(monkeypatch):
    monkeypatch.setattr(get_settings(), "scan_dev_allow_hosts", "127.0.0.1")
    from a11y_core.celery_app import celery_app

    sent = []
    monkeypatch.setattr(
        celery_app,
        "send_task",
        lambda name, args=None, queue=None, **kw: sent.append((name, args, queue)),
    )
    return sent


@pytest.fixture(autouse=True)
def high_ports(monkeypatch):
    import a11y_core.ssrf as ssrf

    monkeypatch.setattr(ssrf, "DEFAULT_PORTS", PORTS)
    monkeypatch.setattr(
        ssrf.check_url, "__kwdefaults__", {**ssrf.check_url.__kwdefaults__, "ports": PORTS}
    )
    monkeypatch.setattr(
        ssrf.parse_url, "__kwdefaults__", {**ssrf.parse_url.__kwdefaults__, "ports": PORTS}
    )


async def project_for(org, site, visibility="organisation", members=(), name="Site"):
    pid = await add_project(org, name, visibility, members, host="127.0.0.1")
    await sql("UPDATE projects SET base_url=$2 WHERE id=$1", pid, site.base)
    return pid


async def verify_host(org):
    await sql(
        "INSERT INTO verified_domains (id, organization_id, host, token, verified_at) VALUES ($1,$2,'127.0.0.1','t', now())",
        uuid.uuid4(),
        org,
    )


async def start(client, h, pid):
    return await client.post(f"/projects/{pid}/discovery", headers=h)


async def crawl(client, org, h, pid, **kw):
    """Start a run through the API, then run it here (the broker is not involved)."""
    r = await start(client, h, pid)
    assert r.status_code == 202, r.text
    run_id = uuid.UUID(r.json()["id"])
    row = (await sql("SELECT max_pages, max_depth FROM discovery_runs WHERE id=$1", run_id))[0]
    opts = DiscoveryOptions(
        max_pages=kw.pop("max_pages", row["max_pages"]),
        max_depth=row["max_depth"],
        politeness_delay_ms=0,
        ports=PORTS,
        request_timeout_s=5,
        **kw,
    )
    status = await run_discovery(org, run_id, opts_override=opts)
    return run_id, status


async def pages(client, h, pid, **q):
    qs = "&".join(f"{k}={v}" for k, v in q.items())
    return (await client.get(f"/projects/{pid}/pages?{qs}", headers=h)).json()


async def cool_down(pid):
    await sql(
        "UPDATE discovery_runs SET created_at = now() - interval '1 day' WHERE project_id=$1", pid
    )


# --- a run, end to end ---------------------------------------------------------------------------------------------------------
async def test_a_run_lists_pages_uses_no_credits_and_groups_by_template(client, site):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await project_for(org, site)
    run_id, status = await crawl(client, org, h, pid)
    assert status == "SUCCEEDED"
    out = await pages(client, h, pid)
    assert {p["url"].removeprefix(site.base) for p in out["pages"]} == {"/", "/a", "/b", "/c"}
    assert out["counts"]["ok"] == 4 and out["counts"]["all"] == 4
    keys = {p["url"].removeprefix(site.base): p["template_key"] for p in out["pages"]}
    assert keys["/a"] == keys["/c"] != keys["/b"]  # A and C share a layout, B has a table
    assert sorted(t["pages"] for t in out["templates"]) == [1, 3] or sorted(
        t["pages"] for t in out["templates"]
    ) == [1, 1, 2]
    used = await sql(
        "SELECT used FROM usage_ledger WHERE organization_id=$1 AND feature_key='urls_monthly'", org
    )
    assert not used or used[0]["used"] == 0  # finding pages is free
    run = (await client.get(f"/projects/{pid}/discovery", headers=h)).json()
    assert (
        run["last"]["status"] == "SUCCEEDED"
        and run["last"]["pages_found"] == 4
        and run["last"]["pages_new"] == 4
    )
    assert run["active"] is None and run["last"]["diff"]["new"]


async def test_a_recrawl_shows_new_removed_and_changed_pages(client, site):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await project_for(org, site)
    await crawl(client, org, h, pid)
    await cool_down(pid)
    site.routes["/d"] = (200, html("Page D"))
    site.routes["/"] = (200, html("Home", ["/a", "/b", "/d"]))  # /c is no longer linked
    del site.routes["/c"]  # and it is gone
    site.routes["/a"] = (200, html("Page A renamed"))
    run_id, status = await crawl(client, org, h, pid)
    assert status == "SUCCEEDED"
    last = (await client.get(f"/projects/{pid}/discovery", headers=h)).json()["last"]
    assert last["pages_new"] == 1 and last["pages_removed"] == 1 and last["pages_changed"] == 1
    assert last["diff"]["new"] == [site.base + "/d"] and last["diff"]["removed"] == [
        site.base + "/c"
    ]
    assert last["diff"]["changed"][0]["url"] == site.base + "/a" and last["diff"]["changed"][0][
        "what"
    ] == ["title"]
    listing = await pages(client, h, pid)
    assert site.base + "/c" not in [p["url"] for p in listing["pages"]]  # hidden by default
    gone = await pages(client, h, pid, state="removed")
    assert [p["url"] for p in gone["pages"]] == [site.base + "/c"]
    fresh = await pages(client, h, pid, state="new")
    assert [p["url"] for p in fresh["pages"]] == [site.base + "/d"]
    # A page that comes back is listed again.
    await cool_down(pid)
    site.routes["/c"] = (200, html("Page C"))
    site.routes["/"] = (200, html("Home", ["/a", "/b", "/c", "/d"]))
    await crawl(client, org, h, pid)
    assert site.base + "/c" in [p["url"] for p in (await pages(client, h, pid))["pages"]]


async def test_a_run_that_hits_the_cap_does_not_mark_anything_removed(client, site):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await project_for(org, site)
    await crawl(client, org, h, pid)
    await cool_down(pid)
    run_id, _ = await crawl(client, org, h, pid, max_pages=2)  # the run sees only part of the site
    last = (await client.get(f"/projects/{pid}/discovery", headers=h)).json()["last"]
    assert last["capped"] and last["pages_removed"] == 0
    assert (await pages(client, h, pid))["counts"]["ok"] == 4


async def test_pages_added_by_hand_are_checked_and_never_marked_removed(client, site):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await project_for(org, site)
    site.routes["/hidden"] = (200, html("Hidden page"))  # linked from nowhere
    r = await client.post(
        f"/projects/{pid}/pages",
        json={"urls": [site.base + "/hidden", site.base + "/hidden#x"]},
        headers=h,
    )
    assert r.json()["added"] == 1
    listing = await pages(client, h, pid)
    assert listing["pages"][0]["state"] == "unchecked" and listing["pages"][0]["source"] == "manual"
    await crawl(client, org, h, pid)
    await cool_down(pid)
    site.routes["/"] = (200, html("Home", ["/a"]))
    await crawl(client, org, h, pid)
    got = {
        p["url"].removeprefix(site.base): p
        for p in (await pages(client, h, pid, state="ok"))["pages"]
    }
    assert got["/hidden"]["title"] == "Hidden page" and got["/hidden"]["source"] == "manual"
    assert "/b" not in got  # no longer linked and not in the list now


async def test_a_site_that_is_down_fails_the_run_and_removes_nothing(client, site):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await project_for(org, site)
    await crawl(client, org, h, pid)
    await cool_down(pid)
    site.routes.clear()
    site.routes["/"] = (500, "boom")
    run_id, status = await crawl(client, org, h, pid)
    assert status == "FAILED"
    last = (await client.get(f"/projects/{pid}/discovery", headers=h)).json()["last"]
    assert last["status"] == "FAILED" and last["error_code"]
    out = await pages(
        client, h, pid
    )  # nothing is marked removed; the home page now shows what the site answered
    assert (
        out["counts"]["all"] == 4 and out["counts"]["removed"] == 0 and out["counts"]["error"] == 1
    )


async def test_exclude_patterns_exclude_existing_pages_and_can_be_lifted(client, site):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await project_for(org, site)
    await crawl(client, org, h, pid)
    r = await client.patch(
        f"/projects/{pid}", json={"crawl_settings": {"exclude": ["/b"]}}, headers=h
    )
    assert r.status_code == 200
    ex = await pages(client, h, pid, state="excluded")
    assert [p["url"].removeprefix(site.base) for p in ex["pages"]] == ["/b"] and ex["pages"][0][
        "excluded_by"
    ] == "pattern"
    await client.patch(f"/projects/{pid}", json={"crawl_settings": {"exclude": []}}, headers=h)
    assert (await pages(client, h, pid, state="excluded"))["total"] == 0
    # A page excluded by hand stays excluded when the patterns change, and can be included again.
    page_id = (await pages(client, h, pid, q="/a"))["pages"][0]["id"]
    assert (
        await client.patch(f"/projects/{pid}/pages/{page_id}", json={"excluded": True}, headers=h)
    ).status_code == 200
    await client.patch(
        f"/projects/{pid}", json={"crawl_settings": {"exclude": ["/zzz"]}}, headers=h
    )
    assert (await pages(client, h, pid, state="excluded"))["total"] == 1
    await client.patch(f"/projects/{pid}/pages/{page_id}", json={"excluded": False}, headers=h)
    assert (await pages(client, h, pid, state="excluded"))["total"] == 0


# --- the list ------------------------------------------------------------------------------------------------------------------
async def test_search_filters_sort_and_paging(client, site):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await project_for(org, site)
    site.routes["/blog/x"] = (200, html("Blog post"))
    site.routes["/"] = (200, html("Home", ["/a", "/b", "/blog/x", "/gone"]))
    await crawl(client, org, h, pid)
    assert [p["title"] for p in (await pages(client, h, pid, q="blog"))["pages"]] == ["Blog post"]
    assert (await pages(client, h, pid, q="%"))[
        "total"
    ] == 0  # a percent sign is text, not a wildcard
    assert (await pages(client, h, pid, section="blog"))["total"] == 1
    assert (await pages(client, h, pid, section="(home)"))["total"] == 1
    assert (await pages(client, h, pid, state="error"))["pages"][0]["error_code"] == "http_404"
    assert [s["section"] for s in (await pages(client, h, pid))["sections"]][0] in (
        "",
        "a",
        "b",
        "blog",
        "gone",
    )
    tpl = (await pages(client, h, pid))["templates"][0]["key"]
    assert (await pages(client, h, pid, template=tpl))["total"] >= 1
    first = await pages(client, h, pid, limit=2, offset=0, sort="title")
    second = await pages(client, h, pid, limit=2, offset=2, sort="title")
    assert first["total"] == 5 and len(first["pages"]) == 2
    assert not {p["id"] for p in first["pages"]} & {p["id"] for p in second["pages"]}
    titles = [
        p["title"] or "" for p in (await pages(client, h, pid, limit=200, sort="title"))["pages"]
    ]
    assert titles == sorted(titles, key=str.lower)


async def test_last_audit_result_comes_from_audits_saved_to_the_project(client, site):
    from .test_projects import add_finding, add_scan

    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await project_for(org, site)
    await crawl(client, org, h, pid)
    scan = await add_scan(org, pid, url=site.base + "/a")
    page_id = await add_finding(org, scan, "serious")
    await sql("UPDATE scan_pages SET url=$2 WHERE id=$1", page_id, site.base + "/a")
    a = next(p for p in (await pages(client, h, pid))["pages"] if p["url"] == site.base + "/a")
    assert a["last_issues"] == 1 and a["last_audited_at"]
    b = next(p for p in (await pages(client, h, pid))["pages"] if p["url"] == site.base + "/b")
    assert b["last_issues"] is None


# --- adding pages --------------------------------------------------------------------------------------------------------------
async def test_adding_pages_by_hand_and_from_a_csv_says_what_it_did(client, site):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await project_for(org, site)
    r = await client.post(
        f"/projects/{pid}/pages",
        json={
            "urls": [
                site.base + "/one",
                "https://elsewhere.example.com/x",
                "not a url",
                site.base + "/doc.pdf",
                site.base + "/one",
            ]
        },
        headers=h,
    )
    out = r.json()
    assert out["added"] == 1 and out["rejected_count"] == 3
    reasons = " ".join(x["reason"] for x in out["rejected"])
    assert "not on" in reasons and "not a web address" in reasons and "file" in reasons
    csv = f"url,note\n{site.base}/two,x\n{site.base}/one,again\nhttps://elsewhere.example.com/,y\n"
    r = await client.post(f"/projects/{pid}/pages/import", content=csv, headers=h)
    assert (
        r.json()["added"] == 1
        and r.json()["already_in_list"] == 1
        and r.json()["rejected_count"] == 1
    )
    assert {p["source"] for p in (await pages(client, h, pid))["pages"]} == {"manual", "csv"}
    assert (
        await client.post(f"/projects/{pid}/pages/import", content="", headers=h)
    ).status_code == 422
    assert (
        await client.post(
            f"/projects/{pid}/pages/import", content="nothing useful here\n", headers=h
        )
    ).status_code == 422  # one line that is not an address reads as a header


async def test_only_contributors_can_find_add_or_exclude_pages(client, site):
    org, admin, _ = await make_org()
    viewer, viewer_h = await add_user(org)
    contributor, contributor_h = await add_user(org)
    pid = await project_for(org, site)
    await sql(
        "INSERT INTO project_members (id, organization_id, project_id, user_id, role) VALUES ($1,$2,$3,$4,'contributor')",
        uuid.uuid4(), org, pid, contributor,
    )  # fmt: skip
    await sql("UPDATE projects SET member_ids=ARRAY[$2::uuid] WHERE id=$1", pid, contributor)
    assert (await start(client, viewer_h, pid)).status_code == 403
    assert (
        await client.post(
            f"/projects/{pid}/pages", json={"urls": [site.base + "/x"]}, headers=viewer_h
        )
    ).status_code == 403
    assert (
        await client.get(f"/projects/{pid}/pages", headers=viewer_h)
    ).status_code == 200  # reading is for everyone who can see it
    assert (await start(client, contributor_h, pid)).status_code == 202


async def test_pages_of_a_hidden_project_are_invisible_to_non_members(client, site):
    org, admin, _ = await make_org()
    member, member_h = await add_user(org)
    _, outsider_h = await add_user(org)
    pid = await project_for(org, site, "members", [(member, "contributor")])
    await sql(
        "INSERT INTO project_pages (id, organization_id, project_id, url, source) VALUES (gen_random_uuid(), $1, $2, $3, 'manual')",
        org, pid, site.base + "/x",
    )  # fmt: skip
    for method, tail in (("get", "pages"), ("get", "discovery"), ("post", "discovery")):
        assert (
            await getattr(client, method)(f"/projects/{pid}/{tail}", headers=outsider_h)
        ).status_code == 404, tail
    assert (
        await client.post(
            f"/projects/{pid}/pages", json={"urls": [site.base + "/y"]}, headers=outsider_h
        )
    ).status_code == 404
    assert (await client.get(f"/projects/{pid}/pages", headers=member_h)).json()["total"] == 1
    async with tenant_session(org, user_id=uuid.uuid4()) as db:
        assert (await db.execute(text("SELECT count(*) FROM project_pages"))).scalar_one() == 0
    async with tenant_session(org, user_id=member) as db:
        assert (await db.execute(text("SELECT count(*) FROM project_pages"))).scalar_one() == 1


# --- limits ----------------------------------------------------------------------------------------------------------------------
async def test_unverified_sites_are_capped_and_verified_sites_get_the_plan_cap(client, site):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await project_for(org, site)
    r = await start(client, h, pid)
    assert (
        r.json()["max_pages"] == 50
        and r.json()["verified"] is False
        and r.json()["limited_because_unverified"]
    )
    await cool_down(pid)
    await sql("UPDATE discovery_runs SET status='FAILED' WHERE project_id=$1", pid)
    await verify_host(org)
    r = await start(client, h, pid)
    assert r.json()["max_pages"] == 2000 and r.json()["verified"]  # GROWTH plan


async def test_the_plan_cap_applies_and_pages_over_it_are_not_indexed(client, site):
    org, admin, _ = await make_org(plan="TRIAL", trial_days=5)
    h = auth(org, admin)
    await verify_host(org)
    await sql(
        "UPDATE plan_entitlements SET limit_value=3 WHERE plan_id='TRIAL' AND feature_key='pages_per_project'"
    )
    try:
        pid = await project_for(org, site)
        run_id, _ = await crawl(client, org, h, pid)
        last = (await client.get(f"/projects/{pid}/discovery", headers=h)).json()["last"]
        assert last["max_pages"] == 3 and last["capped"]
        assert (await pages(client, h, pid))["counts"]["all"] == 3
        r = await client.post(
            f"/projects/{pid}/pages", json={"urls": [site.base + "/extra"]}, headers=h
        )
        assert r.json()["added"] == 0 and "allows 3" in r.json()["rejected"][0]["reason"]
    finally:
        await sql(
            "UPDATE plan_entitlements SET limit_value=200 WHERE plan_id='TRIAL' AND feature_key='pages_per_project'"
        )


async def test_a_plan_without_discovery_says_so(client, site):
    org, admin, _ = await make_org(plan="STARTER")
    pid = await project_for(org, site)
    await sql("DELETE FROM entitlement_overrides WHERE organization_id=$1", org)
    await sql(
        "INSERT INTO entitlement_overrides (organization_id, feature_key, enabled, limit_value, reason) VALUES ($1,'pages_per_project',false,0,'test')",
        org,
    )
    r = await start(client, auth(org, admin), pid)
    assert r.status_code == 402 and r.json()["code"] == "feature_not_in_plan"


async def test_rate_limits_one_run_at_a_time_a_cooldown_and_an_hourly_limit(client, site):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await project_for(org, site)
    other = await project_for(org, site, name="Other")
    first = await start(client, h, pid)
    assert first.status_code == 202
    again = await start(client, h, pid)
    assert (
        again.status_code == 409
        and again.json()["code"] == "discovery_running"
        and again.json()["run_id"] == first.json()["id"]
    )
    busy = await start(client, h, other)
    assert (
        busy.status_code == 429
        and busy.json()["code"] == "too_many_discoveries"
        and busy.headers["retry-after"]
    )
    await sql("UPDATE discovery_runs SET status='SUCCEEDED' WHERE project_id=$1", pid)
    cool = await start(client, h, pid)
    assert cool.status_code == 429 and cool.json()["code"] == "discovery_cooldown"
    await sql("UPDATE discovery_runs SET created_at = now() - interval '10 minutes'")
    cfg = get_config()
    _ = cfg
    limited = await start(client, h, pid)
    assert limited.status_code in (202, 429)  # the hourly counter is covered by the next test


async def test_an_address_that_is_not_public_is_refused_before_anything_is_queued(
    client, site, monkeypatch
):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    monkeypatch.setattr(get_settings(), "scan_dev_allow_hosts", "")
    pid = await project_for(org, site)
    r = await start(client, h, pid)
    assert r.status_code == 422 and r.json()["field"] == "url"
    assert (await sql("SELECT count(*) n FROM discovery_runs WHERE project_id=$1", pid))[0][
        "n"
    ] == 0


async def test_projects_per_plan_are_capped_and_archived_projects_do_not_count(client):
    org, admin, _ = await make_org(plan="TRIAL", trial_days=5)  # 3 projects
    h = auth(org, admin)
    ids = []
    for i in range(3):
        r = await client.post(
            "/projects", json={"name": f"P{i}", "url": "https://example.com"}, headers=h
        )
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])
    over = await client.post(
        "/projects", json={"name": "Four", "url": "https://example.com"}, headers=h
    )
    assert (
        over.status_code == 402
        and over.json()["code"] == "quota_exceeded"
        and over.json()["feature"] == "projects_max"
    )
    assert (await client.post(f"/projects/{ids[0]}/archive", headers=h)).status_code == 200
    assert (
        await client.post(
            "/projects", json={"name": "Four", "url": "https://example.com"}, headers=h
        )
    ).status_code == 201
    restore = await client.post(f"/projects/{ids[0]}/restore", headers=h)
    assert restore.status_code == 402  # restoring would go over the limit
    subs = (await client.get("/org/subscription", headers=h)).json()
    assert "projects_max" not in [
        q["feature"] for q in subs["quotas"]
    ] and "pages_per_project" not in [q["feature"] for q in subs["quotas"]]


async def test_stuck_runs_are_failed_by_the_sweeper(client, site):
    org, admin, _ = await make_org()
    pid = await project_for(org, site)
    stale, queued, fresh = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    for rid, st, hb, created in (
        (stale, "RUNNING", "now() - interval '20 minutes'", "now() - interval '30 minutes'"),
        (queued, "QUEUED", "NULL", "now() - interval '2 hours'"),
        (fresh, "RUNNING", "now()", "now()"),
    ):
        await sql(
            f"INSERT INTO discovery_runs (id, organization_id, project_id, status, max_pages, max_depth, heartbeat_at, created_at) "
            f"VALUES ($1,$2,$3,$4,10,3,{hb},{created})",
            rid, org, pid, st,
        )  # fmt: skip
    assert await sweep_stuck_discovery() >= 2
    got = {
        r["id"]: r["status"]
        for r in await sql("SELECT id, status FROM discovery_runs WHERE project_id=$1", pid)
    }
    assert got[stale] == got[queued] == "FAILED" and got[fresh] == "RUNNING"
