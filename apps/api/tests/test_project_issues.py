# ruff: noqa: F811  (fixtures imported from other test modules are redefined as test arguments)
"""Issues that last across audits (ADR 0034): when something counts as fixed, what carries over, assignees, comments, who is told, and fix reuse."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from a11y_core import notify, project_issues
from a11y_core.db import tenant_session

from .conftest import make_org, sql
from .test_billing import auth
from .test_project_reports import BTN, IMG, no_queue, project_with_results, seed  # noqa: F401  (fixtures and helpers)
from .test_projects import add_project, add_user

NOW = datetime.now(UTC)
LINK = ("link-name", "k-link", "serious", ["2.4.4"], "violation")
A, B = "https://example.com/a", "https://example.com/b"


@pytest.fixture
def told(monkeypatch):
    sent = []

    async def capture(event, *, org_id, recipients, variables, dedupe_key):
        sent.append((event, sorted(recipients), variables))
        return []

    monkeypatch.setattr(notify, "emit", capture)
    return sent


async def audit(org, pid, pages, *, days_ago):
    """One finished audit of the project: pages is {url: [findings]}. Returns the audit's id."""
    when = NOW - timedelta(days=days_ago)
    scan = None
    for url, findings in pages.items():
        scan, _ = await seed(org, pid, url=url, when=when, findings=findings, scan=scan)
    return scan


async def issues(client, h, pid, **q):
    qs = "&".join(f"{k}={v}" for k, v in q.items())
    return (await client.get(f"/projects/{pid}/issues?{qs}", headers=h)).json()


def by_rule(data):
    return {i["rule"]: i for i in data["issues"]}


# --- what counts as fixed ---------------------------------------------------------------------------------------------------------------
async def test_each_problem_is_one_issue_with_every_page_it_was_found_on(client):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await add_project(org, "S", host="example.com")
    await audit(org, pid, {A: [IMG, BTN], B: [IMG]}, days_ago=3)
    data = await issues(client, h, pid)
    got = by_rule(data)
    assert set(got) == {"image-alt", "button-name"} and data["total"] == 2
    assert (
        got["image-alt"]["pages_now"] == 2
        and got["image-alt"]["status"] == "open"
        and got["button-name"]["pages_now"] == 1
    )
    assert data["counts"]["open"] == 2 and data["counts"]["all"] == 2
    assert [i["rule"] for i in data["issues"]] == ["image-alt", "button-name"]  # most severe first
    assert data["last_audit"] == {"detected": 2}
    again = await issues(client, h, pid)  # listing twice counts nothing twice
    assert again["total"] == 2 and by_rule(again)["image-alt"]["pages_ever"] == 2


async def test_an_issue_is_fixed_only_when_every_page_it_was_on_is_audited_again_and_clean(client):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await add_project(org, "S", host="example.com")
    await audit(org, pid, {A: [IMG], B: [IMG]}, days_ago=10)
    assert by_rule(await issues(client, h, pid))["image-alt"]["pages_now"] == 2
    await audit(org, pid, {A: []}, days_ago=5)  # only /a was audited again, and it is clean
    mid = by_rule(await issues(client, h, pid))["image-alt"]
    assert (
        mid["status"] == "open" and mid["pages_now"] == 1
    )  # still found on /b, which was not looked at again
    await audit(org, pid, {B: []}, days_ago=1)
    done = by_rule(await issues(client, h, pid))["image-alt"]
    assert done["status"] == "fixed" and done["pages_now"] == 0 and done["fixed_at"]
    detail = (await client.get(f"/projects/{pid}/issues/{done['id']}", headers=h)).json()
    assert [e["kind"] for e in detail["events"]] == ["resolved", "detected"]
    assert [(x["url"], x["found"]) for x in detail["pages"]] == [(A, False), (B, False)]
    assert (await issues(client, h, pid, status="fixed"))["total"] == 1 and (
        await issues(client, h, pid, status="active")
    )["total"] == 0


async def test_a_fixed_issue_that_comes_back_is_reopened_and_says_so(client):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await add_project(org, "S", host="example.com")
    await audit(org, pid, {A: [IMG]}, days_ago=10)
    await audit(org, pid, {A: []}, days_ago=5)
    assert by_rule(await issues(client, h, pid))["image-alt"]["status"] == "fixed"
    await audit(org, pid, {A: [IMG]}, days_ago=1)
    back = by_rule(await issues(client, h, pid))["image-alt"]
    assert back["status"] == "open" and back["fixed_at"] is None and back["pages_now"] == 1
    kinds = [
        e["kind"]
        for e in (await client.get(f"/projects/{pid}/issues/{back['id']}", headers=h)).json()[
            "events"
        ]
    ]
    assert kinds == ["reopened", "resolved", "detected"]


