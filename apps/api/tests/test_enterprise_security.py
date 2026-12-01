# ruff: noqa: F811
"""Enterprise security settings: own storage and own AI models (plan 3.22, ADR 0027)."""

import io
import json
import uuid

import httpx
import pytest
from a11y_core import documents, org_storage
from a11y_core.ai import AIUnavailable, LLMRequest, Message, get_gateway
from a11y_core.ai import own_models as om
from a11y_core.ai.adapters import ADAPTERS, FakeAdapter
from a11y_core.ai.http import MAX_RESPONSE_BYTES
from a11y_core.config import Scope, get_config
from a11y_core.ssrf import BlockedTarget
from a11y_core.storage import MemoryStore, StorageError
from botocore.exceptions import ClientError, EndpointConnectionError

from .conftest import make_org, sql, super_admin_headers
from .test_ai_gateway import model, prov
from .test_billing import auth
from .test_documents import (  # noqa: F401
    _clean_settings,
    pdf_bytes,
    put_setting,
    row,
    scan,
    store,
    upload,
    uploaded,
)
from .test_settings import _clean  # noqa: F401

PASSWORD = "correct horse battery"
ACCESS_KEY = "AKIAEXAMPLE0123456789"
SECRET_KEY = "fake-s3-secret-0123456789ABCDEFGHIJ"
URL = "/org/security"


def client_error(code: str, http: int = 403, op: str = "PutObject") -> ClientError:
    return ClientError({"Error": {"Code": code}, "ResponseMetadata": {"HTTPStatusCode": http}}, op)


class FakeBucket(MemoryStore):
    """An in-memory bucket that also speaks enough boto3 for the connection test. `fail[step]` makes a step raise."""

    def __init__(self) -> None:
        super().__init__()
        self.fail: dict[str, BaseException] = {}
        self.calls: list[dict] = []

    # what the connection test uses (boto3 shaped)
    @property
    def client(self):
        outer = self

        class Boto:
            def put_object(self, Bucket, Key, Body, **kw):
                outer._check("write")
                outer.objects[Key] = bytes(Body)

            def get_object(self, Bucket, Key):
                outer._check("read")
                return {"Body": io.BytesIO(outer.objects[Key])}

            def delete_object(self, Bucket, Key):
                outer._check("delete")
                outer.objects.pop(Key, None)

            def list_objects_v2(self, **kw):
                outer._check("list")
                return {}

        return Boto()

    def _check(self, step: str) -> None:
        if step in self.fail:
            raise self.fail[step]

    # what real work uses (our ObjectStore interface); failures look like S3Store's: StorageError caused by the boto error
    async def put(self, key, data):
        if "write" in self.fail:
            raise StorageError("could not store object") from self.fail["write"]
        await super().put(key, data)

    async def get(self, key):
        if "read" in self.fail:
            raise StorageError("could not read object") from self.fail["read"]
        return await super().get(key)

    async def delete(self, key):
        if "delete" in self.fail:
            raise StorageError("could not delete object") from self.fail["delete"]
        await super().delete(key)


@pytest.fixture
def bucket(monkeypatch):
    b = FakeBucket()

    def fake_client(*, endpoint, access_key, secret_key, bucket, region, quick=False):
        b.calls.append(
            {"endpoint": endpoint, "access_key": access_key, "bucket": bucket, "region": region}
        )
        return b

    monkeypatch.setattr(org_storage, "_client", fake_client)
    org_storage._stores.clear()
    org_storage._reported.clear()
    yield b
    org_storage._stores.clear()


@pytest.fixture
def ai(monkeypatch):
    """The platform's fake provider, answering from a queue (see test_ai_tools.Scripted)."""
    from .test_ai_tools import Scripted

    scripted = Scripted()
    monkeypatch.setitem(ADAPTERS, "fake", scripted)
    yield scripted


@pytest.fixture
def public_dns(monkeypatch):
    async def ok(host, port, *, allow_hosts=None):
        return ("93.184.216.34",)

    monkeypatch.setattr("a11y_core.ssrf.resolve_public", ok)


def body(**kw):
    return {
        "bucket": "acme-files",
        "aws_region": "eu-west-1",
        "access_key_id": ACCESS_KEY,
        "secret_access_key": SECRET_KEY,
        "current_password": PASSWORD,
        **kw,
    }


async def enterprise():
    org, user, email = await make_org(plan="ENTERPRISE")
    return org, user, email, auth(org, user)


async def connected(client, bucket):
    org, user, email, h = await enterprise()
    r = await client.put(f"{URL}/storage", headers=h, json=body())
    assert r.status_code == 200 and r.json()["saved"] is True, r.text
    return org, user, email, h


# --- connecting ----------------------------------------------------------------------------------------------------


async def test_only_enterprise_administrators_can_connect_storage(client, bucket):
    org, user, _ = await make_org(plan="GROWTH")
    r = await client.put(f"{URL}/storage", headers=auth(org, user), json=body())
    assert r.status_code == 403 and r.json()["code"] == "not_in_plan"
    assert (await client.get(f"{URL}/storage")).status_code == 401
    # a member who is not an administrator
    org2, admin2, _, _ = await enterprise()
    from .test_reports_api import add_member

    member = await add_member(org2)
    r = await client.get(f"{URL}/storage", headers=auth(org2, member, "STANDARD_USER"))
    assert r.status_code == 403
    # and nothing was saved for the first organisation
    assert await sql("SELECT 1 FROM org_storage_connections WHERE organization_id=$1", org) == []


async def test_a_passing_test_saves_the_connection_and_the_key_is_never_shown(client, bucket):
    org, user, email, h = await connected(client, bucket)
    r = await client.get(f"{URL}/storage", headers=h)
    text = json.dumps(r.json())
    d = r.json()
    assert d["connected"] and d["bucket"] == "acme-files" and d["status"] == "HEALTHY"
    assert d["key_hint"] == ACCESS_KEY[-4:] and d["prefix"] == f"a11y/{org}/"
    assert SECRET_KEY not in text and ACCESS_KEY not in text
    row_ = (await sql("SELECT * FROM org_storage_connections WHERE organization_id=$1", org))[0]
    assert SECRET_KEY not in str(dict(row_)) and ACCESS_KEY not in str(dict(row_))
    assert row_["access_key_ct"] and row_["secret_key_ct"]
    # the probe object was deleted again, and the policy snippet is limited to the prefix
    assert bucket.objects == {}
    assert f"arn:aws:s3:::acme-files/a11y/{org}/*" in d["policy"]
    # audit + email to the administrators
    audit = await sql(
        "SELECT action, detail FROM audit_log WHERE organization_id=$1 AND action='security.storage.connected'",
        org,
    )
    assert audit and SECRET_KEY not in str(audit[0]["detail"])
    mail = await sql(
        "SELECT event, to_email FROM notification_log WHERE organization_id=$1 AND event='security.changed'",
        org,
    )
    assert [m["to_email"] for m in mail] == [email]


@pytest.mark.parametrize(
    "fail,code",
    [
        ({"write": client_error("NoSuchBucket", 404)}, "bucket_not_found"),
        ({"write": client_error("AccessDenied")}, "access_denied_write"),
        ({"read": client_error("AccessDenied")}, "access_denied_read"),
        ({"delete": client_error("AccessDenied")}, "access_denied_delete"),
        ({"write": client_error("InvalidAccessKeyId")}, "bad_key"),
        ({"write": client_error("SignatureDoesNotMatch")}, "bad_secret"),
        ({"write": client_error("RequestTimeTooSkewed")}, "clock_skew"),
        ({"write": client_error("AuthorizationHeaderMalformed", 400)}, "wrong_region"),
        ({"write": client_error("PermanentRedirect", 301)}, "wrong_region"),
        ({"write": EndpointConnectionError(endpoint_url="https://x")}, "unreachable"),
    ],
)
async def test_a_failed_test_says_exactly_what_failed_and_saves_nothing(client, bucket, fail, code):
    org, user, _, h = await enterprise()
    bucket.fail.update(fail)
    r = await client.put(f"{URL}/storage", headers=h, json=body())
    assert r.status_code == 200
    d = r.json()
    assert d["saved"] is False and d["test"]["code"] == code
    assert d["test"]["message"] == org_storage.MESSAGES[code]
    assert any(s["ok"] is False for s in d["test"]["steps"])
    assert await sql("SELECT 1 FROM org_storage_connections WHERE organization_id=$1", org) == []


