"""Projects, slice A (ADR 0030): who can see a project, who can change it, scans inside a hidden project, and the grouping of
existing audits by the migration."""

import importlib.util
import uuid
from pathlib import Path

import pytest
from a11y_core.db import app_engine, owner_engine, tenant_session
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from .conftest import make_org, sql
from .test_billing import auth

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


async def add_user(org: uuid.UUID, role: str = "STANDARD_USER") -> tuple[uuid.UUID, dict]:
    uid = uuid.uuid4()
    await sql(
        "INSERT INTO users (id, organization_id, email, hashed_password, role, email_verified_at) "
        "VALUES ($1, $2, $3, 'x', $4, now())",
        uid,
        org,
        f"u-{uid.hex[:10]}@example.com",
        role,
    )
    return uid, auth(org, uid, role)


async def add_project(
    org, name="Site", visibility="organisation", members=(), host="example.com", created_by=None
):
    pid = uuid.uuid4()
    ids = [m[0] for m in members]
    await sql(
        "INSERT INTO projects (id, organization_id, name, slug, base_url, host, visibility, member_ids, created_by) "
        "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)",
        pid,
        org,
        name,
        f"{name.lower().replace(' ', '-')}-{pid.hex[:6]}",
        f"https://{host}",
        host,
        visibility,
        ids,
        created_by,
    )
    for uid, role in members:
        await sql(
            "INSERT INTO project_members (id, organization_id, project_id, user_id, role) VALUES ($1, $2, $3, $4, $5)",
            uuid.uuid4(),
            org,
            pid,
            uid,
            role,
        )
    return pid


async def add_scan(
    org,
    project=None,
    created_by=None,
    status="SUCCEEDED",
    url="https://example.com/",
    mode="single",
):
    sid = uuid.uuid4()
    await sql(
        "INSERT INTO scan_jobs (id, organization_id, created_by, start_url, mode, standards, status, project_id, finished_at) "
        "VALUES ($1, $2, $3, $4, $5, ARRAY['WCAG_2_2_AA'], $6, $7, now())",
        sid,
        org,
        created_by,
        url,
        mode,
        status,
        project,
    )
    return sid


async def add_finding(org, scan, severity="serious", rule="image-alt"):
    page = uuid.uuid4()
    await sql(
        "INSERT INTO scan_pages (id, organization_id, scan_id, url, status) VALUES ($1, $2, $3, 'https://example.com/', 'OK')",
        page,
        org,
        scan,
    )
    await sql(
        "INSERT INTO scan_findings (id, organization_id, scan_id, page_id, canonical_rule_id, title, sc, kind, severity, confidence, "
        "engines, xpath, css, tag, html, message, cluster_key, fingerprint) "
        "VALUES ($1, $2, $3, $4, $5, 'Images need text', ARRAY['1.1.1'], 'violation', $6, 'high', ARRAY['axe'], '/a', 'a', 'img', '<img>', 'm', $7, 'f')",
        uuid.uuid4(),
        org,
        scan,
        page,
        rule,
        severity,
        uuid.uuid4().hex[:16],
    )
    return page


async def visible_names(org, user=None, admin=False) -> set[str]:
    async with tenant_session(org, user_id=user, org_admin=admin) as db:
        return {r[0] for r in (await db.execute(text("SELECT name FROM projects"))).all()}


# --- row-level security ---------------------------------------------------------------------------------------------------------
async def test_project_visibility_rule():
    org, admin, _ = await make_org()
    member, _ = await add_user(org)
    outsider, _ = await add_user(org)
    await add_project(org, "Everyone", "organisation")
    await add_project(org, "Named", "members", members=[(member, "contributor")])
    assert await visible_names(org, admin, True) == {
        "Everyone",
        "Named",
    }  # an organisation administrator sees every project
    assert await visible_names(org, member) == {"Everyone", "Named"}
    assert await visible_names(org, outsider) == {
        "Everyone"
    }  # a named-people project is invisible to a non-member
    assert await visible_names(org) == {
        "Everyone"
    }  # no person given: fails closed to organisation-wide only


