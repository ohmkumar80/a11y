# ruff: noqa: F811  (fixtures imported from other test modules are redefined as test arguments)
"""Projects that hold documents (ADR 0034, US-382): creating one, uploading into it, and keeping a hidden project's documents hidden on every route."""

import uuid

from .conftest import make_org, sql
from .test_billing import auth
from .test_documents import _clean_settings, pdf_bytes, store  # noqa: F401  (fixtures and helpers)
from .test_projects import add_user


async def new_project(
    client, h, name="Policies", type="documents", visibility="organisation", **kw
):
    r = await client.post(
        "/projects", json={"name": name, "type": type, "visibility": visibility, **kw}, headers=h
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def put(client, h, pid, name="a.pdf", data=None):
    return await client.post(
        f"/projects/{pid}/documents",
        params={"filename": name},
        content=data or pdf_bytes(),
        headers={**h, "content-type": "application/octet-stream"},
    )


async def test_a_documents_project_needs_no_address_and_a_website_project_still_needs_one(client):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await new_project(client, h)
    got = (await client.get(f"/projects/{pid}", headers=h)).json()
    assert (
        got["type"] == "documents"
        and got["url"] is None
        and got["host"] is None
        and got["document_count"] == 0
    )
    web = await client.post("/projects", json={"name": "Site", "type": "website"}, headers=h)
    assert web.status_code == 422 and web.json()["field"] == "url"
    assert (
        await client.post("/projects", json={"name": "Odd", "type": "mobile"}, headers=h)
    ).status_code == 422
    # Nothing that needs a site works on a documents project, and says so plainly.
    r = await client.post(f"/projects/{pid}/discovery", headers=h)
    assert r.status_code == 422 and "no site address" in r.json()["detail"]
    listing = (await client.get("/projects", headers=h)).json()["projects"]
    assert [p["type"] for p in listing] == ["documents"]


async def test_documents_are_uploaded_into_the_project_and_listed_with_their_results(client, store):
    org, admin, _ = await make_org()
    h = auth(org, admin)
    pid = await new_project(client, h)
    web = await new_project(client, h, "Site", "website", url="https://example.com")
    r = await put(client, h, pid, "handbook.pdf")
    assert r.status_code == 202, r.text
    did = r.json()["id"]
    assert (await sql("SELECT project_id FROM documents WHERE id=$1", uuid.UUID(did)))[0][
        "project_id"
    ] == uuid.UUID(pid)
    listed = (await client.get(f"/projects/{pid}/documents", headers=h)).json()
    assert (
        [d["filename"] for d in listed["documents"]] == ["handbook.pdf"]
        and listed["counts"]["total"] == 1
        and listed["type"] == "documents"
    )
    assert (await client.get(f"/projects/{pid}", headers=h)).json()["document_count"] == 1
    wrong = await put(client, h, web, "x.pdf")
    assert wrong.status_code == 422 and wrong.json()["code"] == "not_a_documents_project"
    assert (await client.get(f"/projects/{web}/documents", headers=h)).json()["documents"] == []


async def test_only_contributors_upload_and_viewers_read(client, store):
    org, admin, _ = await make_org()
    viewer, viewer_h = await add_user(org)
    contrib, contrib_h = await add_user(org)
    h = auth(org, admin)
    pid = await new_project(client, h)
    await client.put(
        f"/projects/{pid}/members",
        json={"members": [{"user_id": str(contrib), "role": "contributor"}]},
        headers=h,
    )
    assert (await put(client, viewer_h, pid)).status_code == 403
    assert (await put(client, contrib_h, pid)).status_code == 202
    assert (await client.get(f"/projects/{pid}/documents", headers=viewer_h)).status_code == 200


async def test_a_hidden_projects_documents_are_hidden_on_every_route(client, store):
    org, admin, _ = await make_org()
    member, member_h = await add_user(org)
    _, outsider_h = await add_user(org)
    h = auth(org, admin)
    pid = await new_project(client, h, "Secret", visibility="members")
    await client.put(
        f"/projects/{pid}/members",
        json={"members": [{"user_id": str(member), "role": "contributor"}]},
        headers=h,
    )
    did = (await put(client, member_h, pid, "secret.pdf")).json()["id"]
    loose = (
        await client.post(
            "/documents",
            params={"filename": "open.pdf"},
            content=pdf_bytes(),
            headers={**h, "content-type": "application/octet-stream"},
        )
    ).json()["id"]
    # The person who is not in the project: not in the list, and "not found" on every route that names the document.
    assert [d["id"] for d in (await client.get("/documents", headers=outsider_h)).json()] == [loose]
    assert [d["id"] for d in (await client.get("/documents", headers=member_h)).json()] == [
        did,
        loose,
    ] or {d["id"] for d in (await client.get("/documents", headers=member_h)).json()} == {
        did,
        loose,
    }
    for method, tail in (
        ("get", ""),
        ("get", "/download"),
        ("get", "/audits"),
        ("post", "/audits"),
        ("get", "/fix"),
        ("get", "/reviews"),
        ("delete", ""),
    ):
        r = await getattr(client, method)(f"/documents/{did}{tail}", headers=outsider_h)
        assert r.status_code == 404, f"{method} {tail}: {r.status_code}"
    assert (await client.get(f"/documents/{did}", headers=member_h)).status_code == 200
    assert (
        await client.get(f"/documents/{did}", headers=h)
    ).status_code == 200  # an administrator sees every project
    assert (await client.get(f"/projects/{pid}/documents", headers=outsider_h)).status_code == 404
    assert (await put(client, outsider_h, pid)).status_code == 404
    assert (
        await client.get(f"/documents/{loose}", headers=outsider_h)
    ).status_code == 200  # a document in no project is as before


async def test_the_public_api_also_hides_a_hidden_projects_documents(client, store):
    from .test_public_api import bearer, new_key

    org, admin, _ = await make_org()
    member, _ = await add_user(org)
    h = auth(org, admin)
    pid = await new_project(client, h, "Secret", visibility="members")
    did = (await put(client, h, pid, "secret.pdf")).json()["id"]
    k = await new_key(client, org, member, ["documents:read", "documents:write"])
    kh = bearer(k["key"])
    assert (await client.get("/v1/documents", headers=kh)).json() == [] or all(
        d["id"] != did for d in (await client.get("/v1/documents", headers=kh)).json()
    )
    for path in (
        f"/v1/documents/{did}",
        f"/v1/documents/{did}/audits",
        f"/v1/documents/{did}/download",
    ):
        assert (await client.get(path, headers=kh)).status_code == 404, path
    assert (await client.post(f"/v1/documents/{did}/audits", headers=kh)).status_code == 404
    assert (await client.delete(f"/v1/documents/{did}", headers=kh)).status_code == 404


async def test_a_fixed_copy_stays_in_the_project_of_its_source():
    """The fixed copy is made by a worker; it must carry the source's project so it is as private as the file it came from."""
    import inspect

    from a11y_documents import fix_task

    src = inspect.getsource(fix_task)
    assert "project_id=source_project" in src and "doc.project_id" in src