async def test_listing_denied_is_a_warning_not_a_failure(client, bucket):
    org, user, _, h = await enterprise()
    bucket.fail["list"] = client_error("AccessDenied")
    r = (await client.put(f"{URL}/storage", headers=h, json=body())).json()
    assert r["saved"] and r["test"]["warnings"]


async def test_changing_storage_needs_the_password_again(client, bucket):
    org, user, _, h = await enterprise()
    r = await client.put(f"{URL}/storage", headers=h, json=body(current_password="wrong"))
    assert r.status_code == 422 and r.json()["field"] == "current_password"
    assert await sql("SELECT 1 FROM org_storage_connections WHERE organization_id=$1", org) == []
    # five wrong tries lock further attempts for a while, even with the right password
    for _ in range(4):
        await client.put(f"{URL}/storage", headers=h, json=body(current_password="wrong"))
    r = await client.put(f"{URL}/storage", headers=h, json=body())
    assert r.status_code == 429 and r.json()["code"] == "reauth_locked"


async def test_a_person_with_two_step_verification_must_give_a_current_code_too(client, bucket):
    import time

    from a11y_core import mfa
    from a11y_core.config.crypto import get_box

    org, user, _, h = await enterprise()
    secret = mfa.new_secret()
    await sql(
        "UPDATE users SET mfa_secret_ct=$2, mfa_enabled_at=now() WHERE id=$1",
        user,
        get_box().encrypt(secret),
    )
    r = await client.put(f"{URL}/storage", headers=h, json=body())
    assert r.status_code == 422 and r.json()["field"] == "mfa_code"
    r = await client.put(f"{URL}/storage", headers=h, json=body(mfa_code="000000"))
    assert r.status_code == 422 and r.json()["code"] == "reauth_mfa"
    assert await sql("SELECT 1 FROM org_storage_connections WHERE organization_id=$1", org) == []
    code = mfa._hotp(secret, int(time.time() // 30))
    r = await client.put(f"{URL}/storage", headers=h, json=body(mfa_code=code))
    assert r.status_code == 200 and r.json()["saved"] is True


async def test_files_that_were_refused_and_scrubbed_do_not_keep_the_key_alive(
    client, bucket, store
):
    org, user, _, h = await connected(client, bucket)
    did = await uploaded(client, org, user, "bad.pdf", pdf_bytes())
    from a11y_core.clamav import ScanVerdict

    store.verdict = ScanVerdict(False, "Eicar-Test-Signature")
    assert await scan(org, did) == "REJECTED"
    assert (
        bucket.objects == {}
    )  # the infected bytes were removed from the customer's bucket at once
    assert await org_storage.files_held(org) == 0
    assert (
        await client.post(
            f"{URL}/storage/disconnect", headers=h, json={"current_password": PASSWORD}
        )
    ).json()["files_held"] == 0
    assert await sql("SELECT 1 FROM org_storage_connections WHERE organization_id=$1", org) == []


async def test_the_bucket_must_be_a_bucket_name_not_a_web_address(client, bucket):
    _, _, _, h = await enterprise()
    for bad in ("https://acme-files.s3.amazonaws.com", "Has Spaces", "a", "../etc"):
        r = await client.put(f"{URL}/storage", headers=h, json=body(bucket=bad))
        assert r.status_code == 422, bad


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://s3.example.com",  # plain HTTP
        "https://10.0.0.5",  # private address
        "https://169.254.169.254",  # cloud metadata
        "https://localhost",
        "https://user:pw@s3.example.com",  # credentials in the address
        "https://s3.example.com:9443",  # not port 443
    ],
)
async def test_a_custom_endpoint_must_be_public_https(client, bucket, public_dns, endpoint):
    org, user, _, h = await enterprise()
    r = await client.put(f"{URL}/storage", headers=h, json=body(endpoint_url=endpoint))
    d = r.json()
    assert d["saved"] is False and d["test"]["code"] == "endpoint_blocked"
    assert bucket.calls == []  # we never even built a client for it
    assert await sql("SELECT 1 FROM org_storage_connections WHERE organization_id=$1", org) == []


async def test_a_name_that_points_at_a_private_address_is_refused(client, bucket, monkeypatch):
    async def private(host, port, *, allow_hosts=None):
        raise BlockedTarget("private_address", "private")

    monkeypatch.setattr("a11y_core.ssrf.resolve_public", private)
    _, _, _, h = await enterprise()
    d = (
        await client.put(
            f"{URL}/storage", headers=h, json=body(endpoint_url="https://s3.example.com")
        )
    ).json()
    assert d["saved"] is False and d["test"]["code"] == "endpoint_blocked"


async def test_a_public_custom_endpoint_is_accepted(client, bucket, public_dns):
    org, user, _, h = await enterprise()
    d = (
        await client.put(
            f"{URL}/storage", headers=h, json=body(endpoint_url="https://s3.eu.example.com")
        )
    ).json()
    assert d["saved"] is True and bucket.calls[0]["endpoint"] == "https://s3.eu.example.com"


async def test_a_new_place_needs_the_key_typed_again(client, bucket):
    org, user, _, h = await connected(client, bucket)
    r = await client.put(
        f"{URL}/storage",
        headers=h,
        json=body(bucket="other-bucket", access_key_id=None, secret_access_key=None),
    )
    assert r.status_code == 422 and r.json()["field"] == "access_key_id"
    # the same place with no key re-tests with the stored one
    r = await client.put(
        f"{URL}/storage", headers=h, json=body(access_key_id=None, secret_access_key=None)
    )
    assert r.json()["saved"] is True


async def test_test_connection_changes_nothing_and_is_rate_limited(client, bucket):
    org, user, _, h = await enterprise()
    t = {k: v for k, v in body().items() if k != "current_password"}
    for _ in range(10):
        r = await client.post(f"{URL}/storage/test", headers=h, json=t)
        assert r.status_code == 200 and r.json()["test"]["ok"] is True
    assert await sql("SELECT 1 FROM org_storage_connections WHERE organization_id=$1", org) == []
    r = await client.post(f"{URL}/storage/test", headers=h, json=t)
    assert r.status_code == 429
    r = await client.post(
        f"{URL}/storage/test",
        headers=auth(*(await make_org(plan="GROWTH"))[:2]),
        json=t,
    )
    assert r.status_code == 403


# --- files go there, and only there --------------------------------------------------------------------------------


async def test_new_uploads_go_only_to_the_organisations_own_bucket(client, bucket, store):
    org, user, _, h = await connected(client, bucket)
    pdf = pdf_bytes()  # built once: every build stamps a new random ID, so a second build would not match the download
    did = await uploaded(client, org, user, "report.pdf", pdf)
    r = await row(did)
    assert r["storage_target"] == "org" and r["storage_key"].startswith(f"a11y/{org}/")
    assert list(bucket.objects) == [r["storage_key"]]
    assert store.objects == {}  # NOTHING on the platform's storage
    assert await scan(org, did) == "CLEAN"
    got = await client.get(f"/documents/{did}/download", headers=h)
    assert got.status_code == 200 and got.content == pdf
    assert (await client.delete(f"/documents/{did}", headers=h)).status_code == 204
    assert bucket.objects == {}