async def test_a_member_of_one_project_does_not_see_anothers():
    org, _, _ = await make_org()
    a, _ = await add_user(org)
    b, _ = await add_user(org)
    await add_project(org, "Only A", "members", members=[(a, "viewer")])
    await add_project(org, "Only B", "members", members=[(b, "viewer")])
    assert await visible_names(org, a) == {"Only A"}
    assert await visible_names(org, b) == {"Only B"}


async def test_members_of_a_hidden_project_are_hidden_with_it():
    org, _, _ = await make_org()
    a, _ = await add_user(org)
    b, _ = await add_user(org)
    outsider, _ = await add_user(org)
    await add_project(org, "Named", "members", members=[(a, "manager"), (b, "viewer")])
    async with tenant_session(org, user_id=outsider) as db:
        assert (await db.execute(text("SELECT count(*) FROM project_members"))).scalar_one() == 0
    async with tenant_session(org, user_id=a) as db:
        assert (await db.execute(text("SELECT count(*) FROM project_members"))).scalar_one() == 2


async def test_another_organisation_sees_no_projects_or_members():
    org_a, admin_a, _ = await make_org()
    org_b, admin_b, _ = await make_org()
    await add_project(org_a, "A's site", "organisation", members=[(admin_a, "manager")])
    assert await visible_names(org_b, admin_b, True) == set()
    async with tenant_session(org_b, user_id=admin_b, org_admin=True) as db:
        assert (await db.execute(text("SELECT count(*) FROM project_members"))).scalar_one() == 0
        n = (await db.execute(text("UPDATE projects SET name='hijacked'"))).rowcount
        assert n == 0


async def test_only_an_organisation_admin_can_insert_a_project_and_nobody_deletes_one():
    org, _, _ = await make_org()
    user, _ = await add_user(org)
    ins = "INSERT INTO projects (id, organization_id, name, slug) VALUES (gen_random_uuid(), :o, 'x', :s)"
    with pytest.raises(DBAPIError):
        async with tenant_session(org, user_id=user) as db:
            await db.execute(text(ins), {"o": org, "s": "a"})
    async with tenant_session(org, user_id=user, org_admin=True) as db:
        await db.execute(text(ins), {"o": org, "s": "b"})
    with pytest.raises(DBAPIError):
        async with tenant_session(org, user_id=user, org_admin=True) as db:
            await db.execute(text("DELETE FROM projects"))


async def test_the_app_role_cannot_claim_admin_for_another_organisation():
    org_a, admin_a, _ = await make_org()
    org_b, _, _ = await make_org()
    await add_project(org_a, "A's site")
    async with tenant_session(org_b, user_id=admin_a, org_admin=True) as db:
        assert (await db.execute(text("SELECT count(*) FROM projects"))).scalar_one() == 0


# --- creating, listing, reading -------------------------------------------------------------------------------------------------
async def test_only_organisation_admins_create_projects(client):
    org, admin, _ = await make_org()
    user, user_h = await add_user(org)
    body = {"name": "Main site", "url": "https://example.com", "visibility": "organisation"}
    assert (await client.post("/projects", json=body, headers=user_h)).status_code == 403
    r = await client.post("/projects", json=body, headers=auth(org, admin))
    assert r.status_code == 201, r.text
    listing = (await client.get("/projects", headers=user_h)).json()
    assert [p["name"] for p in listing["projects"]] == ["Main site"]
    assert listing["can_create"] is False
    p = listing["projects"][0]
    assert (
        p["role"] == "viewer" and p["host"] == "example.com" and p["url"] == "https://example.com"
    )
    assert p["health"]["attention"] == "none_yet"
    assert (await client.get("/projects", headers=auth(org, admin))).json()["can_create"] is True


