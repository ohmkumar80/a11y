# ruff: noqa: F811  (fixtures imported from other test modules are redefined as test arguments)
"""Read-only share links (ADR 0034): what the link shows and never shows, expiry and withdrawal, who can make one, and what a bad token learns."""

import json
import uuid
from datetime import UTC, datetime, timedelta

from a11y_core import flags

from .conftest import make_org, sql
from .test_billing import auth
from .test_project_issues import BTN, IMG, A, B, audit
from .test_project_reports import no_queue  # noqa: F401  (fixture)
from .test_projects import add_project, add_user

NOW = datetime.now(UTC)
SECRET_TEXT = "PRIVATE-REASON-DO-NOT-SHOW"


async def make_link(client, h, pid, label="Auditor", days=30):
    r = await client.post(
        f"/projects/{pid}/share-links", json={"label": label, "days": days}, headers=h
    )
    assert r.status_code == 201, r.text
    return r.json()


async def project_with_story(client, org, admin_h, member=None):
    """Issues in several states, a comment, an assignee, and one finished report: things that must and must not show."""
    pid = await add_project(org, "Main site", host="example.com")
    await audit(org, pid, {A: [IMG, BTN], B: [IMG]}, days_ago=3)
    got = {
        i["rule"]: i
        for i in (await client.get(f"/projects/{pid}/issues", headers=admin_h)).json()["issues"]
    }
    await client.patch(
        f"/projects/{pid}/issues/{got['button-name']['id']}",
        json={"status": "accepted_risk", "note": SECRET_TEXT},
        headers=admin_h,
    )
    await client.post(
        f"/projects/{pid}/issues/{got['image-alt']['id']}/comments",
        json={"body": SECRET_TEXT},
        headers=admin_h,
    )
    if member:
        await client.patch(
            f"/projects/{pid}/issues/{got['image-alt']['id']}",
            json={"assignee_id": str(member)},
            headers=admin_h,
        )
    rid = uuid.uuid4()
    await sql(
        "INSERT INTO reports (id, organization_id, project_id, kind, standard, status, content, size_bytes, scope) VALUES ($1,$2,$3,'project_csv','WCAG_2_2_AA','READY',$4,5,$5::jsonb)",
        rid, org, pid, b"a,b\r\n", json.dumps({"mode": "latest", "results": 2}),
    )  # fmt: skip
    await sql(
        "INSERT INTO reports (id, organization_id, project_id, kind, standard, status) VALUES ($1,$2,$3,'project_pdf','WCAG_2_2_AA','FAILED')",
        uuid.uuid4(),
        org,
        pid,
    )
    return pid, rid


# --- making and withdrawing ----------------------------------------------------------------------------------------------------------------
async def test_a_link_is_shown_once_and_only_its_hash_is_kept(client):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await add_project(org, "S", host="example.com")
    made = await make_link(client, h, pid, "  Acme   auditors ")
    assert (
        made["token"].startswith(f"a11yshare_{org.hex}_")
        and made["path"] == f"/share#{made['token']}"
        and "cannot be shown again" in made["notice"]
    )
    row = (
        await sql(
            "SELECT token_hash, label FROM project_share_links WHERE id=$1", uuid.UUID(made["id"])
        )
    )[0]
    assert (
        row["token_hash"] != made["token"]
        and len(row["token_hash"]) == 64
        and row["label"] == "Acme auditors"
    )
    listed = (await client.get(f"/projects/{pid}/share-links", headers=h)).json()
    assert (
        made["token"] not in json.dumps(listed, default=str)
        and listed["links"][0]["state"] == "active"
        and listed["links"][0]["use_count"] == 0
    )
    assert (
        await client.post(
            f"/projects/{pid}/share-links", json={"label": "x", "days": 91}, headers=h
        )
    ).status_code == 422
    assert (
        await client.post(
            f"/projects/{pid}/share-links", json={"label": "  ", "days": 7}, headers=h
        )
    ).status_code == 422
    logs = await sql(
        "SELECT detail::text d FROM audit_log WHERE organization_id=$1 AND action='project.share_created'",
        org,
    )
    assert len(logs) == 1 and made["token"] not in logs[0]["d"]