async def test_before_connecting_files_stay_on_platform_storage_and_keep_being_read_there(
    client, bucket, store
):
    org, user, _, h = await enterprise()
    old = await uploaded(client, org, user, "old.pdf", pdf_bytes())
    assert (await row(old))["storage_target"] == "platform" and len(store.objects) == 1
    assert (await client.put(f"{URL}/storage", headers=h, json=body())).json()["saved"]
    new = await uploaded(client, org, user, "new.pdf", pdf_bytes(2))
    assert (await row(new))["storage_target"] == "org"
    assert len(store.objects) == 1 and len(bucket.objects) == 1
    # each is read from where it was written
    assert await scan(org, old) == "CLEAN" and await scan(org, new) == "CLEAN"
    assert (await client.get(f"/documents/{old}/download", headers=h)).status_code == 200
    assert (await client.get(f"/documents/{new}/download", headers=h)).status_code == 200


async def test_if_the_bucket_fails_the_upload_fails_and_nothing_is_kept_on_our_servers(
    client, bucket, store
):
    org, user, _, h = await connected(client, bucket)
    bucket.fail["write"] = client_error("AccessDenied")
    r = await upload(client, h, "report.pdf", pdf_bytes())
    d = r.json()
    assert r.status_code == 503 and d["code"] == "own_storage_unavailable"
    assert (
        d["reason"] == "access_denied_write" and "Nothing was stored on our servers" in d["detail"]
    )
    assert store.objects == {} and bucket.objects == {}
    assert await sql("SELECT 1 FROM documents WHERE organization_id=$1", org) == []
    # the failure was reported to the system queue, once however many files fail
    await upload(client, h, "again.pdf", pdf_bytes())
    sent = [s for s in store.sent if s[0] == "security.storage_failed"]
    assert len(sent) == 1 and sent[0][1][1] == "access_denied_write" and sent[0][2] == "system"


async def test_a_failing_bucket_is_marked_and_the_administrators_are_told_once(
    client, bucket, store
):
    org, user, email, h = await connected(client, bucket)
    assert await org_storage.mark_failing(org, "access_denied_write") is True
    assert await org_storage.mark_failing(org, "access_denied_write") is False  # not twice
    st = (await client.get(f"{URL}/storage", headers=h)).json()
    assert st["status"] == "FAILING" and st["label"].startswith("Warning")
    mail = await sql(
        "SELECT to_email FROM notification_log WHERE organization_id=$1 AND event='security.storage_failed'",
        org,
    )
    assert [m["to_email"] for m in mail] == [email]
    hub = (await client.get(URL, headers=h)).json()
    assert hub["storage"]["state"] == "warning"
    # a passing test clears the warning
    r = await client.post(
        f"{URL}/storage/test",
        headers=h,
        json={
            k: v
            for k, v in body(access_key_id=None, secret_access_key=None).items()
            if k != "current_password"
        },
    )
    assert r.json()["test"]["ok"] and r.json()["storage"]["status"] == "HEALTHY"


async def test_a_file_that_cannot_be_read_from_the_bucket_fails_the_job_with_a_reason(
    client, bucket, store
):
    from a11y_documents import audit_task

    org, user, _, h = await connected(client, bucket)
    did = await uploaded(client, org, user, "report.pdf", pdf_bytes())
    assert await scan(org, did) == "CLEAN"
    bucket.fail["read"] = client_error("AccessDenied")  # the key was revoked
    a = (await client.post(f"/documents/{did}/audits", headers=h)).json()
    assert await audit_task.run_audit(org, uuid.UUID(a["id"])) == "FAILED"
    r = (
        await sql(
            "SELECT status, error_code, error_detail FROM document_audits WHERE id=$1",
            uuid.UUID(a["id"]),
        )
    )[0]
    assert r["error_code"] == "own_storage" and "Your pages were not used" in r["error_detail"]
    assert "reading" in r["error_detail"].lower() or "get objects" in r["error_detail"]
    # and nothing about it was written to platform storage
    assert store.objects == {}


async def test_a_scan_that_cannot_read_the_bucket_ends_with_a_reason_for_the_customer(
    client, bucket, store
):
    org, user, _, h = await connected(client, bucket)
    did = await uploaded(client, org, user, "report.pdf", pdf_bytes())
    bucket.fail["read"] = client_error("AccessDenied")
    from a11y_documents import scan_upload

    for _ in range(5):
        status = None
        try:
            status = await scan(org, did)
        except scan_upload.Retry:
            continue
        break
    r = await row(did)
    assert status == "FAILED" and r["reject_code"] == "own_storage"
    assert "Nothing was charged" in r["reject_detail"]


async def test_retention_deletes_in_the_customers_bucket(client, bucket, store):
    org, user, _, h = await connected(client, bucket)
    did = await uploaded(client, org, user, "report.pdf", pdf_bytes())
    assert await scan(org, did) == "CLEAN" and len(bucket.objects) == 1
    await sql(
        "UPDATE documents SET expires_at = now() - interval '1 day' WHERE id=$1", uuid.UUID(did)
    )
    out = await documents.purge_expired()
    assert out["erased"] >= 1 and bucket.objects == {}


async def test_delete_all_documents_clears_the_bucket(client, bucket, store):
    org, user, _, h = await connected(client, bucket)
    for i in range(2):
        await uploaded(client, org, user, f"r{i}.pdf", pdf_bytes(i + 1))
    r = await client.post("/org/data-policy/delete-documents", headers=h, json={"confirm": True})
    assert r.json() == {"deleted": 2} and bucket.objects == {}


async def test_the_store_can_never_reach_outside_the_organisations_prefix(client, bucket):
    org, user, _, h = await connected(client, bucket)
    other = uuid.uuid4()
    s = org_storage.CustomerStore(bucket, org)
    for key in (f"a11y/{other}/documents/x", "documents/x", f"a11y/{org}/../{other}/x", "a11y/"):
        with pytest.raises(StorageError):
            await s.put(key, b"x")
        with pytest.raises(StorageError):
            await s.get(key)
        with pytest.raises(StorageError):
            await s.delete(key)
    assert bucket.objects == {}


async def test_human_review_is_not_offered_for_files_in_the_customers_own_bucket(
    client, bucket, store
):
    org, user, _, h = await connected(client, bucket)
    did = await uploaded(client, org, user, "report.pdf", pdf_bytes())
    assert await scan(org, did) == "CLEAN"
    from a11y_documents import audit_task

    a = (await client.post(f"/documents/{did}/audits", headers=h)).json()
    await audit_task.run_audit(org, uuid.UUID(a["id"]))
    r = await client.post(
        f"/documents/{did}/reviews", headers=h, json={"consent": True, "note": ""}
    )
    assert r.status_code == 422, r.text
    assert "own storage" in json.dumps(r.json())


# --- isolation, plan, switches -------------------------------------------------------------------------------------


async def test_one_organisation_cannot_see_or_use_anothers_connection(client, bucket, store):
    a, ua, _, ha = await connected(client, bucket)
    b, ub, _, hb = await enterprise()
    st = (await client.get(f"{URL}/storage", headers=hb)).json()
    assert st["connected"] is False and "bucket" not in st
    assert (
        await client.post(
            f"{URL}/storage/disconnect", headers=hb, json={"current_password": PASSWORD}
        )
    ).status_code == 422
    # B's own upload does not touch A's bucket
    did = await uploaded(client, b, ub, "b.pdf", pdf_bytes())
    assert (await row(did))["storage_target"] == "platform" and bucket.objects == {}
    # A's document cannot be reached with B's token
    da = await uploaded(client, a, ua, "a.pdf", pdf_bytes())
    assert (await client.get(f"/documents/{da}/download", headers=hb)).status_code == 404
    # B cannot even read A's connection row through the app role
    from a11y_core.db import tenant_session

    async with tenant_session(b) as db:
        assert await org_storage.get_connection(a, db) is None


async def test_a_downgrade_stops_new_writes_but_files_can_still_be_read_and_deleted(
    client, bucket, store
):
    org, user, _, h = await connected(client, bucket)
    did = await uploaded(client, org, user, "report.pdf", pdf_bytes())
    assert await scan(org, did) == "CLEAN"
    await sql("UPDATE subscriptions SET plan_id='GROWTH' WHERE organization_id=$1", org)
    r = await upload(client, h, "new.pdf", pdf_bytes(2))
    assert r.status_code == 503 and r.json()["reason"] == "not_entitled"
    assert store.objects == {}  # not moved to platform storage either
    assert (await client.get(f"/documents/{did}/download", headers=h)).status_code == 200
    assert (await client.delete(f"/documents/{did}", headers=h)).status_code == 204
    hub = (await client.get(URL, headers=h)).json()
    assert hub["storage"]["state"] in ("warning", "disconnected", "not_in_plan")