async def test_create_validates_the_address_and_makes_unique_slugs(client):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    bad = await client.post("/projects", json={"name": "x", "url": "ftp://example.com"}, headers=h)
    assert bad.status_code == 422 and bad.json()["field"] == "url"
    bare = await client.post(
        "/projects", json={"name": "Docs", "url": "Example.com/docs/"}, headers=h
    )
    assert bare.status_code == 201
    got = (await client.get(f"/projects/{bare.json()['id']}", headers=h)).json()
    assert got["url"] == "https://example.com/docs" and got["host"] == "example.com"
    a = await client.post(
        "/projects", json={"name": "Docs", "url": "https://example.com"}, headers=h
    )
    assert a.json()["slug"] != bare.json()["slug"]
    assert (
        await client.post("/projects", json={"name": "  ", "url": "https://example.com"}, headers=h)
    ).status_code == 422


async def test_a_named_people_project_is_invisible_to_a_non_member_through_the_api(client):
    org, admin, _ = await make_org()
    member, member_h = await add_user(org)
    _, outsider_h = await add_user(org)
    pid = await add_project(org, "Secret", "members", members=[(member, "viewer")])
    assert (await client.get(f"/projects/{pid}", headers=outsider_h)).status_code == 404
    assert (await client.get("/projects", headers=outsider_h)).json()["projects"] == []
    for tail in ("members", "audits", "activity", "overview", "domain", "logo"):
        assert (
            await client.get(f"/projects/{pid}/{tail}", headers=outsider_h)
        ).status_code == 404, tail
    assert (await client.get(f"/projects/{pid}", headers=member_h)).status_code == 200
    assert (await client.get(f"/projects/{pid}", headers=auth(org, admin))).status_code == 200


# --- roles ----------------------------------------------------------------------------------------------------------------------
async def test_roles_decide_who_can_change_a_project(client):
    org, admin, _ = await make_org()
    viewer, viewer_h = await add_user(org)
    contributor, contributor_h = await add_user(org)
    manager, manager_h = await add_user(org)
    pid = await add_project(
        org, "Site", "organisation", members=[(contributor, "contributor"), (manager, "manager")]
    )
    patch = {"name": "Renamed"}
    assert (await client.patch(f"/projects/{pid}", json=patch, headers=viewer_h)).status_code == 403
    assert (
        await client.patch(f"/projects/{pid}", json=patch, headers=contributor_h)
    ).status_code == 403
    assert (
        await client.patch(f"/projects/{pid}", json=patch, headers=manager_h)
    ).status_code == 200
    got = (await client.get(f"/projects/{pid}", headers=viewer_h)).json()
    assert got["name"] == "Renamed" and got["role"] == "viewer"
    # Only administrators archive and restore.
    assert (await client.post(f"/projects/{pid}/archive", headers=manager_h)).status_code == 403
    assert (
        await client.post(f"/projects/{pid}/archive", headers=auth(org, admin))
    ).status_code == 200
    # An archived project is read-only until restored.
    r = await client.patch(f"/projects/{pid}", json=patch, headers=manager_h)
    assert r.status_code == 409 and r.json()["code"] == "project_archived"
    assert (await client.get("/projects", headers=viewer_h)).json()["projects"] == []
    assert (
        len((await client.get("/projects?archived=yes", headers=viewer_h)).json()["projects"]) == 1
    )
    assert (await client.post(f"/projects/{pid}/restore", headers=manager_h)).status_code == 403
    assert (
        await client.post(f"/projects/{pid}/restore", headers=auth(org, admin))
    ).status_code == 200
    assert (
        await client.patch(f"/projects/{pid}", json=patch, headers=manager_h)
    ).status_code == 200