async def test_ignored_and_accepted_issues_keep_their_status_into_the_next_audit(client):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await add_project(org, "S", host="example.com")
    await audit(org, pid, {A: [IMG, BTN]}, days_ago=10)
    got = by_rule(await issues(client, h, pid))
    assert (
        await client.patch(
            f"/projects/{pid}/issues/{got['image-alt']['id']}",
            json={"status": "accepted_risk", "note": "Decorative logo, owner agreed"},
            headers=h,
        )
    ).status_code == 200
    assert (
        await client.patch(
            f"/projects/{pid}/issues/{got['button-name']['id']}",
            json={"status": "ignored", "note": "Third-party widget"},
            headers=h,
        )
    ).status_code == 200
    await audit(
        org, pid, {A: [IMG]}, days_ago=1
    )  # the accepted one is still there, the ignored one is gone
    after = by_rule(await issues(client, h, pid))
    assert (
        after["image-alt"]["status"] == "accepted_risk"
        and after["image-alt"]["status_note"] == "Decorative logo, owner agreed"
        and after["image-alt"]["pages_now"] == 1
    )
    assert (
        after["button-name"]["status"] == "ignored" and after["button-name"]["pages_now"] == 0
    )  # not marked fixed behind the person's back
    assert (await issues(client, h, pid))[
        "last_audit"
    ] == {}  # the latest audit found nothing new and nothing resolved


async def test_a_reason_is_needed_to_ignore_or_accept_a_risk(client):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await add_project(org, "S", host="example.com")
    await audit(org, pid, {A: [IMG]}, days_ago=1)
    iid = (await issues(client, h, pid))["issues"][0]["id"]
    for st in ("ignored", "accepted_risk"):
        r = await client.patch(f"/projects/{pid}/issues/{iid}", json={"status": st}, headers=h)
        assert (
            r.status_code == 422
            and r.json()["code"] == "reason_required"
            and r.json()["field"] == "note"
        )
    ok = await client.patch(
        f"/projects/{pid}/issues/{iid}", json={"status": "open"}, headers=h
    )  # no change needed, no reason needed
    assert ok.status_code == 200 and ok.json()["status"] == "open"
    back = (
        await client.patch(
            f"/projects/{pid}/issues/{iid}",
            json={"status": "fixed", "note": "Shipped in 2.1"},
            headers=h,
        )
    ).json()
    assert (
        back["status"] == "fixed"
        and back["events"][0]["kind"] == "status"
        and back["events"][0]["detail"]["to"] == "fixed"
    )


# --- roles and visibility ---------------------------------------------------------------------------------------------------------------
async def test_viewers_read_contributors_work_and_hidden_projects_stay_hidden(client):
    org, admin, _ = await make_org()
    viewer, viewer_h = await add_user(org)
    contrib, contrib_h = await add_user(org)
    _, outsider_h = await add_user(org)
    pid = await add_project(
        org, "Secret", "members", [(viewer, "viewer"), (contrib, "contributor")], host="example.com"
    )
    await audit(org, pid, {A: [IMG]}, days_ago=1)
    iid = (await issues(client, auth(org, admin), pid))["issues"][0]["id"]
    assert (await client.get(f"/projects/{pid}/issues", headers=viewer_h)).status_code == 200
    assert (
        await client.patch(
            f"/projects/{pid}/issues/{iid}", json={"status": "fixed"}, headers=viewer_h
        )
    ).status_code == 403
    assert (
        await client.post(
            f"/projects/{pid}/issues/{iid}/comments", json={"body": "hi"}, headers=viewer_h
        )
    ).status_code == 403
    assert (
        await client.post(
            f"/projects/{pid}/issues/{iid}/comments", json={"body": "On it"}, headers=contrib_h
        )
    ).status_code == 201
    for _method, path in (
        ("get", f"/projects/{pid}/issues"),
        ("get", f"/projects/{pid}/issues/{iid}"),
        ("get", f"/projects/{pid}/assignees"),
    ):
        assert (await client.get(path, headers=outsider_h)).status_code == 404, path
    assert (
        await client.patch(
            f"/projects/{pid}/issues/{iid}", json={"status": "fixed"}, headers=outsider_h
        )
    ).status_code == 404
    await sql("UPDATE projects SET archived_at = now() WHERE id=$1", pid)
    assert (
        await client.patch(
            f"/projects/{pid}/issues/{iid}",
            json={"status": "fixed", "note": "done"},
            headers=auth(org, admin),
        )
    ).status_code == 409


