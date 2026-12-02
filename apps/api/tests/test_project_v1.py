# ruff: noqa: F811  (fixtures imported from other test modules are redefined as test arguments)
"""The project endpoints of the public API (ADR 0034): scopes, who a key can see as, and the flows that matter to a program."""

import uuid

from a11y_documents.tasks import render_report

from .conftest import make_org, sql
from .test_project_issues import BTN, IMG, A, B, audit
from .test_project_pages import dev, high_ports, project_for, site  # noqa: F401  (fixtures and helpers)
from .test_project_reports import no_queue  # noqa: F401  (fixture)
from .test_projects import add_project, add_user
from .test_public_api import _clean, bearer, new_key  # noqa: F401

READ = ["projects:read"]
WRITE = ["projects:write", "projects:read"]


async def keyed(client, scopes):
    """An organisation and a key made by its administrator. The key acts as that person but WITHOUT administrator rights (it is an ordinary
    member of the projects it is named in), so it can write only where the person is a contributor or manager."""
    org, creator, _ = await make_org()
    k = await new_key(client, org, creator, scopes)
    return org, creator, bearer(k["key"])


async def test_each_endpoint_needs_its_scope(client):
    org, _, h = await keyed(client, ["scans:read"])
    pid = await add_project(org, "S", host="example.com")
    for method, path in (
        ("get", "/v1/projects"),
        ("get", f"/v1/projects/{pid}"),
        ("get", f"/v1/projects/{pid}/pages"),
        ("get", f"/v1/projects/{pid}/issues"),
        ("get", f"/v1/projects/{pid}/audits"),
    ):
        r = await getattr(client, method)(path, headers=h)
        assert (
            r.status_code == 403
            and r.json()["code"] == "scope_missing"
            and r.json()["required_scope"] == "projects:read"
        ), path
    _, _, ro = await keyed(client, READ)
    for path, body in (
        (f"/v1/projects/{pid}/audits", {"page_ids": [str(uuid.uuid4())]}),
        (f"/v1/projects/{pid}/discovery", None),
    ):
        r = (
            await client.post(path, headers=ro, json=body)
            if body
            else await client.post(path, headers=ro)
        )
        assert r.status_code == 403 and r.json()["required_scope"] == "projects:write", path
    assert (
        await client.patch(
            f"/v1/projects/{pid}/issues/{uuid.uuid4()}", headers=ro, json={"status": "fixed"}
        )
    ).status_code == 403
    assert (
        await client.post(
            f"/v1/projects/{pid}/reports",
            headers=ro,
            json={"kind": "project_csv", "scope": {"mode": "latest"}},
        )
    ).status_code == 403


async def test_a_key_sees_the_projects_its_creator_sees_and_no_others(client):
    org, admin, user = await make_org()
    member, member_h = await add_user(org)
    visible = await add_project(org, "Everyone", "organisation", host="a.com")
    named = await add_project(org, "Named", "members", [(member, "contributor")], host="b.com")
    hidden = await add_project(org, "Hidden", "members", host="c.com")
    k = await new_key(client, org, member, READ)  # a key made by an ordinary member
    h = bearer(k["key"])
    names = {p["name"]: p for p in (await client.get("/v1/projects", headers=h)).json()["projects"]}
    assert (
        set(names) == {"Everyone", "Named"}
        and names["Named"]["role"] == "contributor"
        and names["Everyone"]["role"] == "viewer"
    )
    assert (await client.get(f"/v1/projects/{hidden}", headers=h)).status_code == 404
    assert (await client.get(f"/v1/projects/{hidden}/pages", headers=h)).status_code == 404
    assert (await client.get(f"/v1/projects/{visible}", headers=h)).status_code == 200 and named


async def test_pages_audits_and_issues_are_readable(client):
    org, creator, h = await keyed(client, READ)
    pid = await add_project(org, "S", host="example.com")
    await audit(org, pid, {A: [IMG, BTN], B: [IMG]}, days_ago=1)
    pg = uuid.uuid4()
    await sql(
        "INSERT INTO project_pages (id, organization_id, project_id, url, source, http_status, title) VALUES ($1,$2,$3,'https://example.com/a','link',200,'A')",
        pg,
        org,
        pid,
    )
    pages = (await client.get(f"/v1/projects/{pid}/pages?q=example", headers=h)).json()
    assert (
        pages["total"] == 1
        and pages["pages"][0]["url"] == "https://example.com/a"
        and pages["counts"]["ok"] == 1
    )
    issues = (await client.get(f"/v1/projects/{pid}/issues?status=active", headers=h)).json()
    assert issues["total"] == 2 and [i["title"] for i in issues["issues"]] == [
        "Problem image-alt",
        "Problem button-name",
    ]
    one = (
        await client.get(f"/v1/projects/{pid}/issues/{issues['issues'][0]['id']}", headers=h)
    ).json()
    assert one["pages_now"] == 2 and [e["kind"] for e in one["events"]] == ["detected"]
    audits = (await client.get(f"/v1/projects/{pid}/audits", headers=h)).json()
    assert (
        audits["total"] == 1
        and audits["scans"][0]["failures"] == 3
        and "to_review" in audits["scans"][0]
    )
    assert (await client.get("/v1/projects?archived=nope", headers=h)).status_code == 422