async def test_sharing_with_named_people_changes_who_sees_it(client):
    org, admin, _ = await make_org()
    ah = auth(org, admin)
    a, a_h = await add_user(org)
    b, b_h = await add_user(org)
    pid = (
        await client.post("/projects", json={"name": "S", "url": "https://example.com"}, headers=ah)
    ).json()["id"]
    assert (
        await client.get(f"/projects/{pid}", headers=b_h)
    ).status_code == 200  # organisation-wide at first
    r = await client.put(
        f"/projects/{pid}/members",
        json={"members": [{"user_id": str(a), "role": "contributor"}]},
        headers=ah,
    )
    assert r.status_code == 200 and [m["role"] for m in r.json()["members"]] == ["contributor"]
    assert (
        await client.patch(f"/projects/{pid}", json={"visibility": "members"}, headers=ah)
    ).status_code == 200
    assert (await client.get(f"/projects/{pid}", headers=b_h)).status_code == 404
    got = (await client.get(f"/projects/{pid}", headers=a_h)).json()
    assert got["role"] == "contributor"
    # Member ids used by the visibility rule always match the member rows.
    rows = await sql("SELECT member_ids FROM projects WHERE id=$1", uuid.UUID(pid))
    assert rows[0]["member_ids"] == [a]
    # A contributor cannot change who is in it; someone outside the organisation cannot be added.
    assert (
        await client.put(f"/projects/{pid}/members", json={"members": []}, headers=a_h)
    ).status_code == 403
    other_org, other_user, _ = await make_org()
    r = await client.put(
        f"/projects/{pid}/members",
        json={"members": [{"user_id": str(other_user), "role": "viewer"}]},
        headers=ah,
    )
    assert r.status_code == 422
    # Removing everyone leaves it visible to administrators only.
    await client.put(f"/projects/{pid}/members", json={"members": []}, headers=ah)
    assert (await client.get(f"/projects/{pid}", headers=a_h)).status_code == 404
    assert (await client.get(f"/projects/{pid}", headers=ah)).status_code == 200
    assert (await sql("SELECT member_ids FROM projects WHERE id=$1", uuid.UUID(pid)))[0][
        "member_ids"
    ] == []


async def test_defaults_are_validated_and_saved(client):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await add_project(org)
    ok = {
        "standards": ["WCAG_2_2_AA"],
        "crawl_settings": {"max_depth": 4, "exclude": ["/admin/*"], "politeness_delay_ms": 500},
        "product_info": {"name": "Example", "version": "2.1", "contact": "a11y@example.com"},
        "branding": {"report_title": "Accessibility audit"},
    }
    r = await client.patch(f"/projects/{pid}", json=ok, headers=h)
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["crawl_settings"]["max_depth"] == 4 and got["product_info"]["version"] == "2.1"
    assert (
        await client.patch(f"/projects/{pid}", json={"standards": ["NOPE"]}, headers=h)
    ).status_code == 422
    assert (
        await client.patch(
            f"/projects/{pid}", json={"crawl_settings": {"max_depth": 99}}, headers=h
        )
    ).status_code == 422


async def test_logo_accepts_png_and_jpeg_only(client):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await add_project(org)
    svg = b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>"
    assert (await client.put(f"/projects/{pid}/logo", content=svg, headers=h)).status_code == 422
    assert (
        await client.put(f"/projects/{pid}/logo", content=PNG + b"x" * 300_000, headers=h)
    ).status_code == 422
    assert (await client.put(f"/projects/{pid}/logo", content=PNG, headers=h)).status_code == 204
    got = await client.get(f"/projects/{pid}/logo", headers=h)
    assert got.status_code == 200 and got.headers["content-type"] == "image/png"
    assert got.headers["x-content-type-options"] == "nosniff"
    assert (await client.get(f"/projects/{pid}", headers=h)).json()["has_logo"] is True
    assert (await client.delete(f"/projects/{pid}/logo", headers=h)).status_code == 204
    assert (await client.get(f"/projects/{pid}/logo", headers=h)).status_code == 404


async def test_activity_log_records_changes_and_only_for_people_who_can_see_it(client):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = (
        await client.post("/projects", json={"name": "S", "url": "https://example.com"}, headers=h)
    ).json()["id"]
    await client.patch(f"/projects/{pid}", json={"name": "S2"}, headers=h)
    await client.post(f"/projects/{pid}/archive", headers=h)
    ev = (await client.get(f"/projects/{pid}/activity", headers=h)).json()["events"]
    assert [e["action"] for e in ev] == ["project.archive", "project.update", "project.create"]
    assert ev[0]["actor"]