async def test_the_platform_kill_switch_stops_reads_and_writes_without_falling_back(
    client, bucket, store
):
    org, user, _, h = await connected(client, bucket)
    did = await uploaded(client, org, user, "report.pdf", pdf_bytes())
    assert await scan(org, did) == "CLEAN"
    sa = super_admin_headers()
    r = await client.put(
        f"/admin/org-security/{org}/kill",
        headers=sa,
        json={"storage": True, "models": False, "reason": ""},
    )
    assert r.status_code == 422  # a reason is required to switch something off
    r = await client.put(
        f"/admin/org-security/{org}/kill",
        headers=sa,
        json={"storage": True, "models": False, "reason": "test-abuse report"},
    )
    assert r.status_code == 200
    r = await upload(client, h, "new.pdf", pdf_bytes(2))
    assert r.status_code == 503 and r.json()["reason"] == "disabled_by_platform"
    assert (await client.get(f"/documents/{did}/download", headers=h)).status_code == 503
    assert store.objects == {}
    assert (await client.get(f"{URL}/storage", headers=h)).json()["state"] == "switched_off"
    # the organisation is told and sees it in its activity list
    acts = (await client.get(f"{URL}/activity", headers=h)).json()["items"]
    assert any("safety switch" in a["what"] for a in acts)
    # switch back on
    r = await client.put(
        f"/admin/org-security/{org}/kill",
        headers=sa,
        json={"storage": False, "models": False, "reason": ""},
    )
    assert r.status_code == 200
    assert (await client.get(f"/documents/{did}/download", headers=h)).status_code == 200


async def test_disconnecting_stops_new_writes_but_keeps_the_ability_to_read_what_is_there(
    client, bucket, store
):
    org, user, _, h = await connected(client, bucket)
    did = await uploaded(client, org, user, "report.pdf", pdf_bytes())
    assert await scan(org, did) == "CLEAN"
    r = await client.post(
        f"{URL}/storage/disconnect", headers=h, json={"current_password": PASSWORD}
    )
    assert r.status_code == 200 and r.json()["files_held"] == 1
    st = r.json()["storage"]
    assert st["write_enabled"] is False and st["label"] == "Disconnected"
    new = await uploaded(client, org, user, "new.pdf", pdf_bytes(2))
    assert (await row(new))["storage_target"] == "platform"
    assert (await client.get(f"/documents/{did}/download", headers=h)).status_code == 200
    # the stored key is kept only while files remain; once they are gone it is removed
    assert await org_storage.release_if_empty(org) is False
    await client.delete(f"/documents/{did}", headers=h)
    assert await org_storage.release_if_empty(org) is True
    assert await sql("SELECT 1 FROM org_storage_connections WHERE organization_id=$1", org) == []
    # a different bucket cannot replace one that still holds files
    org2, user2, _, h2 = await connected(client, bucket)
    await uploaded(client, org2, user2, "x.pdf", pdf_bytes())
    r = await client.put(f"{URL}/storage", headers=h2, json=body(bucket="another"))
    assert r.status_code == 422 and r.json()["code"] == "files_held"


# --- the hub and the platform view ---------------------------------------------------------------------------------


async def test_the_hub_shows_each_area_with_a_word_not_just_a_colour(client, bucket):
    org, user, _, h = await enterprise()
    hub = (await client.get(URL, headers=h)).json()
    assert hub["storage"]["state"] == "not_set_up" and hub["storage"]["label"] == "Not set up"
    assert hub["models"]["state"] == "not_set_up"
    assert {"retention_days", "region", "ai_on_documents"} <= set(hub["data_policy"])
    await client.put(f"{URL}/storage", headers=h, json=body())
    hub = (await client.get(URL, headers=h)).json()
    assert hub["storage"]["label"] == "Connected and healthy"
    assert any("Connected own storage" in a["what"] for a in hub["activity"])
    # members cannot see it
    g_org, g_user, _ = await make_org(plan="GROWTH")
    assert (
        await client.get(URL, headers=auth(g_org, g_user))
    ).status_code == 200  # an admin of a lower plan sees "not on your plan"
    assert (await client.get(URL, headers=auth(g_org, g_user))).json()["storage"][
        "state"
    ] == "not_in_plan"


async def test_the_platform_overview_lists_who_uses_what_and_hides_every_secret(client, bucket):
    org, user, _, h = await connected(client, bucket)
    other, _, _ = await make_org(plan="GROWTH")
    r = await client.get("/admin/org-security", headers=super_admin_headers())
    items = {i["organization_id"]: i for i in r.json()["items"]}
    assert str(org) in items and str(other) not in items
    me = items[str(org)]
    assert me["storage"]["bucket"] == "acme-files" and me["storage"]["status"] == "HEALTHY"
    assert SECRET_KEY not in json.dumps(r.json()) and ACCESS_KEY not in json.dumps(r.json())
    assert (await client.get("/admin/org-security", headers=h)).status_code == 403
    assert (await client.get("/admin/org-security")).status_code == 401


# --- own AI models -------------------------------------------------------------------------------------------------


def slot(kind, **kw):
    """One of the organisation's models, named after the one kind it handles (more kinds: pass kinds=[...])."""
    return {
        "id": kind,
        "name": f"{kind} model",
        "provider_type": "openai_compatible",
        "base_url": "https://models.example.com/v1",
        "api_key": {"$secret": True, "plaintext": "sk-own-0123456789-ABCDEFGH"},
        "model_name": f"{kind}-model",
        "kinds": [kind],
        "enabled": True,
        **kw,
    }


async def models_put(client, h, **value):
    if (
        "slots" in value
    ):  # the tests below speak of "slots" for brevity; the setting calls them models
        value["own_models"] = value.pop("slots")
    return await client.put(
        f"{URL}/models",
        headers=h,
        json={"current_password": PASSWORD, "value": {"enabled": True, **value}},
    )