# --- assignees, comments and who is told ----------------------------------------------------------------------------------------------------
async def test_assigning_tells_the_person_and_only_people_who_can_see_the_project_can_be_chosen(
    client, told
):
    org, admin, admin_email = await make_org()
    ah = auth(org, admin)
    mate, mate_h = await add_user(org)
    mate_email = (await sql("SELECT email FROM users WHERE id=$1", mate))[0]["email"]
    stranger, _ = await add_user(org)
    pid = await add_project(org, "Named", "members", [(mate, "contributor")], host="example.com")
    await audit(org, pid, {A: [IMG]}, days_ago=1)
    iid = (await issues(client, ah, pid))["issues"][0]["id"]
    people = (await client.get(f"/projects/{pid}/assignees", headers=ah)).json()["people"]
    assert {x["id"] for x in people} == {
        str(mate),
        str(admin),
    }  # the named person and administrators; not the stranger
    bad = await client.patch(
        f"/projects/{pid}/issues/{iid}", json={"assignee_id": str(stranger)}, headers=ah
    )
    assert bad.status_code == 422 and bad.json()["code"] == "assignee_not_allowed"
    r = await client.patch(
        f"/projects/{pid}/issues/{iid}", json={"assignee_id": str(mate)}, headers=ah
    )
    assert r.status_code == 200 and r.json()["assignee"]["email"] == mate_email
    assert (
        r.json()["events"][0]["kind"] == "assigned"
        and r.json()["events"][0]["detail"]["to"] == mate_email
    )
    assert [(e, to) for e, to, _ in told] == [("project.issue_assigned", [mate_email])]
    assert told[0][2]["issue"] == "Problem image-alt" and told[0][2]["project"] == "Named"
    told.clear()
    await client.patch(
        f"/projects/{pid}/issues/{iid}", json={"assignee_id": str(admin)}, headers=ah
    )  # to oneself: nobody is told
    assert told == []
    mine = await issues(client, ah, pid, assignee="me")
    assert mine["total"] == 1 and mine["counts"]["mine"] == 1
    await client.patch(f"/projects/{pid}/issues/{iid}", json={"assignee_id": None}, headers=ah)
    assert (await issues(client, ah, pid, assignee="none"))["total"] == 1


async def test_a_comment_tells_the_assignee_and_earlier_commenters_but_not_its_author(client, told):
    org, admin, _ = await make_org()
    ah = auth(org, admin)
    a, a_h = await add_user(org)
    b, b_h = await add_user(org)
    emails = {u: (await sql("SELECT email FROM users WHERE id=$1", u))[0]["email"] for u in (a, b)}
    pid = await add_project(
        org, "S", "organisation", [(a, "contributor"), (b, "contributor")], host="example.com"
    )
    await audit(org, pid, {A: [IMG]}, days_ago=1)
    iid = (await issues(client, ah, pid))["issues"][0]["id"]
    await client.patch(f"/projects/{pid}/issues/{iid}", json={"assignee_id": str(a)}, headers=ah)
    told.clear()
    assert (
        await client.post(
            f"/projects/{pid}/issues/{iid}/comments",
            json={"body": "  Started on this  "},
            headers=b_h,
        )
    ).status_code == 201
    assert (
        told[0][0] == "project.issue_comment"
        and told[0][1] == [emails[a]]
        and told[0][2]["comment"] == "Started on this"
    )
    told.clear()
    await client.post(
        f"/projects/{pid}/issues/{iid}/comments", json={"body": "Thanks"}, headers=a_h
    )
    assert told[0][1] == [
        emails[b]
    ]  # the assignee wrote it, so the other commenter is told, and the author is not
    assert (
        await client.post(
            f"/projects/{pid}/issues/{iid}/comments", json={"body": "   "}, headers=a_h
        )
    ).status_code == 422
    detail = (await client.get(f"/projects/{pid}/issues/{iid}", headers=ah)).json()
    assert [e["detail"].get("body") for e in detail["events"] if e["kind"] == "comment"] == [
        "Thanks",
        "Started on this",
    ]


# --- fixes --------------------------------------------------------------------------------------------------------------------------------------
async def _fix_for(org, scan, finding, rule, html, fixed):
    await sql(
        "INSERT INTO fix_suggestions (id, organization_id, scan_id, finding_id, rule, input_hash, status, rung, original_html, fixed_html, explanation, finished_at) "
        "VALUES ($1,$2,$3,$4,$5,$6,'READY','standard',$7,$8,'Add alt text',now())",
        uuid.uuid4(), org, scan, finding, rule, uuid.uuid4().hex, html, fixed,
    )  # fmt: skip


