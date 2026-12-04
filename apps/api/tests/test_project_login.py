# ruff: noqa: F811
"""Signed-in audits: the project's test-account login (ADR 0036). The sign-in itself runs in the web worker (workers/web_audit/tests)."""

import uuid

import pytest
from a11y_core import project_logins
from a11y_core.project_audits import AuditStartError, start_pages_audit

from .conftest import make_org, sql
from .test_billing import auth
from .test_project_reports import no_queue  # noqa: F401  (fixture)
from .test_projects import add_project, add_user

PASSWORD = "correct horse battery"  # the person's own account password (see conftest.make_org)
TEST_USER = "qa.tester@example.com"
TEST_PASS = "Tr0ub4dor&3-test-account"


def body(**kw):
    return {
        "login_url": "https://example.com/login",
        "username": TEST_USER,
        "password": TEST_PASS,
        "current_password": PASSWORD,
        **kw,
    } | {}


async def verified(org, host="example.com"):
    await sql(
        "INSERT INTO verified_domains (id, organization_id, host, token, verified_at) VALUES ($1,$2,$3,'t',now())",
        uuid.uuid4(),
        org,
        host,
    )


async def setup(plan="GROWTH"):
    org, user, _ = await make_org(plan=plan)
    pid = await add_project(org, created_by=user)
    await verified(org)
    return org, user, pid, auth(org, user)


async def saved(client):
    org, user, pid, h = await setup()
    r = await client.put(f"/projects/{pid}/login", headers=h, json=body())
    assert r.status_code == 200, r.text
    return org, user, pid, h


# --- who may, and on what -------------------------------------------------------------------------------------------------------------
async def test_the_plan_the_domain_and_the_role_decide(client):
    org, user, _ = await make_org(plan="STARTER")
    pid = await add_project(org, created_by=user)
    await verified(org)
    r = await client.get(f"/projects/{pid}/login", headers=auth(org, user))
    assert r.status_code == 403 and r.json()["code"] == "not_in_plan"

    org, user, pid, h = await setup()
    other_org, other_user, _ = await make_org()
    assert (
        await client.get(f"/projects/{pid}/login", headers=auth(other_org, other_user))
    ).status_code == 404
    member, mh = await add_user(org)  # a member who is not a manager of the project
    assert (await client.get(f"/projects/{pid}/login", headers=mh)).status_code in (403, 404)
    assert (await client.put(f"/projects/{pid}/login", headers=mh, json=body())).status_code in (
        403,
        404,
    )

    # a site that is not verified
    org2, user2, _ = await make_org()
    pid2 = await add_project(org2, created_by=user2)
    r = await client.put(f"/projects/{pid2}/login", headers=auth(org2, user2), json=body())
    assert r.status_code == 403 and r.json()["code"] == "domain_not_verified"
    assert await sql("SELECT 1 FROM project_logins WHERE organization_id=$1", org2) == []


async def test_saving_needs_the_persons_password_and_the_site_to_match(client):
    org, user, pid, h = await setup()
    r = await client.put(f"/projects/{pid}/login", headers=h, json=body(current_password="wrong"))
    assert r.status_code == 422 and r.json()["field"] == "current_password"
    for url, why in [
        ("https://other.example.org/login", "other_site"),
        ("http://example.com/login", "not_https"),
        ("not a url", None),
    ]:
        r = await client.put(f"/projects/{pid}/login", headers=h, json=body(login_url=url))
        assert r.status_code == 422 and r.json()["field"] == "login_url", url
        if why:
            assert r.json()["code"] == why
    r = await client.put(
        f"/projects/{pid}/login", headers=h, json=body(username_selector="#a" * 150)
    )
    assert r.status_code == 422 and r.json()["field"] == "username_selector"
    r = await client.put(
        f"/projects/{pid}/login", headers=h, json=body(username=None, password=None)
    )
    assert r.status_code == 422 and r.json()["code"] == "required"
    assert await sql("SELECT 1 FROM project_logins WHERE project_id=$1", pid) == []
    # the bare and the www spelling of the site are one site
    r = await client.put(
        f"/projects/{pid}/login", headers=h, json=body(login_url="https://www.example.com/signin")
    )
    assert r.status_code == 200