@pytest.fixture
def mock_models(monkeypatch, public_dns):
    """Every call to an own endpoint is answered by this handler, and recorded."""
    seen: list[dict] = []
    state = {"status": 200, "big": False}

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content) if request.content else {}
        seen.append(
            {"url": str(request.url), "auth": request.headers.get("authorization"), "body": payload}
        )
        if request.method == "GET":
            return httpx.Response(
                200, json={"data": [{"id": "audio-model"}, {"id": "video-model"}]}
            )
        if state["status"] != 200:
            return httpx.Response(state["status"], json={})
        if state["big"]:
            return httpx.Response(200, content=b"x" * (MAX_RESPONSE_BYTES + 10))
        has_image = any(
            isinstance(m["content"], list)
            and any(p.get("type") == "image_url" for p in m["content"])
            for m in payload.get("messages", [])
        )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"content": "red" if has_image else "ready"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 7, "completion_tokens": 2},
            },
        )

    chat = ADAPTERS["openai_compatible"]
    monkeypatch.setattr(chat, "_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(om, "_transport", httpx.MockTransport(handler), raising=False)
    seen_state = type("S", (), {"seen": seen, "state": state})
    return seen_state


async def test_own_model_settings_are_saved_with_a_write_only_key_and_audited(client, mock_models):
    org, user, email, h = await enterprise()
    r = await models_put(client, h, slots=[slot("text"), slot("image")])
    assert r.status_code == 200, r.text
    d = (await client.get(f"{URL}/models", headers=h)).json()
    text = json.dumps(d)
    assert "sk-own-0123456789" not in text
    saved = {s["id"]: s for s in d["value"]["own_models"]}
    assert saved["text"]["api_key"]["set"] is True and saved["text"]["api_key"]["hint"]
    assert d["label"] == "In use"
    # sending the key placeholder back keeps the stored key
    value = d["value"]
    value["own_models_only"] = True
    r = await client.put(
        f"{URL}/models", headers=h, json={"current_password": PASSWORD, "value": value}
    )
    assert r.status_code == 200
    cfg = (await get_config().effective("ai.byok", org_id=org)).value
    assert all(s.api_key.is_set for s in cfg.own_models) and cfg.own_models_only
    acts = await sql(
        "SELECT action FROM audit_log WHERE organization_id=$1 AND action='security.models.changed'",
        org,
    )
    assert len(acts) == 2
    assert await sql(
        "SELECT 1 FROM notification_log WHERE organization_id=$1 AND event='security.changed'", org
    )


async def test_changing_models_needs_the_password_and_an_enterprise_plan(client, mock_models):
    org, user, _, h = await enterprise()
    r = await client.put(
        f"{URL}/models",
        headers=h,
        json={"current_password": "nope", "value": {"enabled": True, "own_models": [slot("text")]}},
    )
    assert r.status_code == 422 and r.json()["field"] == "current_password"
    g, gu, _ = await make_org(plan="GROWTH")
    r = await models_put(client, auth(g, gu), slots=[slot("text")])
    assert r.status_code in (402, 403)


@pytest.mark.parametrize(
    "bad",
    [
        {"base_url": "http://models.example.com/v1"},
        {"base_url": "https://10.0.0.8/v1"},
        {"base_url": "https://169.254.169.254/"},
        {"base_url": "https://user:pw@models.example.com/v1"},
        {"base_url": None},  # an OpenAI-compatible endpoint needs an address
        {"provider_type": "bedrock"},
        {"model_name": ""},
    ],
)
async def test_an_unsafe_or_incomplete_endpoint_is_refused(client, mock_models, bad):
    _, _, _, h = await enterprise()
    r = await models_put(client, h, slots=[slot("text", **bad)])
    assert r.status_code == 422, r.text


async def test_a_name_that_resolves_to_a_private_address_is_refused_at_save(
    client, mock_models, monkeypatch
):
    async def private(host, port, *, allow_hosts=None):
        raise BlockedTarget(
            "private_address", "That address points to a private or internal network."
        )

    monkeypatch.setattr("a11y_core.ssrf.resolve_public", private)
    _, _, _, h = await enterprise()
    r = await models_put(client, h, slots=[slot("text")])
    assert r.status_code == 422 and r.json()["field"] == "own_models.0.base_url"


async def test_a_model_is_tested_for_every_kind_it_is_ticked_for(client, mock_models):
    org, user, _, h = await enterprise()
    m = slot("all", kinds=["text", "image", "audio", "video"], model_name="audio-model")
    await models_put(client, h, slots=[m])
    t = (await client.post(f"{URL}/models/test", headers=h, json={"model_id": "all"})).json()
    assert t["ok"] is True
    by = {r["kind"]: r for r in t["results"]}
    assert list(by) == ["text", "image", "audio", "video"]
    assert (
        by["text"]["checked"] == "sample_call"
        and by["text"]["sample"] == "ready"
        and by["text"]["tokens_in"] == 7
    )
    assert by["image"]["sample"] == "red"  # an image really was sent
    sent_image = [x for x in mock_models.seen if "image_url" in json.dumps(x["body"])]
    assert sent_image and sent_image[0]["auth"] == "Bearer sk-own-0123456789-ABCDEFGH"
    assert all(
        by[k]["checked"] == "connection" and "feature" in by[k]["detail"]
        for k in ("audio", "video")
    )
    # only the kinds that are ticked are tested
    org2, u2, _, h2 = await enterprise()
    await models_put(client, h2, slots=[slot("text")])
    t2 = (await client.post(f"{URL}/models/test", headers=h2, json={"model_id": "text"})).json()
    assert [r["kind"] for r in t2["results"]] == ["text"]
    # a model that was never saved
    r = await client.post(f"{URL}/models/test", headers=h2, json={"model_id": "ghost"})
    assert r.status_code == 404 and r.json()["code"] == "not_saved"


async def test_a_failing_endpoint_is_reported_in_words(client, mock_models):
    _, _, _, h = await enterprise()
    await models_put(client, h, slots=[slot("text")])
    mock_models.state["status"] = 401
    r = (await client.post(f"{URL}/models/test", headers=h, json={"model_id": "text"})).json()
    assert r["ok"] is False and "API key" in r["results"][0]["detail"]
    mock_models.state["status"] = 200
    mock_models.state["big"] = True
    r = (await client.post(f"{URL}/models/test", headers=h, json={"model_id": "text"})).json()
    assert r["ok"] is False and "too large" in r["results"][0]["detail"]


def req(org, task, **kw):
    return LLMRequest(task, [Message("user", "hello")], org_id=org, **kw)


async def platform_ai():
    cfg = get_config()
    await cfg.save(
        "ai.providers", Scope.GLOBAL, "", {"items": [prov("plat")]}, comment="test-ai", actor=None
    )
    await cfg.save(
        "ai.models",
        Scope.GLOBAL,
        "",
        {"items": [model("plat-text", "plat", caps=("text", "vision"))]},
        comment="test-ai",
        actor=None,
    )
    for task in ("code_fix", "alt_text"):
        await cfg.save(
            f"ai.route.{task}",
            Scope.GLOBAL,
            "",
            {"primary_model_id": "plat-text"},
            comment="test-ai",
            actor=None,
        )


async def test_work_goes_to_the_slot_for_its_kind_of_input_and_is_metered_as_the_customers(
    client, mock_models
):
    FakeAdapter.calls.clear()
    org, user, _, h = await enterprise()
    await platform_ai()
    await models_put(client, h, slots=[slot("text"), slot("image")])
    gw = get_gateway()
    t = await gw.complete(req(org, "code_fix"))
    assert t.byok and t.model_id == "own-text" and t.text == "ready"
    i = await gw.complete(
        LLMRequest(
            "alt_text",
            [Message("user", "describe", images=(("image/png", om._tiny_png()),))],
            org_id=org,
        )
    )
    assert i.byok and i.model_id == "own-image" and i.text == "red"
    assert FakeAdapter.calls == []  # the platform's model was never called
    rows = await sql(
        "SELECT provider_id, byok, status FROM ai_usage WHERE organization_id=$1 ORDER BY created_at",
        org,
    )
    assert [(r["provider_id"], r["byok"], r["status"]) for r in rows] == [
        ("own-text", True, "ok"),
        ("own-image", True, "ok"),
    ]
    usage = (await client.get(f"{URL}/models", headers=h)).json()["usage"]
    assert usage["text"]["calls"] == 1 and usage["image"]["tokens"] == 9


async def test_without_a_slot_for_the_kind_the_platform_serves_it_unless_own_only(
    client, mock_models
):
    FakeAdapter.calls.clear()
    org, user, _, h = await enterprise()
    await platform_ai()
    await models_put(client, h, slots=[slot("text")])
    gw = get_gateway()
    r = await gw.complete(LLMRequest("alt_text", [Message("user", "x")], org_id=org))
    assert not r.byok and FakeAdapter.calls  # no image slot: the platform's vision model did it
    FakeAdapter.calls.clear()
    await models_put(client, h, slots=[slot("text")], own_models_only=True)
    with pytest.raises(AIUnavailable) as e:
        await gw.complete(LLMRequest("alt_text", [Message("user", "x")], org_id=org))
    assert e.value.reason == "own_models_only" and FakeAdapter.calls == []


async def test_own_models_only_never_uses_the_platform_even_when_the_own_model_fails(
    client, mock_models
):
    FakeAdapter.calls.clear()
    org, user, _, h = await enterprise()
    await platform_ai()
    await models_put(client, h, slots=[slot("text")], own_models_only=True)
    mock_models.state["status"] = 500
    with pytest.raises(AIUnavailable) as e:
        await get_gateway().complete(req(org, "code_fix"))
    assert e.value.reason == "all_failed" and FakeAdapter.calls == []


async def test_the_task_list_limits_which_work_uses_the_own_models(client, mock_models):
    FakeAdapter.calls.clear()
    org, user, _, h = await enterprise()
    await platform_ai()
    await models_put(client, h, slots=[slot("text")], only_tasks=["code_fix"])
    gw = get_gateway()
    assert (await gw.complete(req(org, "code_fix"))).byok
    # a task outside the list goes to the platform...
    assert not (await gw.complete(LLMRequest("alt_text", [Message("user", "x")], org_id=org))).byok
    # ...unless the organisation said own models only: then the AI step is skipped
    await models_put(client, h, slots=[slot("text")], only_tasks=["code_fix"], own_models_only=True)
    with pytest.raises(AIUnavailable) as e:
        await gw.complete(LLMRequest("alt_text", [Message("user", "x")], org_id=org))
    assert e.value.reason == "own_models_only"


async def test_the_platform_switch_for_models_stops_them_and_still_never_falls_back_for_own_only(
    client, mock_models
):
    FakeAdapter.calls.clear()
    org, user, _, h = await enterprise()
    await platform_ai()
    await models_put(client, h, slots=[slot("text")])
    sa = super_admin_headers()
    kill = {"storage": False, "models": True, "reason": "test-abuse"}
    assert (
        await client.put(f"/admin/org-security/{org}/kill", headers=sa, json=kill)
    ).status_code == 200
    r = await get_gateway().complete(req(org, "code_fix"))
    assert not r.byok  # switched off: the platform serves this organisation as it would any other
    assert (
        await client.post(f"{URL}/models/test", headers=h, json={"model_id": "text"})
    ).status_code == 403
    await models_put(client, h, slots=[slot("text")], own_models_only=True)
    FakeAdapter.calls.clear()
    with pytest.raises(AIUnavailable) as e:
        await get_gateway().complete(req(org, "code_fix"))
    assert e.value.reason == "own_models_only" and FakeAdapter.calls == []


async def test_a_downgrade_stops_own_models_without_handing_own_only_work_to_the_platform(
    client, mock_models
):
    FakeAdapter.calls.clear()
    org, user, _, h = await enterprise()
    await platform_ai()
    await models_put(client, h, slots=[slot("text")], own_models_only=True)
    await sql("UPDATE subscriptions SET plan_id='GROWTH' WHERE organization_id=$1", org)
    with pytest.raises(AIUnavailable) as e:
        await get_gateway().complete(req(org, "code_fix"))
    assert e.value.reason == "own_models_only" and FakeAdapter.calls == []


async def test_the_address_is_checked_again_before_every_call(client, mock_models, monkeypatch):
    org, user, _, h = await enterprise()
    await platform_ai()
    await models_put(client, h, slots=[slot("text")], own_models_only=True)

    async def repointed(
        host, port, *, allow_hosts=None
    ):  # the name now resolves to an internal address
        raise BlockedTarget("private_address", "private")

    monkeypatch.setattr("a11y_core.ssrf.resolve_public", repointed)
    mock_models.seen.clear()
    with pytest.raises(AIUnavailable):
        await get_gateway().complete(req(org, "code_fix"))
    assert mock_models.seen == []  # no request was sent to it


async def test_a_customer_document_may_go_to_the_organisations_own_model_under_a_strict_policy(
    client, mock_models
):
    from a11y_core import data_policy  # noqa: F401

    org, user, _, h = await enterprise()
    await platform_ai()
    await models_put(client, h, slots=[slot("text")], own_models_only=True)
    await put_setting("data.controls", Scope.ORG, str(org), can_enable_ai=True)
    await put_setting(
        "data.policy", Scope.ORG, str(org), ai_on_documents=True, ai_require_zero_retention=True
    )
    r = await get_gateway().complete(
        LLMRequest(
            "doc_fix_suggest",
            [Message("user", "a document")],
            org_id=org,
            data_class="customer_document",
        )
    )
    assert r.byok and r.model_id == "own-text"
    # but not when the organisation has not allowed AI on its documents
    await put_setting("data.policy", Scope.ORG, str(org), ai_on_documents=False)
    with pytest.raises(AIUnavailable) as e:
        await get_gateway().complete(
            LLMRequest(
                "doc_fix_suggest",
                [Message("user", "a document")],
                org_id=org,
                data_class="customer_document",
            )
        )
    assert e.value.reason == "blocked_by_data_policy"


async def test_one_organisations_models_and_keys_are_not_used_for_another(client, mock_models):
    FakeAdapter.calls.clear()
    a, ua, _, ha = await enterprise()
    b, ub, _, hb = await enterprise()
    await platform_ai()
    await models_put(client, ha, slots=[slot("text")])
    r = await get_gateway().complete(req(b, "code_fix"))
    assert not r.byok and FakeAdapter.calls  # B has no own models: the platform serves it
    d = (await client.get(f"{URL}/models", headers=hb)).json()
    assert d["value"]["own_models"] == []


# --- small things ----------------------------------------------------------------------------------------------------


def test_a_response_larger_than_the_limit_is_refused_not_read_to_the_end():
    import asyncio

    from a11y_core.ai.http import post_limited
    from a11y_core.ai.types import ProviderError

    async def run(declared: bool):
        def handler(request):
            headers = {"content-length": str(MAX_RESPONSE_BYTES + 1)} if declared else {}
            return httpx.Response(200, content=b"x" * (MAX_RESPONSE_BYTES + 1), headers=headers)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            await post_limited(c, "https://x.example.com", headers={}, body={})

    for declared in (True, False):
        with pytest.raises(ProviderError):
            asyncio.run(run(declared))


def test_the_policy_snippet_is_limited_to_the_organisations_prefix():
    org = uuid.uuid4()
    p = json.loads(org_storage.policy_snippet("acme", org))
    resources = [s["Resource"] for s in p["Statement"]]
    assert f"arn:aws:s3:::acme/a11y/{org}/*" in resources
    assert all("s3:*" not in str(s["Action"]) for s in p["Statement"])


# --- against a real S3-compatible store (skipped when none is running) -------------------------------------------------


async def test_the_connection_test_against_a_real_store_names_the_real_failures(monkeypatch):
    from a11y_core.settings import get_settings

    from .test_documents import _s3_up

    if not await _s3_up():
        pytest.skip("S3-compatible store not reachable")
    s = get_settings()
    monkeypatch.setattr("a11y_core.ssrf.dev_allow_hosts", lambda: frozenset({"localhost"}))
    org = uuid.uuid4()
    good = {
        "bucket": s.s3_bucket,
        "region": s.s3_region,
        "endpoint": s.s3_endpoint_url,
        "access_key": s.s3_access_key,
        "secret_key": s.s3_secret_key,
    }
    ok = await org_storage.run_test(org, **good)
    assert ok.ok and [x["name"] for x in ok.steps][:4] == ["endpoint", "write", "read", "delete"]
    assert (
        await org_storage.run_test(org, **{**good, "bucket": "no-such-bucket-xyz"})
    ).code == "bucket_not_found"
    assert (
        await org_storage.run_test(org, **{**good, "secret_key": "fake-s3-secret-wrong-0123456789"})
    ).code in (
        "bad_secret",
        "bad_key",
        "access_denied_write",
    )
    assert (
        await org_storage.run_test(org, **{**good, "endpoint": "http://localhost:1"})
    ).code == "unreachable"
    # nothing was left behind by the probe
    assert (await org_storage.run_test(org, **good)).ok


# --- simple setup: paste the address as the provider shows it; one model for several kinds ------------------------------

AZURE_URL = "https://orjur-qa-openai-swe.cognitiveservices.azure.com/openai/responses?api-version=2025-04-01-preview"


def azure_slot(kind="text", **kw):
    return {
        "id": kind,
        "name": "Azure model",
        "kinds": [kind],
        "provider_type": "azure_openai",
        "base_url": AZURE_URL,
        "api_key": {"$secret": True, "plaintext": "azure-key-0123456789-GU1V"},
        "model_name": "gpt-6-luna",
        **kw,
    }


@pytest.fixture
def azure(monkeypatch):
    """Answers like Azure's Responses API, and records each request."""
    seen: list[dict] = []
    state = {"status": 200, "body": None}

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        seen.append(
            {
                "url": str(request.url),
                "key": request.headers.get("api-key"),
                "auth": request.headers.get("authorization"),
                "body": payload,
            }
        )
        if state["status"] != 200:
            return httpx.Response(
                state["status"],
                json={"error": {"message": "Unsupported parameter: 'max_tokens'.\nSecond line"}},
            )
        if state["body"] is not None:
            return httpx.Response(200, json=state["body"])
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "output": [
                    {"type": "reasoning", "summary": []},
                    {
                        "type": "message",
                        "content": [
                            {"type": "output_text", "text": "re"},
                            {"type": "output_text", "text": "ady"},
                        ],
                    },
                ],
                "usage": {"input_tokens": 11, "output_tokens": 30},
            },
        )

    monkeypatch.setitem(
        ADAPTERS["azure_openai"].__dict__, "_transport", httpx.MockTransport(handler)
    )
    return type("A", (), {"seen": seen, "state": state})