async def test_starting_an_audit_through_the_api_costs_credits_and_a_retry_does_not_charge_twice(
    client,
):
    org, creator, h = await keyed(client, WRITE)
    pid = await add_project(
        org, "S", "organisation", [(creator, "contributor")], host="example.com"
    )
    pages = []
    for p in ("/a", "/b"):
        pg = uuid.uuid4()
        await sql(
            "INSERT INTO project_pages (id, organization_id, project_id, url, source, http_status) VALUES ($1,$2,$3,$4,'link',200)",
            pg,
            org,
            pid,
            f"https://example.com{p}",
        )
        pages.append(str(pg))
    hh = {**h, "Idempotency-Key": "run-1"}
    r = await client.post(f"/v1/projects/{pid}/audits", headers=hh, json={"page_ids": pages})
    assert r.status_code == 202 and r.json()["pages"] == 2 and r.json()["credits_reserved"] == 2
    again = await client.post(f"/v1/projects/{pid}/audits", headers=hh, json={"page_ids": pages})
    assert again.json()["id"] == r.json()["id"] and again.headers["idempotent-replay"] == "true"
    used = (
        await sql(
            "SELECT used FROM usage_ledger WHERE organization_id=$1 AND feature_key='urls_monthly'",
            org,
        )
    )[0]["used"]
    assert used == 2
    assert (
        await client.post(f"/v1/projects/{pid}/audits", headers=h, json={"page_ids": []})
    ).status_code == 422
    bad = await client.post(
        f"/v1/projects/{pid}/audits", headers=h, json={"page_ids": [str(uuid.uuid4())]}
    )
    assert bad.status_code == 422 and bad.json()["code"] == "no_pages"


async def test_a_program_can_change_an_issue_and_the_change_is_recorded(client):
    org, creator, h = await keyed(client, WRITE)
    pid = await add_project(
        org, "S", "organisation", [(creator, "contributor")], host="example.com"
    )
    await audit(org, pid, {A: [IMG]}, days_ago=1)
    iid = (await client.get(f"/v1/projects/{pid}/issues", headers=h)).json()["issues"][0]["id"]
    no = await client.patch(
        f"/v1/projects/{pid}/issues/{iid}", headers=h, json={"status": "ignored"}
    )
    assert no.status_code == 422 and no.json()["code"] == "reason_required"
    ok = await client.patch(
        f"/v1/projects/{pid}/issues/{iid}",
        headers=h,
        json={"status": "ignored", "note": "Third-party widget"},
    )
    assert (
        ok.status_code == 200
        and ok.json()["status"] == "ignored"
        and ok.json()["status_note"] == "Third-party widget"
    )
    assert (await client.get(f"/v1/projects/{pid}/issues?status=ignored", headers=h)).json()[
        "total"
    ] == 1


async def test_a_project_report_is_created_listed_and_downloaded_through_the_api(client):
    org, creator, h = await keyed(client, ["projects:read", "reports:read", "reports:write"])
    pid = await add_project(
        org, "S", "organisation", [(creator, "contributor")], host="example.com"
    )
    await audit(org, pid, {A: [IMG, BTN]}, days_ago=1)
    r = await client.post(
        f"/v1/projects/{pid}/reports",
        headers={**h, "Idempotency-Key": "rep-1"},
        json={"kind": "project_csv", "scope": {"mode": "latest", "days": 30}},
    )
    assert r.status_code == 202, r.text
    rid = uuid.UUID(r.json()["id"])
    assert await render_report(org, rid) == "READY"
    got = (await client.get(f"/v1/reports/{rid}", headers=h)).json()
    assert got["status"] == "READY" and got["project_id"] == str(pid) and got["scan_id"] is None
    assert [
        x["id"] for x in (await client.get(f"/v1/projects/{pid}/reports", headers=h)).json()
    ] == [str(rid)]
    dl = await client.get(f"/v1/reports/{rid}/download", headers=h)
    assert (
        dl.status_code == 200
        and dl.content.startswith("﻿".encode())
        and b"stale_result" in dl.content
    )
    empty = await add_project(
        org, "Empty", "organisation", [(creator, "contributor")], host="e.com"
    )
    nothing = await client.post(
        f"/v1/projects/{empty}/reports",
        headers=h,
        json={"kind": "project_csv", "scope": {"mode": "latest"}},
    )
    assert nothing.status_code == 422 and nothing.json()["code"] == "no_results"


async def test_the_page_search_can_be_started_and_read(client, site, dev):
    org, creator, h = await keyed(client, WRITE)
    pid = await project_for(org, site)
    await sql(
        "INSERT INTO project_members (id, organization_id, project_id, user_id, role) VALUES ($1,$2,$3,$4,'contributor')",
        uuid.uuid4(),
        org,
        pid,
        creator,
    )
    await sql("UPDATE projects SET member_ids = ARRAY[$2::uuid] WHERE id=$1", pid, creator)
    r = await client.post(f"/v1/projects/{pid}/discovery", headers=h)
    assert r.status_code == 202 and r.json()["status"] == "QUEUED"
    state = (await client.get(f"/v1/projects/{pid}/discovery", headers=h)).json()
    assert state["active"]["id"] == r.json()["id"]