# --- quick check and scans inside a project ----------------------------------------------------------------------------------------
async def test_scans_in_a_hidden_project_do_not_exist_for_non_members(client):
    org, admin, _ = await make_org()
    member, member_h = await add_user(org)
    _, outsider_h = await add_user(org)
    pid = await add_project(org, "Secret", "members", members=[(member, "viewer")])
    hidden = await add_scan(org, pid)
    await add_finding(org, hidden)
    open_scan = await add_scan(org)
    ids = lambda r: {s["id"] for s in r.json()["scans"]}  # noqa: E731
    assert str(hidden) not in ids(await client.get("/scans", headers=outsider_h))
    assert str(open_scan) in ids(await client.get("/scans", headers=outsider_h))
    assert str(hidden) in ids(await client.get("/scans", headers=member_h))
    assert str(hidden) in ids(await client.get("/scans", headers=auth(org, admin)))
    for tail in ("", "/findings", "/summary", "/reports"):
        r = await client.get(f"/scans/{hidden}{tail}", headers=outsider_h)
        assert r.status_code == 404, tail
        assert (await client.get(f"/scans/{hidden}{tail}", headers=member_h)).status_code == 200, (
            tail
        )
    assert (
        await client.post(
            f"/scans/{hidden}/reports", json={"kind": "audit_pdf"}, headers=outsider_h
        )
    ).status_code == 404
    assert (await client.get(f"/scans/{open_scan}", headers=outsider_h)).status_code == 200


async def test_save_to_project(client):
    org, admin, _ = await make_org()
    contributor, c_h = await add_user(org)
    viewer, v_h = await add_user(org)
    stranger, s_h = await add_user(org)
    pid = await add_project(org, "Site", "organisation", members=[(contributor, "contributor")])
    mine = await add_scan(org, None, contributor)
    theirs = await add_scan(org, None, stranger)
    body = {"project_id": str(pid)}
    # A viewer of the project cannot add to it; nobody can save someone else's check; an administrator can.
    assert (
        await client.patch(f"/scans/{await add_scan(org, None, viewer)}", json=body, headers=v_h)
    ).status_code == 403
    assert (await client.patch(f"/scans/{theirs}", json=body, headers=c_h)).status_code == 403
    r = await client.patch(f"/scans/{mine}", json=body, headers=c_h)
    assert r.status_code == 200, r.text
    assert (await client.get(f"/scans/{mine}", headers=c_h)).json()["project_id"] == str(pid)
    again = await client.patch(f"/scans/{mine}", json=body, headers=c_h)
    assert again.status_code == 409 and again.json()["code"] == "already_in_project"
    assert (
        await client.patch(f"/scans/{theirs}", json=body, headers=auth(org, admin))
    ).status_code == 200
    audits = (await client.get(f"/projects/{pid}/audits", headers=v_h)).json()
    assert audits["total"] == 2
    ev = (await client.get(f"/projects/{pid}/activity", headers=c_h)).json()["events"]
    assert [e["action"] for e in ev].count("project.scan_saved") == 2


async def test_cannot_save_into_a_project_you_cannot_see_or_that_is_archived(client):
    org, admin, _ = await make_org()
    user, h = await add_user(org)
    hidden = await add_project(org, "Hidden", "members")
    scan = await add_scan(org, None, user)
    r = await client.patch(f"/scans/{scan}", json={"project_id": str(hidden)}, headers=h)
    assert r.status_code == 404
    arch = await add_project(org, "Old", "organisation", members=[(user, "manager")])
    await sql("UPDATE projects SET archived_at = now() WHERE id=$1", arch)
    r = await client.patch(f"/scans/{scan}", json={"project_id": str(arch)}, headers=h)
    assert r.status_code == 409