async def test_the_full_address_from_the_provider_is_accepted_and_understood(client, azure):
    org, user, _, h = await enterprise()
    r = await models_put(client, h, slots=[azure_slot()])
    assert r.status_code == 200, r.text
    saved = (await client.get(f"{URL}/models", headers=h)).json()["value"]["own_models"][0]
    assert saved["base_url"] == "https://orjur-qa-openai-swe.cognitiveservices.azure.com"
    assert saved["options"] == {"api_version": "2025-04-01-preview", "api_style": "responses"}
    assert "azure-key-0123456789" not in json.dumps(saved)


async def test_a_pasted_chat_completions_address_is_cut_back_to_the_address(client, mock_models):
    org, user, _, h = await enterprise()
    s = slot("text", base_url="https://models.example.com/v1/chat/completions")
    assert (await models_put(client, h, slots=[s])).status_code == 200
    saved = (await client.get(f"{URL}/models", headers=h)).json()["value"]["own_models"][0]
    assert saved["base_url"] == "https://models.example.com/v1" and saved["options"] == {
        "api_style": "chat"
    }
    t = (await client.post(f"{URL}/models/test", headers=h, json={"model_id": "text"})).json()
    assert t["ok"] and mock_models.seen[-1]["url"].endswith("/v1/chat/completions")