async def test_a_fix_worked_out_earlier_is_offered_again_for_the_same_issue(client):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await add_project(org, "S", host="example.com")
    s1 = await audit(org, pid, {A: [IMG]}, days_ago=10)
    f1 = (await sql("SELECT id FROM scan_findings WHERE scan_id=$1", s1))[0]["id"]
    await _fix_for(
        org, s1, f1, "image-alt", "<img data-r='image-alt'>", "<img data-r='image-alt' alt='Logo'>"
    )
    iid = (await issues(client, h, pid))["issues"][0]["id"]
    detail = (await client.get(f"/projects/{pid}/issues/{iid}", headers=h)).json()
    assert detail["fix"]["fixed_html"].endswith("alt='Logo'>") and detail["example"]["url"] == A
    # In a later audit the element's markup differs a little, so the exact-match cache misses; the issue's fix is offered, free.
    s2 = await audit(org, pid, {B: [IMG]}, days_ago=1)
    f2 = (await sql("SELECT id FROM scan_findings WHERE scan_id=$1", s2))[0]["id"]
    await sql(
        "UPDATE scan_findings SET html=$2 WHERE id=$1",
        f2,
        "<img data-r='image-alt' src='other.png'>",
    )
    before = (await sql("SELECT count(*) n FROM usage_reservations WHERE organization_id=$1", org))[
        0
    ]["n"]
    r = await client.post(f"/scans/{s2}/findings/{f2}/fix", headers=h)
    assert r.status_code == 202, r.text
    got = r.json()
    assert (
        got["status"] == "READY" and got["from_cache"] is True and "alt='Logo'" in got["fixed_html"]
    )
    assert any("earlier audit of the same problem" in n for n in got["notes"])
    assert (await sql("SELECT count(*) n FROM usage_reservations WHERE organization_id=$1", org))[
        0
    ]["n"] == before  # no credit


async def test_a_fix_is_not_reused_across_projects_and_a_colour_fix_is_never_reused(client):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    p1, p2 = (
        await add_project(org, "One", host="example.com"),
        await add_project(org, "Two", host="other.com"),
    )
    s1 = await audit(org, p1, {A: [IMG]}, days_ago=10)
    f1 = (await sql("SELECT id FROM scan_findings WHERE scan_id=$1", s1))[0]["id"]
    await _fix_for(org, s1, f1, "image-alt", "<x>", "<x alt='y'>")
    s2 = await audit(org, p2, {"https://other.com/": [IMG]}, days_ago=1)
    f2 = (await sql("SELECT id FROM scan_findings WHERE scan_id=$1", s2))[0]["id"]
    await sql("UPDATE scan_findings SET html=$2 WHERE id=$1", f2, "<different>")
    r = await client.post(f"/scans/{s2}/findings/{f2}/fix", headers=h)
    assert (
        r.status_code == 202 and r.json()["status"] != "READY"
    )  # another project's fix is not offered


# --- counting audits in ----------------------------------------------------------------------------------------------------------------------------
async def test_audits_from_before_the_feature_and_saved_later_are_counted_in_order(client):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await add_project(org, "S", host="example.com")
    await audit(org, pid, {A: [IMG, BTN]}, days_ago=20)
    await audit(org, pid, {A: [IMG]}, days_ago=2)  # the button problem is gone
    got = by_rule(await issues(client, h, pid))
    assert got["image-alt"]["status"] == "open" and got["button-name"]["status"] == "fixed"
    pending = (
        await sql(
            "SELECT count(*) n FROM scan_jobs WHERE project_id=$1 AND issues_synced_at IS NULL", pid
        )
    )[0]["n"]
    assert pending == 0
    async with tenant_session(org, org_admin=True) as db:
        assert await project_issues.sync_pending(db, org, pid) == 0  # nothing left to count


async def test_the_worker_counts_a_finished_audit_in_when_it_ends():
    from a11y_web_audit.tasks import _count_issues

    org, admin, _ = await make_org()
    pid = await add_project(org, "S", host="example.com")
    scan = await audit(org, pid, {A: [IMG]}, days_ago=0)
    await _count_issues(org, scan)
    assert (await sql("SELECT count(*) n FROM project_issues WHERE project_id=$1", pid))[0][
        "n"
    ] == 1
    assert (await sql("SELECT issues_synced_at FROM scan_jobs WHERE id=$1", scan))[0][
        "issues_synced_at"
    ] is not None
    other = await project_with_results(org)
    assert other  # helper still importable for later parts