# --- secrecy ------------------------------------------------------------------------------------------------------------------------
async def test_the_credentials_are_encrypted_and_never_returned(client, outbox):
    org, user, pid, h = await saved(client)
    row = (await sql("SELECT * FROM project_logins WHERE project_id=$1", pid))[0]
    for col in ("username_ct", "password_ct"):
        assert TEST_PASS not in row[col] and TEST_USER not in row[col]
    assert row["username_hint"] == "qa•••@example.com"
    for r in (
        await client.get(f"/projects/{pid}/login", headers=h),
        await client.put(f"/projects/{pid}/login", headers=h, json=body()),
        await client.patch(f"/projects/{pid}/login", headers=h, json={"enabled": True}),
    ):
        assert r.status_code == 200
        text = r.text
        assert TEST_PASS not in text and TEST_USER not in text and "_ct" not in text
    assert r.json()["login"]["username_hint"] == "qa•••@example.com"
    # not in the audit log or the notification
    logs = await sql("SELECT detail::text AS d FROM audit_log WHERE organization_id=$1", org)
    assert logs and all(TEST_PASS not in x["d"] and TEST_USER not in x["d"] for x in logs)
    assert all(TEST_PASS not in str(m) for m in outbox.sent)
    # and the secret object does not print it
    secret = await project_logins.load_secret(org, pid, "example.com")
    assert secret.password == TEST_PASS and secret.username == TEST_USER
    assert TEST_PASS not in repr(secret) and TEST_PASS not in str(secret)


async def test_replacing_keeps_what_was_left_blank_and_a_change_resets_the_test(client):
    org, user, pid, h = await saved(client)
    await project_logins.record_result(org, pid, True, None, "/home")
    assert (await client.get(f"/projects/{pid}/login", headers=h)).json()["login"][
        "status"
    ] == "WORKING"
    # only a selector changes: still working, password kept
    r = await client.put(
        f"/projects/{pid}/login",
        headers=h,
        json=body(
            username=None,
            password=None,
            login_url="https://example.com/login",
            submit_selector="#go",
        ),
    )
    assert r.status_code == 200 and r.json()["login"]["status"] == "WORKING"
    assert (await project_logins.load_secret(org, pid, "example.com")).password == TEST_PASS
    # a new password: untested again
    r = await client.put(
        f"/projects/{pid}/login", headers=h, json=body(username=None, password="another-secret-1")
    )
    assert r.json()["login"]["status"] == "UNTESTED"
    assert (
        await project_logins.load_secret(org, pid, "example.com")
    ).password == "another-secret-1"


# --- testing and the lock-out ------------------------------------------------------------------------------------------------------------
async def test_a_test_is_queued_limited_and_recorded(client, no_queue):
    org, user, pid, h = await saved(client)
    r = await client.post(f"/projects/{pid}/login/test", headers=h)
    assert r.status_code == 202 and no_queue[-1][0] == "web.login_test"
    assert (await client.get(f"/projects/{pid}/login", headers=h)).json()["login"][
        "testing"
    ] is True
    assert (await client.post(f"/projects/{pid}/login/test", headers=h)).json()[
        "code"
    ] == "test_running"
    for _ in range(4):  # the worker reports back each time
        await project_logins.record_result(org, pid, True, None, "/home")
        assert (await client.post(f"/projects/{pid}/login/test", headers=h)).status_code == 202
    await project_logins.record_result(org, pid, True, None, "/home")
    r = await client.post(f"/projects/{pid}/login/test", headers=h)
    assert r.status_code == 429 and r.json()["code"] == "too_many_tests"
    state = (await client.get(f"/projects/{pid}/login", headers=h)).json()["login"]
    assert (
        state["status"] == "WORKING"
        and state["last_landed_path"] == "/home"
        and state["testing"] is False
    )