async def test_the_responses_api_is_called_the_way_azure_expects(client, azure):
    org, user, _, h = await enterprise()
    await models_put(client, h, slots=[azure_slot()])
    t = (await client.post(f"{URL}/models/test", headers=h, json={"model_id": "text"})).json()
    assert (
        t["ok"]
        and t["results"][0]["sample"] == "ready"
        and t["results"][0]["tokens_in"] == 11
        and t["results"][0]["tokens_out"] == 30
    )
    call = azure.seen[-1]
    assert (
        call["url"]
        == "https://orjur-qa-openai-swe.cognitiveservices.azure.com/openai/responses?api-version=2025-04-01-preview"
    )
    assert call["key"] == "azure-key-0123456789-GU1V" and call["auth"] is None
    b = call["body"]
    assert b["model"] == "gpt-6-luna" and b["store"] is False and b["max_output_tokens"] >= 16
    assert "temperature" not in b and "messages" not in b
    assert b["input"][-1]["role"] == "user" and "ready" in b["input"][-1]["content"]


async def test_a_picture_is_sent_to_the_responses_api_as_an_input_image(client, azure):
    org, user, _, h = await enterprise()
    await models_put(client, h, slots=[azure_slot("image")])
    t = (await client.post(f"{URL}/models/test", headers=h, json={"model_id": "image"})).json()
    assert t["ok"]
    parts = azure.seen[-1]["body"]["input"][-1]["content"]
    assert [p["type"] for p in parts] == ["input_text", "input_image"]
    assert parts[1]["image_url"].startswith("data:image/png;base64,")


async def test_a_refused_request_says_what_the_provider_objected_to(client, azure):
    org, user, _, h = await enterprise()
    await models_put(client, h, slots=[azure_slot()])
    azure.state["status"] = 400
    t = (await client.post(f"{URL}/models/test", headers=h, json={"model_id": "text"})).json()
    detail = t["results"][0]["detail"]
    assert (
        t["ok"] is False
        and "HTTP 400" in detail
        and "Unsupported parameter: 'max_tokens'." in detail
    )
    assert "Second line" not in detail  # one line, so a long provider message cannot flood the page


async def test_a_model_that_runs_out_of_room_is_told_apart_from_one_that_is_broken(client, azure):
    org, user, _, h = await enterprise()
    await models_put(client, h, slots=[azure_slot()])
    azure.state["body"] = {"status": "incomplete", "output": [{"type": "reasoning"}], "usage": {}}
    t = (await client.post(f"{URL}/models/test", headers=h, json={"model_id": "text"})).json()
    assert t["ok"] is False and "ran out of room" in t["results"][0]["detail"]


async def test_one_model_ticked_for_several_kinds_is_set_up_once(client, azure):
    FakeAdapter.calls.clear()
    org, user, _, h = await enterprise()
    await platform_ai()
    luna = azure_slot("luna", kinds=["text", "image"])
    assert (await models_put(client, h, slots=[luna])).status_code == 200
    d = (await client.get(f"{URL}/models", headers=h)).json()
    assert [m["kinds"] for m in d["value"]["own_models"]] == [
        ["text", "image"]
    ]  # one entry, one key
    # the same Azure model and the same key serve a text task and a picture task
    t = await get_gateway().complete(req(org, "code_fix"))
    pic = LLMRequest(
        "alt_text", [Message("user", "d", images=(("image/png", om._tiny_png()),))], org_id=org
    )
    i = await get_gateway().complete(pic)
    assert t.byok and i.byok and t.model_id == i.model_id == "own-luna"
    assert {c["key"] for c in azure.seen} == {"azure-key-0123456789-GU1V"}
    assert FakeAdapter.calls == []
    # one test covers both kinds
    r = (await client.post(f"{URL}/models/test", headers=h, json={"model_id": "luna"})).json()
    assert r["ok"] and [x["kind"] for x in r["results"]] == ["text", "image"]
    # usage is shown per model
    assert (await client.get(f"{URL}/models", headers=h)).json()["usage"]["luna"]["calls"] >= 2


async def test_each_kind_has_a_default_model_and_the_right_one_is_used_first(client, mock_models):
    FakeAdapter.calls.clear()
    org, user, _, h = await enterprise()
    await platform_ai()
    deepseek = slot("deepseek", kinds=["text"])
    luna = slot("luna", kinds=["image"], model_name="gpt-6-luna")
    r = await models_put(
        client, h, slots=[deepseek, luna], defaults={"text": "deepseek", "image": "luna"}
    )
    assert r.status_code == 200, r.text
    t = await get_gateway().complete(req(org, "code_fix"))
    assert t.model_id == "own-deepseek" and t.text == "ready"
    assert mock_models.seen[-1]["body"]["model"] == "deepseek-model"
    pic = LLMRequest(
        "alt_text", [Message("user", "d", images=(("image/png", om._tiny_png()),))], org_id=org
    )
    assert (await get_gateway().complete(pic)).model_id == "own-luna"
    assert mock_models.seen[-1]["body"]["model"] == "gpt-6-luna"
    assert FakeAdapter.calls == []


async def test_with_no_default_chosen_the_first_model_for_a_kind_is_used(client, mock_models):
    org, user, _, h = await enterprise()
    await platform_ai()
    a = slot("alpha", kinds=["text"])
    b = slot("beta", kinds=["text", "image"])
    assert (await models_put(client, h, slots=[a, b])).status_code == 200
    assert (await get_gateway().complete(req(org, "code_fix"))).model_id == "own-alpha"
    # choosing beta as the text default changes it; alpha stays as a fallback for text
    r = await models_put(client, h, slots=[a, b], defaults={"text": "beta"})
    assert r.status_code == 200
    assert (await get_gateway().complete(req(org, "code_fix"))).model_id == "own-beta"
    mock_models.state["status"] = 500
    with pytest.raises(AIUnavailable):
        await get_gateway().complete(
            req(org, "code_fix")
        )  # both own models failed; platform not used
    assert mock_models.seen  # (beta and then alpha were tried)