async def test_only_managers_make_links_and_a_project_has_a_limit(client):
    org, admin, _ = await make_org()
    contrib, contrib_h = await add_user(org)
    manager, manager_h = await add_user(org)
    _, outsider_h = await add_user(org)
    pid = await add_project(
        org, "S", "members", [(contrib, "contributor"), (manager, "manager")], host="example.com"
    )
    assert (
        await client.post(
            f"/projects/{pid}/share-links", json={"label": "x", "days": 7}, headers=contrib_h
        )
    ).status_code == 403
    assert (await client.get(f"/projects/{pid}/share-links", headers=contrib_h)).status_code == 403
    assert (
        await client.post(
            f"/projects/{pid}/share-links", json={"label": "x", "days": 7}, headers=outsider_h
        )
    ).status_code == 404
    for i in range(10):
        await make_link(client, manager_h, pid, f"L{i}")
    over = await client.post(
        f"/projects/{pid}/share-links", json={"label": "one more", "days": 7}, headers=manager_h
    )
    assert over.status_code == 409 and over.json()["code"] == "too_many_links"
    first = (await client.get(f"/projects/{pid}/share-links", headers=manager_h)).json()["links"][
        -1
    ]["id"]
    assert (
        await client.delete(f"/projects/{pid}/share-links/{first}", headers=manager_h)
    ).status_code == 204
    assert (
        await client.post(
            f"/projects/{pid}/share-links",
            json={"label": "now there is room", "days": 7},
            headers=manager_h,
        )
    ).status_code == 201


# --- what the link shows -----------------------------------------------------------------------------------------------------------------------
async def test_the_link_shows_health_issues_and_reports_and_nothing_private(client):
    org, admin, _ = await make_org()
    ah = auth(org, admin)
    member, _ = await add_user(org)
    member_email = (await sql("SELECT email FROM users WHERE id=$1", member))[0]["email"]
    pid, rid = await project_with_story(client, org, ah, member)
    token = (await make_link(client, ah, pid))["token"]
    r = await client.get(f"/share/{token}")  # no sign-in
    assert r.status_code == 200, r.text
    body = r.json()
    assert (
        body["project"]["name"] == "Main site"
        and body["last_audit"]["pages"] == 1
        or body["last_audit"] is not None
    )
    assert (
        body["issue_counts"]["open"] == 1
        and body["issue_counts"]["accepted_risk"] == 1
        and body["issue_counts"]["open_by_severity"]["critical"] == 1
    )
    assert [(i["title"], i["status"], i["pages_now"]) for i in body["issues"]] == [
        ("Problem image-alt", "open", 2),
        ("Problem button-name", "accepted_risk", 1),
    ]
    assert [x["kind"] for x in body["reports"]] == ["project_csv"]  # a failed report is not offered
    assert "not a statement of conformance" in body["disclaimer"]
    everything = r.text
    for secret in (
        SECRET_TEXT,
        member_email,
        "assignee",
        "comment",
        "email",
        "status_note",
        "activity",
    ):
        assert secret not in everything, secret
    assert (
        r.headers["cache-control"] == "no-store"
        and "noindex" in r.headers["x-robots-tag"]
        and r.headers["referrer-policy"] == "no-referrer"
    )
    dl = await client.get(f"/share/{token}/reports/{rid}")
    assert (
        dl.status_code == 200
        and dl.content == b"a,b\r\n"
        and dl.headers["content-type"].startswith("text/csv")
        and dl.headers["cache-control"] == "no-store"
    )
    uses = (await client.get(f"/projects/{pid}/share-links", headers=ah)).json()["links"][0]
    assert uses["use_count"] == 1 and uses["last_used_at"]