async def test_overview_and_list_health_come_from_the_latest_audit(client):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await add_project(org)
    assert (await client.get(f"/projects/{pid}/overview", headers=h)).json()["next_step"][
        "code"
    ] == "first_audit"
    scan = await add_scan(org, pid)
    await add_finding(org, scan, "critical")
    await add_finding(org, scan, "serious", "label")
    item = (await client.get("/projects", headers=h)).json()["projects"][0]
    assert item["health"]["attention"] == "critical"
    assert item["health"]["issues"] == {
        "critical": 1,
        "serious": 1,
        "moderate": 0,
        "minor": 0,
        "total": 2,
    }
    assert item["audit_count"] == 1 and item["health"]["last_audit_id"] == str(scan)
    ov = (await client.get(f"/projects/{pid}/overview", headers=h)).json()
    assert ov["trend"][0]["violations"] == 2 and len(ov["top_issues"]) == 2
    assert ov["top_issues"][0]["severity"] == "critical"
    assert ov["next_step"]["code"] == "verify_domain"  # the host is not verified yet
    assert "not a statement of conformance" in ov["disclaimer"]


async def test_domain_status_reuses_domain_verification(client):
    org, admin, _ = await make_org()
    manager, m_h = await add_user(org)
    viewer, v_h = await add_user(org)
    pid = await add_project(
        org, "Site", "organisation", members=[(manager, "manager")], host="www.example.com"
    )
    d = (await client.get(f"/projects/{pid}/domain", headers=auth(org, admin))).json()
    assert d["registered"] is False and d["can_verify"] is True
    await sql(
        "INSERT INTO verified_domains (id, organization_id, host, token) VALUES ($1, $2, 'example.com', 'a11y-tok')",
        uuid.uuid4(),
        org,
    )
    got = (
        await client.get(f"/projects/{pid}/domain", headers=m_h)
    ).json()  # www and bare host are the same site
    assert got["registered"] and not got["verified"] and got["can_verify"] is False
    assert got["instructions"]["file"]["content"] == "a11y-tok"
    assert "instructions" not in (await client.get(f"/projects/{pid}/domain", headers=v_h)).json()
    await sql("UPDATE verified_domains SET verified_at = now() WHERE organization_id=$1", org)
    assert (await client.get(f"/projects/{pid}/domain", headers=v_h)).json()["verified"] is True


async def test_the_projects_flag_switches_the_feature_off(client, monkeypatch):
    from a11y_core import flags

    org, admin, _ = await make_org()

    async def off(name, **kw):
        return name != "projects"

    monkeypatch.setattr(flags, "enabled", off)
    r = await client.get("/projects", headers=auth(org, admin))
    assert r.status_code == 403 and r.json()["code"] == "feature_disabled"


