# ruff: noqa: F811  (fixtures imported from other test modules are redefined as test arguments)
"""Scheduled re-audits (ADR 0034): claiming, credits, what makes a run skip, who can change a schedule, and what each run changed."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from a11y_core import notify
from a11y_core.project_schedules import advance, run_due_schedules, run_schedule_now

from .conftest import make_org, sql
from .test_billing import auth
from .test_project_issues import BTN, IMG, by_rule
from .test_project_reports import no_queue  # noqa: F401  (fixture)
from .test_projects import add_project, add_user

NOW = datetime.now(UTC)


@pytest.fixture
def told(monkeypatch):
    sent = []

    async def capture(event, *, org_id, recipients, variables, dedupe_key):
        sent.append((event, recipients, variables))
        return []

    monkeypatch.setattr(notify, "emit", capture)
    return sent


async def page(org, pid, path, http_status=200, **cols):
    pg = uuid.uuid4()
    await sql(
        "INSERT INTO project_pages (id, organization_id, project_id, url, source, http_status, error_code) VALUES ($1,$2,$3,$4,'link',$5,$6)",
        pg, org, pid, f"https://example.com{path}", "link" and http_status, cols.get("error_code"),
    )  # fmt: skip
    return pg


async def make(client, h, pid, ids, **kw):
    body = {"name": "Key pages", "frequency": "weekly", "page_ids": [str(i) for i in ids]} | kw
    return await client.post(f"/projects/{pid}/schedules", json=body, headers=h)


async def due(sid, minutes_ago=5):
    await sql(
        "UPDATE project_schedules SET next_run_at = now() - make_interval(mins => $2) WHERE id=$1",
        uuid.UUID(sid),
        minutes_ago,
    )


async def used(org):
    r = await sql(
        "SELECT used FROM usage_ledger WHERE organization_id=$1 AND feature_key='urls_monthly'", org
    )
    return r[0]["used"] if r else 0


# --- timing -------------------------------------------------------------------------------------------------------------------------------
def test_the_next_run_keeps_the_rhythm_and_does_not_make_up_missed_runs():
    t = datetime(2026, 1, 31, 3, 0, tzinfo=UTC)
    assert advance(t, "daily", t + timedelta(hours=1)) == t + timedelta(days=1)
    assert advance(t, "weekly", t + timedelta(days=15)) == t + timedelta(
        weeks=3
    )  # three weeks have passed: the next one in line, not three catch-up runs
    assert advance(t, "monthly", t + timedelta(minutes=1)) == datetime(
        2026, 2, 28, 3, 0, tzinfo=UTC
    )  # the last day of a shorter month
    assert advance(
        datetime(2026, 12, 15, 3, tzinfo=UTC), "monthly", datetime(2026, 12, 16, tzinfo=UTC)
    ) == datetime(2027, 1, 15, 3, tzinfo=UTC)
    assert advance(t + timedelta(days=1), "daily", t) == t + timedelta(
        days=1
    )  # not due yet: unchanged


# --- setting one up -----------------------------------------------------------------------------------------------------------------------
async def test_a_schedule_keeps_only_pages_that_can_be_audited_and_has_limits(client):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await add_project(org, "S", host="example.com")
    good, gone = await page(org, pid, "/a"), await page(org, pid, "/b", 404, error_code="http_404")
    r = await make(client, h, pid, [good, gone])
    assert r.status_code == 201, r.text
    assert r.json()["pages"] == 1 and r.json()["pages_left_out"] == 1
    assert (await make(client, h, pid, [gone])).status_code == 422
    assert (
        await make(client, h, pid, [good], first_run_at=(NOW - timedelta(days=1)).isoformat())
    ).status_code == 422
    assert (await make(client, h, pid, [good], name="  ")).status_code == 422
    for i in range(4):
        assert (await make(client, h, pid, [good], name=f"S{i}")).status_code == 201
    over = await make(client, h, pid, [good], name="sixth")
    assert over.status_code == 409 and over.json()["code"] == "too_many_schedules"
    listing = (await client.get(f"/projects/{pid}/schedules", headers=h)).json()["schedules"]
    assert (
        len(listing) == 5
        and listing[0]["frequency"] == "weekly"
        and listing[0]["next_run_at"]
        and listing[0]["created_by"]
    )


async def test_roles_and_ownership(client):
    org, admin, _ = await make_org()
    viewer, viewer_h = await add_user(org)
    mine, mine_h = await add_user(org)
    other, other_h = await add_user(org)
    manager, manager_h = await add_user(org)
    _, outsider_h = await add_user(org)
    pid = await add_project(
        org,
        "S",
        "members",
        [(viewer, "viewer"), (mine, "contributor"), (other, "contributor"), (manager, "manager")],
        host="example.com",
    )
    pg = await page(org, pid, "/a")
    assert (await make(client, viewer_h, pid, [pg])).status_code == 403
    assert (
        await client.get(f"/projects/{pid}/schedules", headers=viewer_h)
    ).status_code == 200  # viewers can read them
    assert (await make(client, outsider_h, pid, [pg])).status_code == 404
    sid = (await make(client, mine_h, pid, [pg])).json()["id"]
    assert (
        await client.patch(
            f"/projects/{pid}/schedules/{sid}", json={"enabled": False}, headers=other_h
        )
    ).status_code == 403  # a colleague's schedule
    assert (
        await client.patch(
            f"/projects/{pid}/schedules/{sid}", json={"enabled": False}, headers=mine_h
        )
    ).status_code == 200
    assert (
        await client.patch(
            f"/projects/{pid}/schedules/{sid}", json={"name": "Renamed"}, headers=manager_h
        )
    ).status_code == 200  # a manager may
    assert (
        await client.delete(f"/projects/{pid}/schedules/{sid}", headers=other_h)
    ).status_code == 403
    assert (
        await client.delete(f"/projects/{pid}/schedules/{sid}", headers=mine_h)
    ).status_code == 204
    assert (await client.get(f"/projects/{pid}/schedules", headers=mine_h)).json()[
        "schedules"
    ] == []


# --- running ----------------------------------------------------------------------------------------------------------------------------------
async def test_a_due_schedule_starts_an_audit_of_its_pages_and_moves_to_its_next_time(client):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await add_project(org, "S", host="example.com")
    pages = [await page(org, pid, f"/p{i}") for i in range(3)]
    sid = (await make(client, h, pid, pages, frequency="daily")).json()["id"]
    await run_due_schedules()  # its first run is an hour away, so it is not claimed
    assert (await sql("SELECT count(*) n FROM scan_jobs WHERE schedule_id=$1", uuid.UUID(sid)))[0][
        "n"
    ] == 0
    await due(sid)
    out = await run_due_schedules()
    assert out["started"] >= 1
    job = await sql(
        "SELECT id, mode, max_pages, status, created_by, project_id FROM scan_jobs WHERE schedule_id=$1",
        uuid.UUID(sid),
    )
    assert (
        len(job) == 1
        and job[0]["mode"] == "pages"
        and job[0]["max_pages"] == 3
        and job[0]["status"] == "QUEUED"
        and job[0]["created_by"] == admin
    )
    assert await used(org) == 3  # reserved now, kept per page audited when it ends
    urls = [
        r["url"]
        for r in await sql(
            "SELECT url FROM scan_job_pages WHERE scan_id=$1 ORDER BY position", job[0]["id"]
        )
    ]
    assert urls == [f"https://example.com/p{i}" for i in range(3)]
    s = (
        await sql(
            "SELECT next_run_at, last_run_at, last_scan_id, last_error, runs FROM project_schedules WHERE id=$1",
            uuid.UUID(sid),
        )
    )[0]
    assert (
        s["next_run_at"] > NOW
        and s["last_scan_id"] == job[0]["id"]
        and s["last_error"] is None
        and s["runs"] == 1
    )
    again = await run_due_schedules()
    assert again["started"] == 0  # the same run is never started twice
    assert (await sql("SELECT count(*) n FROM scan_jobs WHERE schedule_id=$1", uuid.UUID(sid)))[0][
        "n"
    ] == 1


async def test_a_switched_off_schedule_does_not_run_and_switching_on_waits_a_little(client):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await add_project(org, "S", host="example.com")
    sid = (await make(client, h, pid, [await page(org, pid, "/a")])).json()["id"]
    await client.patch(f"/projects/{pid}/schedules/{sid}", json={"enabled": False}, headers=h)
    await due(sid)
    await run_due_schedules()
    assert (await sql("SELECT count(*) n FROM scan_jobs WHERE schedule_id=$1", uuid.UUID(sid)))[0][
        "n"
    ] == 0
    r = await client.patch(f"/projects/{pid}/schedules/{sid}", json={"enabled": True}, headers=h)
    assert r.status_code == 200
    nxt = (await sql("SELECT next_run_at FROM project_schedules WHERE id=$1", uuid.UUID(sid)))[0][
        "next_run_at"
    ]
    assert nxt > NOW + timedelta(
        minutes=4
    )  # not an immediate surprise run for a schedule that was due while it was off


async def test_a_run_that_cannot_start_is_skipped_recorded_and_the_person_is_told(client, told):
    org, admin, email = await make_org(plan="TRIAL", trial_days=5)  # 10 credits
    h = auth(org, admin)
    pid = await add_project(org, "Main site", host="example.com")
    pages = [await page(org, pid, f"/p{i}") for i in range(4)]
    sid = (await make(client, h, pid, pages, name="Weekly key pages")).json()["id"]
    await sql(
        "INSERT INTO usage_ledger (organization_id, feature_key, period_start, used) VALUES ($1,'urls_monthly',date_trunc('month', now())::date,8) ON CONFLICT (organization_id, feature_key, period_start) DO UPDATE SET used=8",
        org,
    )
    await due(sid)
    out = await run_due_schedules()
    assert out["skipped"] >= 1
    s = (
        await sql(
            "SELECT last_error, last_scan_id, runs, next_run_at FROM project_schedules WHERE id=$1",
            uuid.UUID(sid),
        )
    )[0]
    assert (
        "needs 4 credits and you have 2 left this month" in s["last_error"]
        and s["last_scan_id"] is None
        and s["runs"] == 0
        and s["next_run_at"] > NOW
    )
    assert await used(org) == 8  # nothing was charged
    skipped = [x for x in told if x[0] == "project.schedule_skipped"]
    assert (
        len(skipped) == 1
        and skipped[0][1] == [email]
        and skipped[0][2]["schedule"] == "Weekly key pages"
        and skipped[0][2]["project"] == "Main site"
    )
    listing = (await client.get(f"/projects/{pid}/schedules", headers=h)).json()["schedules"][0]
    assert listing["last_error"] and listing["last_audit"] is None


async def test_runs_are_skipped_when_the_person_the_pages_or_the_project_are_gone(client, told):
    org, admin, _ = await make_org()
    contrib, contrib_h = await add_user(org)
    pid = await add_project(
        org, "S", "organisation", [(contrib, "contributor")], host="example.com"
    )
    arch = await add_project(org, "Old", host="old.com")
    pg = [await page(org, pid, "/a"), await page(org, pid, "/b")]
    sid = (await make(client, contrib_h, pid, pg)).json()["id"]
    # pages that disappeared: the rest are audited and the note says so
    await sql("UPDATE project_pages SET removed_at=now() WHERE id=$1", pg[1])
    await due(sid)
    await run_due_schedules()
    s = (
        await sql(
            "SELECT last_error, last_scan_id FROM project_schedules WHERE id=$1", uuid.UUID(sid)
        )
    )[0]
    assert s["last_scan_id"] and "1 chosen page was left out" in s["last_error"]
    # no page left
    await sql("UPDATE project_pages SET removed_at=now() WHERE id=$1", pg[0])
    await due(sid)
    await run_due_schedules()
    assert (
        "None of the chosen pages can be audited now"
        in (await sql("SELECT last_error FROM project_schedules WHERE id=$1", uuid.UUID(sid)))[0][
            "last_error"
        ]
    )
    # the person lost their role
    await sql("UPDATE project_pages SET removed_at=NULL WHERE project_id=$1", pid)
    await sql("UPDATE project_members SET role='viewer' WHERE user_id=$1", contrib)
    await due(sid)
    await run_due_schedules()
    assert (
        "can no longer run audits"
        in (await sql("SELECT last_error FROM project_schedules WHERE id=$1", uuid.UUID(sid)))[0][
            "last_error"
        ]
    )
    # an archived project
    await sql("UPDATE project_members SET role='contributor' WHERE user_id=$1", contrib)
    await sql("UPDATE projects SET archived_at=now() WHERE id=$1", pid)
    await due(sid)
    await run_due_schedules()
    assert (await sql("SELECT last_error FROM project_schedules WHERE id=$1", uuid.UUID(sid)))[0][
        "last_error"
    ] == "The project is archived."
    assert len([x for x in told if x[0] == "project.schedule_skipped"]) == 3
    assert arch


async def test_more_than_the_unverified_limit_needs_a_verified_site(client, told):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await add_project(org, "S", host="example.com")
    pages = [await page(org, pid, f"/p{i}") for i in range(7)]
    sid = (await make(client, h, pid, pages)).json()["id"]
    await due(sid)
    await run_due_schedules()
    assert (
        "confirm that you own example.com"
        in (await sql("SELECT last_error FROM project_schedules WHERE id=$1", uuid.UUID(sid)))[0][
            "last_error"
        ]
    )
    await sql(
        "INSERT INTO verified_domains (id, organization_id, host, token, verified_at) VALUES ($1,$2,'example.com','t',now())",
        uuid.uuid4(),
        org,
    )
    await due(sid)
    assert (await run_due_schedules())["started"] >= 1


async def test_run_now_starts_an_audit_without_changing_the_timetable(client):
    org, admin, _ = await make_org(plan="TRIAL", trial_days=5)
    h = auth(org, admin)
    pid = await add_project(org, "S", host="example.com")
    sid = (
        await make(client, h, pid, [await page(org, pid, "/a"), await page(org, pid, "/b")])
    ).json()["id"]
    before = (await sql("SELECT next_run_at FROM project_schedules WHERE id=$1", uuid.UUID(sid)))[
        0
    ]["next_run_at"]
    r = await client.post(f"/projects/{pid}/schedules/{sid}/run", headers=h)
    assert r.status_code == 202 and r.json()["status"] == "QUEUED"
    assert (await sql("SELECT next_run_at FROM project_schedules WHERE id=$1", uuid.UUID(sid)))[0][
        "next_run_at"
    ] == before
    assert await used(org) == 2
    await sql(
        "INSERT INTO usage_ledger (organization_id, feature_key, period_start, used) VALUES ($1,'urls_monthly',date_trunc('month', now())::date,10) ON CONFLICT (organization_id, feature_key, period_start) DO UPDATE SET used=10",
        org,
    )
    no = await client.post(f"/projects/{pid}/schedules/{sid}/run", headers=h)
    assert (
        no.status_code == 409
        and no.json()["code"] == "not_started"
        and "credits" in no.json()["detail"]
    )


# --- what changed since last time -------------------------------------------------------------------------------------------------------------
async def finish(scan_id, url, findings, when):
    """Pretend the audit a schedule started has run: its page and findings, and a finished status."""
    from .test_project_reports import seed

    await sql("DELETE FROM scan_pages WHERE scan_id=$1", scan_id)
    await sql(
        "UPDATE scan_jobs SET status='SUCCEEDED', finished_at=$2, created_at=$2 WHERE id=$1",
        scan_id,
        when,
    )
    await seed(
        await _org_of(scan_id),
        (await sql("SELECT project_id FROM scan_jobs WHERE id=$1", scan_id))[0]["project_id"],
        url=url,
        when=when,
        findings=findings,
        scan=scan_id,
    )


async def _org_of(scan_id):
    return (await sql("SELECT organization_id FROM scan_jobs WHERE id=$1", scan_id))[0][
        "organization_id"
    ]


async def test_each_schedule_shows_what_its_latest_run_changed(client):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await add_project(org, "S", host="example.com")
    pg = await page(org, pid, "/a")
    sid = (await make(client, h, pid, [pg], frequency="daily")).json()["id"]
    await due(sid)
    await run_due_schedules()
    first = (await sql("SELECT last_scan_id FROM project_schedules WHERE id=$1", uuid.UUID(sid)))[
        0
    ]["last_scan_id"]
    await finish(first, "https://example.com/a", [IMG, BTN], NOW - timedelta(days=2))
    got = (await client.get(f"/projects/{pid}/schedules", headers=h)).json()["schedules"][0]
    assert got["last_audit"]["status"] == "SUCCEEDED" and got["changes"] == {
        "new": 2,
        "no_longer_found": 0,
        "found_again": 0,
    }
    await due(sid)
    await run_due_schedules()
    second = (await sql("SELECT last_scan_id FROM project_schedules WHERE id=$1", uuid.UUID(sid)))[
        0
    ]["last_scan_id"]
    assert second != first
    await finish(
        second, "https://example.com/a", [IMG], NOW - timedelta(hours=1)
    )  # the button problem is gone
    got = (await client.get(f"/projects/{pid}/schedules", headers=h)).json()["schedules"][0]
    assert got["changes"] == {"new": 0, "no_longer_found": 1, "found_again": 0} and got["runs"] == 2
    issues = by_rule((await client.get(f"/projects/{pid}/issues", headers=h)).json())
    assert issues["button-name"]["status"] == "fixed" and issues["image-alt"]["status"] == "open"


async def test_run_schedule_now_is_safe_for_a_schedule_that_no_longer_exists():
    org, admin, _ = await make_org()
    out = await run_schedule_now(org, uuid.uuid4())
    assert out.scan_id is None and out.error
