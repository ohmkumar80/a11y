# ruff: noqa: F811  (fixtures imported from other test modules are redefined as test arguments)
"""Slice D (ADR 0033): which results a report covers, what the consolidated report says about them, the three formats through their gates,
the project VPAT and its sign-off rule, and who can see any of it."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from a11y_core.db import tenant_session
from a11y_core.project_reports import ScopeError, resolve_scope
from a11y_documents.project_data import load_project_report
from a11y_documents.tasks import render_report
from sqlalchemy import text

from .conftest import make_org, sql
from .test_billing import auth
from .test_projects import add_project, add_scan, add_user

NOW = datetime.now(UTC)


@pytest.fixture(autouse=True)
def no_queue(monkeypatch):
    """Reports are rendered by the tests themselves; nothing may reach a real worker that happens to share the queue."""
    from a11y_core.celery_app import celery_app

    sent = []
    monkeypatch.setattr(
        celery_app,
        "send_task",
        lambda name, args=None, queue=None, **kw: sent.append((name, args, queue)),
    )
    return sent


PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d4944415478da63f8cfc0f01f0005000201a7f1ef9d0000000049454e44ae426082"
)


async def seed(
    org,
    project,
    *,
    url,
    when=None,
    status="SUCCEEDED",
    findings=(),
    scan=None,
    engines=None,
    title=None,
):
    """One audited page (a result) with findings: each is (rule, key, severity, sc, kind). Returns (scan_id, page_id)."""
    when = when or NOW
    if scan is None:
        scan = await add_scan(org, project, url=url)
        await sql(
            "UPDATE scan_jobs SET status=$2, finished_at=$3, created_at=$3, engine_versions=$4::jsonb, rules_version='2026-11-27.1' WHERE id=$1",
            scan, status, when, engines or '{"axe": "4.14.1"}',
        )  # fmt: skip
    page = uuid.uuid4()
    await sql(
        "INSERT INTO scan_pages (id, organization_id, scan_id, url, status, title, scanned_at) VALUES ($1,$2,$3,$4,'OK',$5,$6)",
        page, org, scan, url, title or url.rsplit("/", 1)[-1] or "Home", when,
    )  # fmt: skip
    for rule, key, sev, sc, kind in findings:
        await sql(
            "INSERT INTO scan_findings (id, organization_id, scan_id, page_id, canonical_rule_id, title, sc, kind, severity, confidence, engines, covering, "
            "xpath, css, tag, html, message, cluster_key, fingerprint) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,'high',ARRAY['axe','ibm'],ARRAY['axe','ibm','htmlcs'],"
            "'/html/body/x', 'x', 'img', $10, 'm', $11, 'f')",
            uuid.uuid4(), org, scan, page, rule, f"Problem {rule}", sc, kind, sev, f"<img data-r='{rule}'>", key,
        )  # fmt: skip
    return scan, page


IMG = ("image-alt", "k-img", "critical", ["1.1.1"], "violation")
BTN = ("button-name", "k-btn", "serious", ["4.1.2"], "violation")
REV = ("color-contrast", "k-con", "moderate", ["1.4.3"], "needs_review")


async def project_with_results(org):
    pid = await add_project(org, "Main site", host="example.com")
    await sql("UPDATE projects SET base_url='https://example.com' WHERE id=$1", pid)
    a, _ = await seed(
        org,
        pid,
        url="https://example.com/",
        when=NOW - timedelta(days=40),
        findings=[IMG, BTN, REV],
    )
    b, _ = await seed(
        org, pid, url="https://example.com/about", when=NOW - timedelta(days=2), findings=[IMG]
    )
    return pid, a, b


async def run_report(client, h, org, pid, kind, scope, **kw):
    r = await client.post(
        f"/projects/{pid}/reports", json={"kind": kind, "scope": scope, **kw}, headers=h
    )
    assert r.status_code == 202, r.text
    rid = uuid.UUID(r.json()["id"])
    return rid, await render_report(org, rid)


# --- scope ---------------------------------------------------------------------------------------------------------------------------
async def test_the_scopes_choose_the_right_results():
    org, admin, _ = await make_org()
    pid = await add_project(org, "S", host="example.com")
    old, _ = await seed(
        org, pid, url="https://example.com/a", when=NOW - timedelta(days=20), findings=[IMG]
    )
    _, p_old_b = await seed(
        org, pid, url="https://example.com/b", when=NOW - timedelta(days=20), scan=old
    )
    new, p_new_a = await seed(
        org, pid, url="https://example.com/a", when=NOW - timedelta(days=1), findings=[BTN]
    )
    pp = uuid.uuid4()
    await sql(
        "INSERT INTO project_pages (id, organization_id, project_id, url, source) VALUES ($1,$2,$3,'https://example.com/a','link')",
        pp,
        org,
        pid,
    )
    async with tenant_session(org, org_admin=True) as db:
        one = await resolve_scope(db, pid, mode="audit", now=NOW, audit_id=old)
        assert (
            len(one.result_ids) == 2
            and one.scan_ids == [old]
            and one.days is None
            and one.stale == 0
        )
        latest = await resolve_scope(db, pid, mode="latest", now=NOW, days=7)
        assert (
            len(latest.result_ids) == 2 and p_new_a in latest.result_ids
        )  # the newer result of /a replaces the old one
        assert p_old_b in latest.result_ids and set(latest.scan_ids) == {old, new}
        assert latest.stale == 1  # /b was audited 20 days ago: older than 7 days
        assert (await resolve_scope(db, pid, mode="latest", now=NOW, days=30)).stale == 0
        chosen = await resolve_scope(db, pid, mode="pages", now=NOW, page_ids=[pp], days=7)
        assert chosen.result_ids == [p_new_a] and chosen.stale == 0
        assert chosen.first_at and chosen.last_at and chosen.pages_found == 1


async def test_a_scope_that_cannot_be_reported_on_says_why():
    org, admin, _ = await make_org()
    pid = await add_project(org, "S", host="example.com")
    other = await add_project(org, "Other", host="other.com")
    running = await add_scan(org, pid, status="RUNNING")
    foreign, _ = await seed(org, other, url="https://other.com/")
    async with tenant_session(org, org_admin=True) as db:
        for kw, code in (
            ({"mode": "latest"}, "no_results"),
            ({"mode": "audit"}, "bad_scope"),
            ({"mode": "audit", "audit_id": running}, "audit_running"),
            ({"mode": "audit", "audit_id": foreign}, "audit_not_found"),
            ({"mode": "pages", "page_ids": []}, "no_pages_chosen"),
            ({"mode": "latest", "days": 0}, "bad_days"),
            ({"mode": "nonsense"}, "bad_scope"),
        ):
            with pytest.raises(ScopeError) as e:
                await resolve_scope(db, pid, now=NOW, **kw)
            assert e.value.code == code, kw


async def test_a_problem_shows_its_cropped_and_outlined_picture_when_the_page_screenshot_was_saved():
    import io

    from PIL import Image

    org, admin, _ = await make_org()
    pid, a, b = await project_with_results(org)
    buf = io.BytesIO()
    Image.new("RGB", (1280, 1000), (240, 240, 240)).save(buf, "JPEG")
    jpeg = buf.getvalue()
    for pg in await sql("SELECT id, scan_id FROM scan_pages WHERE scan_id = ANY($1)", [a, b]):
        await sql(
            "INSERT INTO page_screenshots (id, organization_id, scan_id, page_id, mime, content, width, height, page_height, truncated, size_bytes) "
            "VALUES ($1,$2,$3,$4,'image/jpeg',$5,1280,1000,1000,false,$6)",
            uuid.uuid4(), org, pg["scan_id"], pg["id"], jpeg, len(jpeg),
        )  # fmt: skip
    await sql(
        'UPDATE scan_findings SET rect = \'{"x": 600, "y": 400, "w": 100, "h": 40}\'::jsonb WHERE canonical_rule_id = \'image-alt\''
    )
    rid = uuid.uuid4()
    ids = [r["id"] for r in await sql("SELECT id FROM scan_pages WHERE scan_id = ANY($1)", [a, b])]
    await sql(
        "INSERT INTO reports (id, organization_id, project_id, kind, standard, scope, scan_ids, result_ids, created_at) "
        "VALUES ($1,$2,$3,'project_pdf','WCAG_2_2_AA', $4::jsonb, $5, $6, $7)",
        rid, org, pid, '{"mode": "latest", "days": 30, "pages_found": 5}', [a, b], ids, NOW,
    )  # fmt: skip
    async with tenant_session(org, org_admin=True) as db:
        rep = (await db.execute(text("SELECT * FROM reports WHERE id=:i"), {"i": rid})).first()
        d = await load_project_report(db, rep, organization="Example Org")
    img = next(i for i in d.issues if i.rule == "image-alt")
    btn = next(i for i in d.issues if i.rule == "button-name")
    assert (
        img.example.shot_b64
        and img.example.shot_w == 480
        and "Screenshot of https://example.com" in img.example.shot_alt
    )
    assert (
        btn.example.shot_b64 is None
    )  # that element has no position, so there is nothing to outline


# --- what the report says -------------------------------------------------------------------------------------------------------------
async def test_each_problem_is_listed_once_with_every_page_it_affects():
    org, admin, _ = await make_org()
    pid, a, b = await project_with_results(org)
    rid = uuid.uuid4()
    ids = [r["id"] for r in await sql("SELECT id FROM scan_pages WHERE scan_id = ANY($1)", [a, b])]
    await sql(
        "INSERT INTO reports (id, organization_id, project_id, kind, standard, scope, scan_ids, result_ids, created_at) "
        "VALUES ($1,$2,$3,'project_pdf','WCAG_2_2_AA', $4::jsonb, $5, $6, $7)",
        rid, org, pid, '{"mode": "latest", "days": 30, "pages_found": 5}', [a, b], ids, NOW,
    )  # fmt: skip
    async with tenant_session(org, org_admin=True) as db:
        rep = (await db.execute(text("SELECT * FROM reports WHERE id=:i"), {"i": rid})).first()
        d = await load_project_report(db, rep, organization="Example Org")
    titles = [i.rule for i in d.issues]
    assert sorted(titles) == ["button-name", "image-alt"] and d.issues_total == 2
    img = next(i for i in d.issues if i.rule == "image-alt")
    assert (
        img.pages == 2
        and img.occurrences == 2
        and sorted(img.page_urls) == ["https://example.com/", "https://example.com/about"]
    )
    assert (
        d.issues[0].rule == "image-alt" and d.issues[0].severity == "critical"
    )  # most severe first
    assert [i.rule for i in d.top_issues] == titles
    assert (d.failures, d.needs_review, d.pages_audited, d.pages_found) == (3, 1, 2, 5)
    assert d.severity_counts == {"critical": 2, "serious": 1, "moderate": 0, "minor": 0}
    assert d.stale_pages == 1 and [p.stale for p in d.appendix] == [
        True,
        False,
    ]  # "/" was audited 40 days ago, the window is 30
    assert [(p.url, p.critical, p.serious, p.to_review) for p in d.appendix] == [
        ("https://example.com/", 1, 1, 1), ("https://example.com/about", 1, 0, 0)]  # fmt: skip
    lines = {c.clause: c for c in d.criteria_lines}
    assert (
        lines["WCAG 1.1.1"].result == "Automated failure found" and lines["WCAG 1.1.1"].pages == 2
    )
    assert lines["WCAG 4.1.2"].pages == 1 and lines["WCAG 1.4.3"].result == "Only items to review"
    assert d.criteria.total == len(d.criteria_lines) and d.change.available is False
    assert "stale" in " ".join(d.narrative)
    assert d.engine_versions == {"axe": "4.14.1"} and d.rules_version == "2026-11-27.1"


async def test_a_report_on_one_audit_shows_what_changed_on_the_pages_both_audits_covered():
    org, admin, _ = await make_org()
    pid = await add_project(org, "S", host="example.com")
    first, _ = await seed(
        org, pid, url="https://example.com/a", when=NOW - timedelta(days=10), findings=[IMG, BTN]
    )
    await seed(org, pid, url="https://example.com/b", when=NOW - timedelta(days=10), scan=first)
    await seed(
        org,
        pid,
        url="https://example.com/only-before",
        when=NOW - timedelta(days=10),
        scan=first,
        findings=[REV],
    )
    second, page = await seed(
        org,
        pid,
        url="https://example.com/a",
        when=NOW - timedelta(days=1),
        findings=[IMG, ("link-name", "k-link", "serious", ["2.4.4"], "violation")],
    )
    rid = uuid.uuid4()
    await sql(
        "INSERT INTO reports (id, organization_id, project_id, kind, standard, scope, scan_ids, result_ids, created_at) VALUES ($1,$2,$3,'project_pdf','WCAG_2_2_AA',$4::jsonb,$5,$6,$7)",
        rid, org, pid, '{"mode": "audit", "pages_found": 3}', [second], [page], NOW,
    )  # fmt: skip
    async with tenant_session(org, org_admin=True) as db:
        rep = (await db.execute(text("SELECT * FROM reports WHERE id=:i"), {"i": rid})).first()
        d = await load_project_report(db, rep, organization="Example Org")
    assert d.change.available
    assert (
        "1 page that both audits covered" in d.change.lines[0]
        and "1 new problem" in d.change.lines[0]
    )
    assert (
        "1 problem no longer reported" in d.change.lines[0]
        and "1 problem still reported" in d.change.lines[0]
    )


# --- the three formats, through their gates -----------------------------------------------------------------------------------------------
async def test_pdf_word_and_csv_are_produced_through_their_gates_and_downloaded(client):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid, a, b = await project_with_results(org)
    await sql("UPDATE projects SET branding=$2::jsonb, product_info=$3::jsonb, logo=$4, logo_mime='image/png' WHERE id=$1", pid,
              '{"report_title": "Website accessibility audit", "organisation_name": "Acme Ltd"}', '{"name": "Acme Web", "version": "3.0", "contact": "a11y@acme.test"}', PNG)  # fmt: skip
    scope = {"mode": "latest", "days": 30}
    out = {}
    for kind, gate in (
        ("project_pdf", "veraPDF PDF/UA-1"),
        ("project_docx", "docx-structure"),
        ("project_csv", "csv-schema"),
    ):
        rid, status = await run_report(client, h, org, pid, kind, scope)
        assert status == "READY", kind
        got = (await client.get(f"/reports/{rid}", headers=h)).json()
        assert (
            got["validation"]["gate"] == gate
            and got["validation"]["passed"]
            and got["project_id"] == str(pid)
            and got["scan_id"] is None
        )
        assert got["scope"]["mode"] == "latest" and got["scope"]["results"] == 2
        dl = await client.get(f"/reports/{rid}/download", headers=h)
        assert (
            dl.status_code == 200
            and "a11y-project-example.com-" in dl.headers["content-disposition"]
        )
        out[kind] = dl.content
    assert out["project_pdf"].startswith(b"%PDF")
    assert out["project_docx"][:2] == b"PK"
    rows = out["project_csv"].decode("utf-8-sig").splitlines()
    assert (
        rows[0].endswith("audited_on,stale_result") and len(rows) == 1 + 4
    )  # three failures and one item to review, one row each
    assert (
        sum(r.endswith(",yes") for r in rows[1:])
        == 3  # the three findings on the page audited 40 days ago
    )  # the two findings on the page audited 40 days ago
    import io

    from docx import Document

    doc = Document(
        io.BytesIO(out["project_docx"])
    )  # the project's branding and product details are on the cover
    words = (
        "\n".join(p.text for p in doc.paragraphs)
        + "\n"
        + "\n".join(c.text for t in doc.tables for r in t.rows for c in r.cells)
    )
    assert (
        doc.paragraphs[0].style.name.startswith("Heading") or doc.inline_shapes
    )  # the logo comes first, then the title
    assert (
        "Website accessibility audit" in words
        and "Acme Ltd" in words
        and "Acme Web" in words
        and "3.0" in words
    )
    listed = (await client.get(f"/projects/{pid}/reports", headers=h)).json()
    assert len(listed) == 3 and {r["kind"] for r in listed} == {
        "project_pdf",
        "project_docx",
        "project_csv",
    }


async def test_asking_for_the_same_report_again_reuses_it_and_the_results_stay_fixed(client):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid, a, b = await project_with_results(org)
    scope = {"mode": "latest", "days": 30}
    first = await client.post(
        f"/projects/{pid}/reports", json={"kind": "project_csv", "scope": scope}, headers=h
    )
    again = await client.post(
        f"/projects/{pid}/reports", json={"kind": "project_csv", "scope": scope}, headers=h
    )
    assert again.json()["reused"] is True and again.json()["id"] == first.json()["id"]
    frozen = (
        await sql("SELECT result_ids FROM reports WHERE id=$1", uuid.UUID(first.json()["id"]))
    )[0]["result_ids"]
    await seed(
        org, pid, url="https://example.com/new-page", findings=[BTN]
    )  # a page audited after the request
    status = await render_report(org, uuid.UUID(first.json()["id"]))
    assert status == "READY", await sql(
        "SELECT error_code, error_detail FROM reports WHERE id=$1", uuid.UUID(first.json()["id"])
    )
    assert (await sql("SELECT result_ids FROM reports WHERE id=$1", uuid.UUID(first.json()["id"])))[
        0
    ]["result_ids"] == frozen
    other = await client.post(
        f"/projects/{pid}/reports", json={"kind": "project_csv", "scope": scope}, headers=h
    )
    assert (
        other.json()["id"] != first.json()["id"]
    )  # now the latest results include the new page, so it is a different report


async def test_a_report_scope_is_checked_before_anything_is_queued(client):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await add_project(org, "S", host="example.com")
    r = await client.post(
        f"/projects/{pid}/reports",
        json={"kind": "project_pdf", "scope": {"mode": "latest"}},
        headers=h,
    )
    assert r.status_code == 422 and r.json()["code"] == "no_results"
    r = await client.post(
        f"/projects/{pid}/reports",
        json={"kind": "project_pdf", "scope": {"mode": "latest"}, "standard": "NOPE"},
        headers=h,
    )
    assert r.status_code in (422,)
    assert (await sql("SELECT count(*) n FROM reports WHERE project_id=$1", pid))[0]["n"] == 0
    pid2, *_ = await project_with_results(org)
    pv = await client.post(
        f"/projects/{pid2}/reports/preview", json={"mode": "latest", "days": 30}, headers=h
    )
    assert (
        pv.status_code == 200
        and pv.json()["results"] == 2
        and pv.json()["stale"] == 1
        and pv.json()["pages_found"] == 0
    )


# --- who can see it -------------------------------------------------------------------------------------------------------------------------
async def test_reports_follow_their_projects_visibility_and_role(client):
    org, admin, _ = await make_org()
    member, member_h = await add_user(org)
    viewer, viewer_h = await add_user(org)
    _, outsider_h = await add_user(org)
    pid = await add_project(
        org, "Secret", "members", [(member, "contributor"), (viewer, "viewer")], host="example.com"
    )
    await seed(org, pid, url="https://example.com/", findings=[IMG])
    scope = {"mode": "latest", "days": 30}
    rid, _ = await run_report(client, member_h, org, pid, "project_csv", scope)
    assert (await client.get(f"/reports/{rid}/download", headers=member_h)).status_code == 200
    assert (
        await client.get(f"/reports/{rid}/download", headers=viewer_h)
    ).status_code == 200  # viewers read reports
    assert (
        await client.post(
            f"/projects/{pid}/reports",
            json={"kind": "project_csv", "scope": scope},
            headers=viewer_h,
        )
    ).status_code == 403
    assert (
        await client.post(f"/projects/{pid}/reports/preview", json=scope, headers=viewer_h)
    ).status_code == 200
    for method, path in (
        ("get", f"/reports/{rid}"),
        ("get", f"/reports/{rid}/download"),
        ("get", f"/projects/{pid}/reports"),
        ("post", f"/projects/{pid}/reports/preview"),
    ):
        r = await (
            client.get(path, headers=outsider_h)
            if method == "get"
            else client.post(path, json=scope, headers=outsider_h)
        )
        assert r.status_code == 404, path
    assert (
        await client.post(
            f"/projects/{pid}/reports",
            json={"kind": "project_csv", "scope": scope},
            headers=outsider_h,
        )
    ).status_code == 404


# --- the project VPAT --------------------------------------------------------------------------------------------------------------------------
async def test_the_project_vpat_is_built_from_every_audited_page_and_keeps_the_sign_off_rule(
    client,
):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid, a, b = await project_with_results(org)
    r = await client.post(
        f"/projects/{pid}/vpat", json={"standard": "WCAG_2_2_AA", "edition": "WCAG"}, headers=h
    )
    assert r.status_code == 201 and r.json()["pages"] == 2 and r.json()["audits"] == 2
    vid = r.json()["id"]
    again = await client.post(
        f"/projects/{pid}/vpat", json={"standard": "WCAG_2_2_AA", "edition": "WCAG"}, headers=h
    )
    assert again.json()["id"] == vid  # one draft per standard and edition
    v = (await client.get(f"/vpats/{vid}", headers=h)).json()
    crit = {c["id"]: c for c in v["criteria"]}
    assert (
        v["project_id"] == str(pid)
        and v["scan_id"] is None
        and v["evidence"] == {"pages": 2, "audits": 2}
    )
    assert (
        crit["1.1.1"]["conformance"] == "Does Not Support"
        and crit["1.1.1"]["failing_pages"] == 2
        and crit["1.1.1"]["scanned_pages"] == 2
    )  # every audited page fails
    assert (
        crit["4.1.2"]["conformance"] == "Partially Supports" and crit["4.1.2"]["failing_pages"] == 1
    )
    assert all(
        c["conformance"] in ("Does Not Support", "Partially Supports", "Not Evaluated")
        for c in v["criteria"]
    )  # automation never says "Supports"
    exp = await client.post(f"/vpats/{vid}/export", json={"format": "pdf"}, headers=h)
    assert (
        exp.status_code == 409 and exp.json()["code"] == "vpat_not_signed_off"
    )  # not before a person signs
    for c in v["criteria"]:
        if c["conformance"] in ("Does Not Support", "Partially Supports"):
            await client.patch(
                f"/vpats/{vid}",
                json={
                    "criteria": [
                        {
                            "id": c["id"],
                            "conformance": c["conformance"],
                            "remarks": "Seen on the audited pages.",
                        }
                    ]
                },
                headers=h,
            )
    so = await client.post(
        f"/vpats/{vid}/signoff",
        json={"name": "Asha Rao", "role": "Accessibility lead", "confirm": True},
        headers=h,
    )
    assert so.status_code == 200, so.text
    for fmt, gate in (("pdf", "veraPDF PDF/UA-1"), ("docx", "docx-structure")):
        e = await client.post(f"/vpats/{vid}/export", json={"format": fmt}, headers=h)
        assert e.status_code == 202, e.text
        rid = uuid.UUID(e.json()["id"])
        assert await render_report(org, rid) == "READY"
        got = (await client.get(f"/reports/{rid}", headers=h)).json()
        assert (
            got["validation"]["gate"] == gate
            and got["project_id"] == str(pid)
            and got["vpat_id"] == vid
        )
        assert (await client.get(f"/reports/{rid}/download", headers=h)).headers[
            "content-disposition"
        ].count("a11y-vpat-example.com-") == 1
    listed = (await client.get(f"/projects/{pid}/reports", headers=h)).json()
    assert {r["kind"] for r in listed} == {"vpat_pdf", "vpat_docx"}
    # Rebuilding from newer results needs the VPAT to be reopened first, and then replaces the drafted rows.
    locked = await client.post(
        f"/projects/{pid}/vpat",
        json={"standard": "WCAG_2_2_AA", "edition": "WCAG", "rebuild": True},
        headers=h,
    )
    assert locked.status_code == 409 and locked.json()["code"] == "vpat_locked"
    await client.post(f"/vpats/{vid}/reopen", headers=h)
    await seed(org, pid, url="https://example.com/third", findings=[BTN])
    rb = await client.post(
        f"/projects/{pid}/vpat",
        json={"standard": "WCAG_2_2_AA", "edition": "WCAG", "rebuild": True},
        headers=h,
    )
    assert rb.status_code == 201 and rb.json()["id"] == vid and rb.json()["pages"] == 3
    assert (await client.get(f"/vpats/{vid}", headers=h)).json()["evidence"]["pages"] == 3
    listing = (await client.get(f"/projects/{pid}/vpats", headers=h)).json()
    assert [(x["status"], x["pages"]) for x in listing] == [("DRAFT", 3)]


async def test_only_administrators_work_on_the_project_vpat_and_hidden_ones_stay_hidden(client):
    org, admin, _ = await make_org()
    member, member_h = await add_user(org)
    _, outsider_h = await add_user(org)
    pid = await add_project(org, "Secret", "members", [(member, "manager")], host="example.com")
    await seed(org, pid, url="https://example.com/", findings=[IMG])
    assert (
        await client.post(
            f"/projects/{pid}/vpat",
            json={"standard": "WCAG_2_2_AA", "edition": "WCAG"},
            headers=member_h,
        )
    ).status_code == 403
    assert (await client.get(f"/projects/{pid}/vpats", headers=member_h)).status_code == 403
    vid = (
        await client.post(
            f"/projects/{pid}/vpat",
            json={"standard": "WCAG_2_2_AA", "edition": "WCAG"},
            headers=auth(org, admin),
        )
    ).json()["id"]
    assert (await client.get(f"/vpats/{vid}", headers=member_h)).status_code == 200
    assert (
        await client.get(f"/vpats/{vid}", headers=outsider_h)
    ).status_code == 404  # a person who cannot see the project cannot read its VPAT


async def test_a_vpat_of_a_scan_in_a_hidden_project_is_hidden_too(client):
    """Closes a gap from slice A: GET /vpats/{id} was open to every member, including for a scan inside a project they cannot see."""
    org, admin, _ = await make_org()
    member, member_h = await add_user(org)
    _, outsider_h = await add_user(org)
    pid = await add_project(org, "Secret", "members", [(member, "viewer")], host="example.com")
    scan, _ = await seed(org, pid, url="https://example.com/", findings=[IMG])
    vid = (
        await client.post(
            f"/scans/{scan}/vpat",
            json={"standard": "WCAG_2_2_AA", "edition": "WCAG"},
            headers=auth(org, admin),
        )
    ).json()["id"]
    assert (await client.get(f"/vpats/{vid}", headers=member_h)).status_code == 200
    assert (await client.get(f"/vpats/{vid}", headers=outsider_h)).status_code == 404


async def test_the_report_ready_event_names_the_project_for_a_project_report(client, monkeypatch):
    from a11y_core import webhooks

    events = []

    async def capture(org_id, event, data):
        events.append((event, data))

    monkeypatch.setattr(webhooks, "emit_event", capture)
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid, *_ = await project_with_results(org)
    rid, status = await run_report(
        client, h, org, pid, "project_csv", {"mode": "latest", "days": 30}
    )
    assert status == "READY"
    event, data = events[-1]
    assert event == "report.ready" and data["project_id"] == str(pid) and data["scan_id"] is None
    assert data["download_path"] == f"/v1/reports/{rid}/download"