# --- the migration's grouping of existing audits ----------------------------------------------------------------------------------
def _migration():
    path = Path(__file__).resolve().parents[1] / "alembic/versions/0028_projects.py"
    spec = importlib.util.spec_from_file_location("migration_0028", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


async def _group(orgs):
    mig = _migration()
    async with owner_engine().begin() as conn:
        tables = ("organizations", "users", "scan_jobs", "projects")
        for t in tables:
            await conn.execute(text(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY"))
        await conn.run_sync(lambda c: mig.group_existing_audits(c, orgs))
        for t in tables:
            await conn.execute(text(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY"))


async def test_migration_groups_existing_audits_by_site():
    org1, user1, _ = await make_org()
    org2, _, _ = await make_org()
    already = await add_project(org1, "Existing", host="kept.example")
    kept = await add_scan(org1, already, url="https://kept.example/")
    a1 = await add_scan(org1, None, user1, url="https://a.example/")
    a2 = await add_scan(
        org1, None, None, url="HTTPS://WWW.A.EXAMPLE/page?x=1#top"
    )  # same site: case and www are ignored
    c1 = await add_scan(
        org1, None, None, url="https://c.example/", mode="crawl"
    )  # a single crawl is a project
    b1 = await add_scan(
        org1, None, None, url="https://b.example/"
    )  # one one-page audit: Quick checks
    odd = await add_scan(org1, None, None, url="not a web address")
    other = await add_scan(
        org2, None, None, url="https://a.example/"
    )  # another organisation is never merged in
    before = await sql(
        "SELECT count(*) n FROM scan_jobs WHERE organization_id = ANY($1)", [org1, org2]
    )

    await _group([org1, org2])

    async def project_of(scan):
        r = await sql(
            "SELECT p.name, p.slug, p.base_url, p.host, p.visibility, p.organization_id FROM scan_jobs j "
            "JOIN projects p ON p.id = j.project_id WHERE j.id=$1",
            scan,
        )
        return r[0] if r else None

    assert (await sql("SELECT project_id FROM scan_jobs WHERE id=$1", kept))[0][
        "project_id"
    ] == already
    p1, p2 = await project_of(a1), await project_of(a2)
    assert p1["name"] == "a.example" and p1["visibility"] == "organisation"
    assert (await sql("SELECT project_id FROM scan_jobs WHERE id=$1", a1))[0] == (
        await sql("SELECT project_id FROM scan_jobs WHERE id=$1", a2)
    )[0]
    assert p1["base_url"] == "https://a.example" and p2["base_url"] == p1["base_url"]
    assert (await project_of(c1))["name"] == "c.example"
    for q in (b1, odd):
        assert (await project_of(q))["slug"] == "quick-checks"
    quick = await sql(
        "SELECT count(*) n FROM projects WHERE organization_id=$1 AND slug='quick-checks'", org1
    )
    assert quick[0]["n"] == 1
    o = await project_of(other)
    assert (
        o["slug"] == "quick-checks" and o["organization_id"] == org2
    )  # a lone check in another organisation
    # Nothing was deleted, nothing is left without a project, and running it again changes nothing.
    after = await sql(
        "SELECT count(*) n FROM scan_jobs WHERE organization_id = ANY($1)", [org1, org2]
    )
    assert after == before
    assert (
        await sql(
            "SELECT count(*) n FROM scan_jobs WHERE organization_id = ANY($1) AND project_id IS NULL",
            [org1, org2],
        )
    )[0]["n"] == 0
    count = (
        await sql("SELECT count(*) n FROM projects WHERE organization_id = ANY($1)", [org1, org2])
    )[0]["n"]
    await _group([org1, org2])
    assert (
        await sql("SELECT count(*) n FROM projects WHERE organization_id = ANY($1)", [org1, org2])
    )[0]["n"] == count


async def test_the_app_role_is_still_bound_by_row_security_after_the_migration_toggle():
    async with app_engine().connect() as c:
        flags = (
            await c.execute(
                text(
                    "SELECT relforcerowsecurity FROM pg_class WHERE relname IN ('projects','project_members','scan_jobs','users','organizations')"
                )
            )
        ).all()
    assert flags and all(f[0] for f in flags)


async def test_audits_list_separates_failures_from_items_to_review(client):
    """The Overview counts failures; the audit list gives failures, items to review and best-practice notes as separate numbers, so a
    scan's grand total (which includes all three) is never shown next to a figure that means something else."""
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await add_project(org)
    scan = await add_scan(org, pid)
    page_id = await add_finding(org, scan, "serious")
    for kind, n in (("needs_review", 3), ("best_practice", 2)):
        for _ in range(n):
            await sql(
                "INSERT INTO scan_findings (id, organization_id, scan_id, page_id, canonical_rule_id, title, sc, kind, severity, confidence, "
                "engines, xpath, css, tag, html, message, cluster_key, fingerprint) "
                "VALUES ($1, $2, $3, $4, 'r', 't', ARRAY[]::varchar[], $5, 'minor', 'low', ARRAY['axe'], '/a', 'a', 'p', '<p>', 'm', 'k', 'f')",
                uuid.uuid4(), org, scan, page_id, kind,
            )  # fmt: skip
    audit = (await client.get(f"/projects/{pid}/audits", headers=h)).json()["scans"][0]
    assert (audit["failures"], audit["to_review"], audit["best_practice"]) == (1, 3, 2)
    overview = (await client.get(f"/projects/{pid}/overview", headers=h)).json()
    assert overview["trend"][0]["violations"] == audit["failures"]  # the two tabs agree