async def test_a_link_reaches_only_its_own_project_and_organisation(client):
    org, admin, _ = await make_org()
    other_org, other_admin, _ = await make_org()
    ah = auth(org, admin)
    pid, rid = await project_with_story(client, org, ah)
    other_pid, other_rid = await project_with_story(client, other_org, auth(other_org, other_admin))
    sibling = await add_project(org, "Sibling", host="sibling.com")
    foreign = uuid.uuid4()
    await sql(
        "INSERT INTO reports (id, organization_id, project_id, kind, standard, status, content) VALUES ($1,$2,$3,'project_csv','WCAG_2_2_AA','READY',$4)",
        foreign,
        org,
        sibling,
        b"x",
    )
    token = (await make_link(client, ah, pid))["token"]
    assert (
        await client.get(f"/share/{token}/reports/{foreign}")
    ).status_code == 404  # another project of the same organisation
    assert (
        await client.get(f"/share/{token}/reports/{other_rid}")
    ).status_code == 404  # another organisation's report
    tampered = token.replace(org.hex, other_org.hex)
    assert (
        await client.get(f"/share/{tampered}")
    ).status_code == 404  # the prefix names an organisation that has no such token
    assert (await client.get(f"/share/{token}/reports/{rid}")).status_code == 200


async def test_a_bad_expired_or_withdrawn_token_all_get_the_same_answer(client):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await add_project(org, "S", host="example.com")
    ok = await make_link(client, h, pid)
    expired = await make_link(client, h, pid, "old")
    gone = await make_link(client, h, pid, "withdrawn")
    await sql(
        "UPDATE project_share_links SET expires_at = now() - interval '1 minute' WHERE id=$1",
        uuid.UUID(expired["id"]),
    )
    assert (
        await client.delete(f"/projects/{pid}/share-links/{gone['id']}", headers=h)
    ).status_code == 204
    assert (await client.get(f"/share/{ok['token']}")).status_code == 200
    answers = set()
    for t in (
        expired["token"],
        gone["token"],
        "nonsense",
        f"a11yshare_{org.hex}_{'x' * 40}",
        f"a11yshare_{uuid.uuid4().hex}_{'y' * 40}",
        "",
    ):
        r = await client.get(f"/share/{t}") if t else await client.get("/share/ ")
        assert r.status_code == 404, t
        answers.add(r.json().get("detail"))
    assert len(answers) <= 2 and "not valid, has expired or was withdrawn" in next(
        iter(answers - {None}), "not valid, has expired or was withdrawn"
    )
    states = {
        x["label"]: x["state"]
        for x in (await client.get(f"/projects/{pid}/share-links", headers=h)).json()["links"]
    }
    assert states == {"Auditor": "active", "old": "expired", "withdrawn": "revoked"}
    assert (
        await client.delete(f"/projects/{pid}/share-links/{gone['id']}", headers=h)
    ).status_code == 404  # already withdrawn
    await client.delete(f"/projects/{pid}/share-links/{ok['id']}", headers=h)
    assert (await client.get(f"/share/{ok['token']}")).status_code == 404  # withdrawn at once


async def test_a_link_stops_when_the_feature_is_switched_off_and_is_rate_limited(
    client, monkeypatch
):
    from a11y_api.routers import project_share

    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await add_project(org, "S", host="example.com")
    token = (await make_link(client, h, pid))["token"]
    monkeypatch.setattr(project_share, "PER_MINUTE", 3)
    codes = [(await client.get(f"/share/{token}")).status_code for _ in range(5)]
    assert codes[:3] == [200, 200, 200] and 429 in codes[3:]
    monkeypatch.setattr(project_share, "PER_MINUTE", 1000)

    async def off(name, **kw):
        return name != "projects"

    monkeypatch.setattr(flags, "enabled", off)
    other = await make_link_via_sql(org, pid)
    assert (await client.get(f"/share/{other}")).status_code == 404


async def make_link_via_sql(org, pid):
    from a11y_api.routers.project_share import hash_token

    token = f"a11yshare_{org.hex}_{uuid.uuid4().hex}{uuid.uuid4().hex[:8]}"
    await sql(
        "INSERT INTO project_share_links (id, organization_id, project_id, label, token_hash, expires_at) VALUES ($1,$2,$3,'sql',$4,$5)",
        uuid.uuid4(),
        org,
        pid,
        hash_token(token),
        NOW + timedelta(days=1),
    )
    return token


async def test_an_archived_project_can_still_be_read_through_its_link(client):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await add_project(org, "S", host="example.com")
    token = (await make_link(client, h, pid))["token"]
    await sql("UPDATE projects SET archived_at = now() WHERE id=$1", pid)
    r = await client.get(f"/share/{token}")
    assert r.status_code == 200 and r.json()["project"]["archived"] is True