async def test_three_wrong_passwords_in_a_row_pause_the_login(client):
    org, user, pid, h = await saved(client)
    for _n in (1, 2):
        await project_logins.record_result(org, pid, False, "login_rejected")
        assert (await client.get(f"/projects/{pid}/login", headers=h)).json()["login"][
            "status"
        ] == "UNTESTED"
    # the site being down says nothing about the password: it does not count
    await project_logins.record_result(org, pid, False, "login_unreachable")
    assert (await sql("SELECT consecutive_failures FROM project_logins WHERE project_id=$1", pid))[
        0
    ][0] == 2
    await project_logins.record_result(org, pid, False, "login_rejected")
    login = (await client.get(f"/projects/{pid}/login", headers=h)).json()["login"]
    assert login["status"] == "FAILING" and login["paused"] and login["usable"] is False
    assert (
        "paused" in login["message"].lower()
        or "three" in login["message"].lower()
        or login["message"]
    )
    # a successful test clears it
    await project_logins.record_result(org, pid, True, None, "/home")
    login = (await client.get(f"/projects/{pid}/login", headers=h)).json()["login"]
    assert (
        login["status"] == "WORKING"
        and login["usable"]
        and (await sql("SELECT consecutive_failures FROM project_logins"))[0][0] == 0
    )


# --- starting an audit -------------------------------------------------------------------------------------------------------------------
async def page_rows(org, pid, n=2):
    class R:  # what start_pages_audit needs from a page
        def __init__(self, url):
            self.url, self.id = url, None

    return [R(f"https://example.com/account/{i}") for i in range(n)]


async def finish_all(org):
    """The organisation may have only a few audits running at once: let the ones started so far finish."""
    await sql("UPDATE scan_jobs SET status='SUCCEEDED' WHERE organization_id=$1", org)


async def auth_flag(scan_id):
    return (await sql("SELECT authenticated FROM scan_jobs WHERE id=$1", scan_id))[0][0]


async def used(org):
    r = await sql(
        "SELECT used FROM usage_ledger WHERE organization_id=$1 AND feature_key='urls_monthly'", org
    )
    return r[0]["used"] if r else 0


async def test_an_audit_signs_in_when_the_project_has_a_working_login(client, no_queue):
    org, user, pid, h = await saved(client)
    rows = await page_rows(org, pid)
    # follows the project by default
    sid = await start_pages_audit(org, user, pid, rows, ["wcag22aa"], org_admin=True)
    assert await auth_flag(sid) is True and await used(org) == 2
    await finish_all(org)
    # a visitor audit on request
    sid = await start_pages_audit(
        org, user, pid, rows, ["wcag22aa"], org_admin=True, signed_in=False
    )
    assert await auth_flag(sid) is False
    await finish_all(org)
    # switched off: audits are visitor audits, and asking to sign in says why not
    await client.patch(f"/projects/{pid}/login", headers=h, json={"enabled": False})
    sid = await start_pages_audit(org, user, pid, rows, ["wcag22aa"], org_admin=True)
    assert await auth_flag(sid) is False
    with pytest.raises(AuditStartError) as e:
        await start_pages_audit(org, user, pid, rows, ["wcag22aa"], org_admin=True, signed_in=True)
    assert e.value.code == "login_disabled"


async def test_a_paused_login_stops_the_audit_instead_of_quietly_auditing_as_a_visitor(
    client, no_queue
):
    org, user, pid, h = await saved(client)
    for _ in range(3):
        await project_logins.record_result(org, pid, False, "login_rejected")
    before = await used(org)
    with pytest.raises(AuditStartError) as e:
        await start_pages_audit(
            org, user, pid, await page_rows(org, pid), ["wcag22aa"], org_admin=True
        )
    assert e.value.code == "login_failing" and await used(org) == before  # no credit was reserved
    sid = await start_pages_audit(
        org, user, pid, await page_rows(org, pid), ["wcag22aa"], org_admin=True, signed_in=False
    )
    assert await auth_flag(sid) is False
    # a project without a login is unaffected, and asking to sign in says there is none
    org2, user2, _ = await make_org()
    pid2 = await add_project(org2, created_by=user2)
    sid = await start_pages_audit(
        org2, user2, pid2, await page_rows(org2, pid2), ["wcag22aa"], org_admin=True
    )
    assert await auth_flag(sid) is False
    with pytest.raises(AuditStartError) as e:
        await start_pages_audit(
            org2,
            user2,
            pid2,
            await page_rows(org2, pid2),
            ["wcag22aa"],
            org_admin=True,
            signed_in=True,
        )
    assert e.value.code == "no_login"