@pytest.mark.parametrize(
    "defaults",
    [
        {"text": "ghost"},
        {"image": "alpha"},
    ],  # not a model of theirs / a model that is not ticked for that kind
)
async def test_a_default_must_be_one_of_the_models_that_handles_that_kind(
    client, mock_models, defaults
):
    _, _, _, h = await enterprise()
    r = await models_put(client, h, slots=[slot("alpha", kinds=["text"])], defaults=defaults)
    assert r.status_code == 422, r.text


async def test_a_model_must_tick_at_least_one_kind_and_names_must_differ(client, mock_models):
    _, _, _, h = await enterprise()
    assert (await models_put(client, h, slots=[slot("alpha", kinds=[])])).status_code == 422
    two = [slot("alpha"), slot("alpha", model_name="other")]
    assert (await models_put(client, h, slots=two)).status_code == 422


def test_settings_saved_in_the_first_shape_are_converted_without_losing_anything():
    from a11y_core.config.definitions import ByokConfig

    old = {
        "enabled": True,
        "slots": [
            {
                "id": "text",
                "provider_type": "azure_openai",
                "base_url": AZURE_URL,
                "model_name": "gpt-6-luna",
                "api_key": {"$secret": True, "plaintext": "azure-key-0123456789-GU1V"},
                "enabled": True,
            },
            {"id": "image", "same_as": "text", "enabled": True},
            {
                "id": "audio",
                "provider_type": "openai_compatible",
                "base_url": "https://models.example.com/v1",
                "model_name": "stt",
                "enabled": True,
            },
        ],
    }
    cfg = ByokConfig.model_validate(old)
    by = {m.id: m for m in cfg.own_models}
    assert by["text"].kinds == ["text", "image"] and by["text"].options["api_style"] == "responses"
    assert by["audio"].kinds == ["audio"]
    assert (
        cfg.defaults.text == "text"
        and cfg.defaults.image == "text"
        and cfg.defaults.audio == "audio"
    )
    assert not hasattr(cfg, "slots")


# --- platform defaults: one default model per kind of work ------------------------------------------------------------------


async def test_a_default_model_serves_every_task_that_has_none_of_its_own(client, ai):
    cfg = get_config()
    await cfg.save(
        "ai.providers", Scope.GLOBAL, "", {"items": [prov("p")]}, comment="test-ai", actor=None
    )
    await cfg.save(
        "ai.models",
        Scope.GLOBAL,
        "",
        {"items": [model("txt", "p", caps=("text", "json")), model("vis", "p", caps=("vision",))]},
        comment="test-ai",
        actor=None,
    )
    org, user, _ = await make_org(plan="ENTERPRISE")
    with pytest.raises(AIUnavailable):  # nothing chosen yet
        await get_gateway().complete(req(org, "tool_text"))
    sa = super_admin_headers()
    d = (await client.get("/admin/ai/defaults", headers=sa)).json()
    assert [o["id"] for o in d["options"]["text"]] == ["txt"] and [
        o["id"] for o in d["options"]["image"]
    ] == ["vis"]
    ok = await client.put(
        "/admin/ai/defaults", headers=sa, json={"text": "txt", "image": "vis", "comment": "test-ai"}
    )
    assert ok.status_code == 200
    r = await get_gateway().complete(req(org, "tool_text"))
    assert r.model_id == "txt" and not r.byok
    pic = LLMRequest("alt_text", [Message("user", "x")], org_id=org)
    assert (await get_gateway().complete(pic)).model_id == "vis"
    # a task with its own model keeps it
    await cfg.save(
        "ai.route.tool_text",
        Scope.GLOBAL,
        "",
        {"primary_model_id": "vis"},
        comment="test-ai",
        actor=None,
    )
    # (vis cannot do text, so the route is skipped and the chain is empty: the task's own choice is respected, not overridden)
    with pytest.raises(AIUnavailable):
        await get_gateway().complete(req(org, "tool_text"))


async def test_a_default_must_be_a_model_that_can_do_that_kind_of_work(client):
    cfg = get_config()
    await cfg.save(
        "ai.providers", Scope.GLOBAL, "", {"items": [prov("p")]}, comment="test-ai", actor=None
    )
    await cfg.save(
        "ai.models", Scope.GLOBAL, "", {"items": [model("txt", "p")]}, comment="test-ai", actor=None
    )
    sa = super_admin_headers()
    r = await client.put(
        "/admin/ai/defaults", headers=sa, json={"image": "txt", "comment": "test-ai"}
    )
    assert r.status_code == 422 and r.json()["field"] == "image"
    r = await client.put(
        "/admin/ai/defaults", headers=sa, json={"text": "ghost", "comment": "test-ai"}
    )
    assert r.status_code == 422
    org, user, _ = await make_org(plan="GROWTH")
    assert (await client.get("/admin/ai/defaults", headers=auth(org, user))).status_code == 403


async def test_a_default_text_model_makes_the_ai_tools_available_without_routing_each_task(
    client, ai
):
    cfg = get_config()
    await cfg.save(
        "ai.providers", Scope.GLOBAL, "", {"items": [prov("p")]}, comment="test-ai", actor=None
    )
    await cfg.save(
        "ai.models", Scope.GLOBAL, "", {"items": [model("txt", "p")]}, comment="test-ai", actor=None
    )
    org, user, _ = await make_org(plan="GROWTH")
    tools = lambda d: {t["id"]: t for t in d["tools"]}  # noqa: E731
    d = (await client.get("/tools", headers=auth(org, user))).json()
    assert tools(d)["text"]["reason"] == "not_configured"
    await cfg.save("ai.defaults", Scope.GLOBAL, "", {"text": "txt"}, comment="test-ai", actor=None)
    d = (await client.get("/tools", headers=auth(org, user))).json()
    assert all(tools(d)[t]["available"] for t in ("text", "translations", "editing", "promptly"))
    ai.replies = ["Hello"]
    r = await client.post(
        "/tools/text/run", headers=auth(org, user), json={"inputs": {"prompt": "hi"}}
    )
    assert r.status_code == 200 and r.json()["output"]["text"] == "Hello"


async def test_quick_add_takes_kinds_the_full_address_and_makes_defaults(client):
    cfg = get_config()
    sa = super_admin_headers()
    r = await client.post(
        "/admin/ai/quick-add",
        headers=sa,
        json={
            "preset": "azure_openai",
            "api_key": "azure-key-0123456789-GU1V",
            "endpoint": AZURE_URL,
            "model_name": "gpt-6-luna",
            "kinds": ["text", "image"],
            "make_default_for": ["image"],
            "comment": "test-ai",
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["default_for"] == ["image"]
    prov_ = next(
        p for p in (await cfg.effective("ai.providers")).value.items if p.id == "azure-openai"
    )
    assert prov_.base_url == "https://orjur-qa-openai-swe.cognitiveservices.azure.com"
    assert prov_.options == {"api_version": "2025-04-01-preview", "api_style": "responses"}
    m = next(
        m for m in (await cfg.effective("ai.models")).value.items if m.model_name == "gpt-6-luna"
    )
    assert set(m.capabilities) == {"text", "json", "tools", "vision"}
    d = (await cfg.effective("ai.defaults")).value
    assert d.image == m.id and d.text is None
    # a default for a kind the model is not ticked for is refused
    bad = await client.post(
        "/admin/ai/quick-add",
        headers=sa,
        json={
            "preset": "deepseek",
            "api_key": "sk-test-0123456789",
            "kinds": ["text"],
            "make_default_for": ["image"],
            "comment": "test-ai",
        },
    )
    assert bad.status_code == 422 and bad.json()["field"] == "make_default_for"