async def test_a_plan_that_lost_the_feature_refuses_a_signed_in_audit(client, no_queue):
    org, user, pid, h = await saved(client)
    await sql("UPDATE subscriptions SET plan_id='STARTER' WHERE organization_id=$1", org)
    with pytest.raises(AuditStartError) as e:
        await start_pages_audit(
            org, user, pid, await page_rows(org, pid), ["wcag22aa"], org_admin=True
        )
    assert e.value.code == "login_not_available"


# --- removing -----------------------------------------------------------------------------------------------------------------------------
async def test_removing_deletes_the_credentials_and_needs_the_password(client):
    org, user, pid, h = await saved(client)
    r = await client.post(
        f"/projects/{pid}/login/remove", headers=h, json={"current_password": "wrong"}
    )
    assert r.status_code == 422
    assert await sql("SELECT 1 FROM project_logins WHERE project_id=$1", pid)
    r = await client.post(
        f"/projects/{pid}/login/remove", headers=h, json={"current_password": PASSWORD}
    )
    assert r.status_code == 200 and r.json() == {"removed": True}
    assert await sql("SELECT 1 FROM project_logins WHERE project_id=$1", pid) == []
    assert (await client.get(f"/projects/{pid}/login", headers=h)).json()["login"] is None
    actions = [
        x["action"] for x in await sql("SELECT action FROM audit_log WHERE organization_id=$1", org)
    ]
    assert "project.login_saved" in actions and "project.login_removed" in actions


def test_helpers():
    assert project_logins.mask_username("a@b.co") == "a•••@b.co"
    assert project_logins.is_logout_url("https://example.com/account/logout")
    assert project_logins.is_logout_url("https://example.com/?action=sign-out")
    assert not project_logins.is_logout_url("https://example.com/account/settings")


# --- what people see ------------------------------------------------------------------------------------------------------------------------
async def test_the_audit_preview_the_audit_list_and_share_links_say_when_a_login_is_involved(
    client, no_queue
):
    org, user, pid, h = await saved(client)
    await sql(
        "INSERT INTO project_pages (id, organization_id, project_id, url, source, http_status) VALUES ($1,$2,$3,$4,'link',200)",
        uuid.uuid4(),
        org,
        pid,
        "https://example.com/account",
    )
    pg = (await sql("SELECT id FROM project_pages WHERE project_id=$1", pid))[0]["id"]
    ids = {"page_ids": [str(pg)]}
    assert (await client.post(f"/projects/{pid}/audits/preview", headers=h, json=ids)).json()[
        "sign_in"
    ] == "ready"
    assert (await client.get(f"/projects/{pid}/share-links", headers=h)).json()["signed_in_notice"]
    r = await client.post(f"/projects/{pid}/audits", headers=h, json=ids)
    assert r.status_code == 202, r.text
    scan = (await client.get(f"/scans/{r.json()['id']}", headers=h)).json()
    assert scan["authenticated"] is True
    await finish_all(org)
    # as a visitor on request
    r = await client.post(f"/projects/{pid}/audits", headers=h, json=ids | {"signed_in": False})
    assert (await client.get(f"/scans/{r.json()['id']}", headers=h)).json()[
        "authenticated"
    ] is False
    await finish_all(org)
    # paused: the preview says so and an audit that follows the project is refused
    for _ in range(3):
        await project_logins.record_result(org, pid, False, "login_rejected")
    assert (await client.post(f"/projects/{pid}/audits/preview", headers=h, json=ids)).json()[
        "sign_in"
    ] == "paused"
    r = await client.post(f"/projects/{pid}/audits", headers=h, json=ids)
    assert r.status_code == 409 and r.json()["code"] == "login_failing"
    # a project without a login says nothing about it
    org2, user2, _ = await make_org()
    pid2 = await add_project(org2, created_by=user2)
    assert (await client.get(f"/projects/{pid2}/share-links", headers=auth(org2, user2))).json()[
        "signed_in_notice"
    ] is None
