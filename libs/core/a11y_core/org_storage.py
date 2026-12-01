"""An organisation's own object storage (ADR 0027).

An Enterprise organisation connects its own S3 bucket (or an S3-compatible store). New files are then written ONLY there:
there is no quiet fall back to the platform's storage if the bucket cannot be reached. A file records which target holds it
(`documents.storage_target`), and every read and delete goes to that target and no other.

Rules this module keeps:
* Nothing is written outside `a11y/<organisation>/` in the customer's bucket, so a bucket policy can be limited to that prefix.
* Access keys are encrypted with the platform master key, never returned, never logged. A connection is saved only after a
  full write / read / delete test passed in the same request.
* A custom endpoint must be public HTTPS (the scanner's address guard); only development hosts may be plain or private.
* Using it is checked at use time: the plan entitlement `byo_storage` and the platform kill switch. If either stops it, writes
  are refused with a reason; they never move to platform storage.
* A failing bucket marks the connection FAILING, tells the organisation's administrators once, and fails the job with a reason
  the person can act on. The job's pages are returned by the existing system-fault path."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import select, text

from . import billing
from .config import definitions as _definitions  # noqa: F401
from .config import get_config
from .config.crypto import get_box
from .db import tenant_session
from .models import AuditLog, OrgStorageConnection
from .ssrf import BlockedTarget, check_customer_endpoint, customer_endpoint
from .storage import ObjectNotFound, ObjectStore, S3Store, StorageError, org_prefix, store_for

log = logging.getLogger(__name__)
FEATURE = "byo_storage"

# What a person is told for each thing that can go wrong. Written for the organisation's administrator, who can fix it.
MESSAGES = {
    "bucket_not_found": "That bucket does not exist, or it is in a different account. Check the bucket name.",
    "wrong_region": "The bucket is in a different region from the one you entered. Check the region.",
    "bad_key": "The access key ID is not recognised. Check that it is correct and has not been deleted.",
    "bad_secret": "The secret access key does not match the access key ID.",
    "key_expired": "The access key has expired or been disabled.",
    "clock_skew": "The request was refused because the clock is out of step. This is usually temporary; try again in a minute.",
    "access_denied_write": "Access denied when writing. The key needs permission to put objects (s3:PutObject) under the a11y/ prefix.",
    "access_denied_read": "Access denied when reading. The key needs permission to get objects (s3:GetObject) under the a11y/ prefix.",
    "access_denied_delete": "Access denied when deleting. The key needs permission to delete objects (s3:DeleteObject) under the a11y/ prefix.",
    "unreachable": "We could not reach the storage address. Check the endpoint, and that it is reachable from the internet.",
    "endpoint_blocked": "That endpoint cannot be used. Only public HTTPS addresses are allowed.",
    "invalid_bucket": "That is not a valid bucket name.",
    "readback_mismatch": "We wrote a test file but read back something different. The store may be misconfigured.",
    "provider_error": "The storage provider returned an unexpected error.",
    "not_connected": "Your own storage is not connected.",
    "not_entitled": "Your plan no longer includes your own storage. Upgrade, or disconnect it to use the platform's storage.",
    "disabled_by_platform": "Your own storage has been switched off for your organisation by the platform team. Contact support.",
    "review_not_available": "Files in your own storage are not available to human reviewers.",
}


class OwnStorageError(StorageError):
    """A failure of the organisation's own storage. `user_message` is safe to show, and says what to do."""

    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.user_message = MESSAGES.get(code, MESSAGES["provider_error"])
        super().__init__(f"own storage: {code}" + (f" ({detail})" if detail else ""))


# --- testing a connection ------------------------------------------------------------------------------------


@dataclass
class TestResult:
    __test__ = False  # not a pytest class

    ok: bool
    code: str
    message: str
    steps: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    latency_ms: int = 0

    def public(self) -> dict:
        return {
            "ok": self.ok,
            "code": self.code,
            "message": self.message,
            "steps": self.steps,
            "warnings": self.warnings,
            "latency_ms": self.latency_ms,
        }


def classify(e: BaseException, step: str) -> str:
    """Turn a boto3 failure into one of our codes. Only error CODES are used, never the provider's message text."""
    from botocore.exceptions import (  # noqa: PLC0415
        ClientError,
        EndpointConnectionError,
        ParamValidationError,
        ReadTimeoutError,
    )
    from botocore.exceptions import (
        ConnectionError as BotoConnError,
    )

    if isinstance(e, ParamValidationError):
        return "invalid_bucket"
    if isinstance(e, (EndpointConnectionError, BotoConnError, ReadTimeoutError, TimeoutError)):
        return "unreachable"
    if isinstance(e, ClientError):
        code = str(e.response.get("Error", {}).get("Code", ""))
        http = int(e.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0) or 0)
        if code in ("NoSuchBucket",) or (http == 404 and code in ("404", "NotFound")):
            return "bucket_not_found"
        if code in ("InvalidAccessKeyId",):
            return "bad_key"
        if code in ("SignatureDoesNotMatch",):
            return "bad_secret"
        if code in ("ExpiredToken", "InvalidToken", "TokenRefreshRequired"):
            return "key_expired"
        if code in ("RequestTimeTooSkewed",):
            return "clock_skew"
        if code in (
            "AuthorizationHeaderMalformed",
            "PermanentRedirect",
            "IllegalLocationConstraintException",
            "AuthorizationQueryParametersError",
        ) or http in (301, 307):
            return "wrong_region"
        if code in ("AccessDenied", "AllAccessDisabled", "Forbidden", "403") or http == 403:
            return f"access_denied_{step}"
        return "provider_error"
    return "unreachable"


def check_endpoint(url: str | None) -> None:
    """Static check of a custom endpoint. Raises OwnStorageError('endpoint_blocked')."""
    if not url:
        return
    try:
        customer_endpoint(url)
    except BlockedTarget:
        raise OwnStorageError("endpoint_blocked") from None


async def check_endpoint_resolves(url: str | None) -> None:
    """The host must resolve only to public addresses (the same guard as the scanner)."""
    if not url:
        return
    try:
        await check_customer_endpoint(url)
    except BlockedTarget:
        raise OwnStorageError("endpoint_blocked") from None


def _client(
    *, endpoint: str | None, access_key: str, secret_key: str, bucket: str, region: str, quick=False
) -> S3Store:
    return S3Store(
        endpoint_url=endpoint or "",
        access_key=access_key,
        secret_key=secret_key,
        bucket=bucket,
        region=region,
        path_style=bool(endpoint),
        sse=not endpoint,  # real S3 always accepts the header; a compatible store may not
        max_attempts=1 if quick else 3,
        connect_timeout=5,
        read_timeout=15 if quick else 60,
    )


async def run_test(
    org_id: uuid.UUID,
    *,
    bucket: str,
    region: str,
    endpoint: str | None,
    access_key: str,
    secret_key: str,
) -> TestResult:
    """Write a small probe object under our prefix, read it back, delete it, and say exactly which step failed."""
    t0 = time.perf_counter()
    steps: list[dict] = []

    def done(ok: bool, code: str, warnings: list[str] | None = None) -> TestResult:
        return TestResult(
            ok,
            code,
            "Connected. We wrote, read and deleted a small test file." if ok else MESSAGES[code],
            steps,
            warnings or [],
            int((time.perf_counter() - t0) * 1000),
        )

    try:
        await check_endpoint_resolves(endpoint)
    except OwnStorageError as e:
        steps.append({"name": "endpoint", "ok": False})
        return done(False, e.code)
    steps.append({"name": "endpoint", "ok": True})

    c = _client(
        endpoint=endpoint,
        access_key=access_key,
        secret_key=secret_key,
        bucket=bucket,
        region=region,
        quick=True,
    ).client
    key = f"{org_prefix(org_id)}.probe/{uuid.uuid4()}"
    body = b"a11y connection test " + uuid.uuid4().hex.encode()
    warnings: list[str] = []

    async def step(name: str, fn, *a, **kw):
        try:
            r = await asyncio.wait_for(asyncio.to_thread(fn, *a, **kw), timeout=25)
        except Exception as e:  # noqa: BLE001
            steps.append({"name": name, "ok": False})
            return None, classify(e, name)
        steps.append({"name": name, "ok": True})
        return r, None

    _, err = await step("write", c.put_object, Bucket=bucket, Key=key, Body=body)
    if err:
        return done(False, err)
    got, err = await step("read", lambda: c.get_object(Bucket=bucket, Key=key)["Body"].read())
    if err:
        await step("delete", c.delete_object, Bucket=bucket, Key=key)
        return done(False, err)
    if got != body:
        await step("delete", c.delete_object, Bucket=bucket, Key=key)
        return done(False, "readback_mismatch")
    _, err = await step("delete", c.delete_object, Bucket=bucket, Key=key)
    if err:
        return done(False, err)
    # Listing is not needed to work, but without it a missing file looks like "access denied" instead of "not found".
    _, lerr = await step(
        "list", c.list_objects_v2, Bucket=bucket, Prefix=org_prefix(org_id), MaxKeys=1
    )
    if lerr:
        steps[-1]["ok"] = None  # not a failure: shown as "not allowed (optional)"
        warnings.append(
            "Listing is not allowed. That is fine, but allowing s3:ListBucket for the a11y/ prefix gives clearer errors."
        )
    return done(True, "ok", warnings)


# --- the stored connection -------------------------------------------------------------------------------------


def fingerprint(
    bucket: str, region: str, endpoint: str | None, access_key: str, secret: str
) -> str:
    return hashlib.sha256(
        "\x1f".join([bucket, region, endpoint or "", access_key, secret]).encode()
    ).hexdigest()


async def get_connection(org_id: uuid.UUID, db=None) -> OrgStorageConnection | None:
    if db is not None:
        return (
            await db.execute(
                select(OrgStorageConnection).where(OrgStorageConnection.organization_id == org_id)
            )
        ).scalar_one_or_none()
    async with tenant_session(org_id) as s:
        return await get_connection(org_id, s)


async def entitled(org_id: uuid.UUID) -> bool:
    async with tenant_session(org_id) as db:
        sub = await billing.load_subscription(db)
        return (await billing.entitlement(db, sub.plan_id, FEATURE)).enabled


async def killed(org_id: uuid.UUID) -> bool:
    return bool((await get_config().effective("security.kill", org_id=org_id)).value.storage)


_stores: dict[tuple, S3Store] = {}


def customer_store(conn: OrgStorageConnection) -> ObjectStore:
    """The object store for a saved connection. Cached per connection and credentials; the cache is never shared across
    organisations because the key includes the connection id."""
    key = (conn.id, conn.fingerprint)
    if key not in _stores:
        if len(_stores) > 256:
            _stores.clear()
        box = get_box()
        _stores[key] = _client(
            endpoint=conn.endpoint_url,
            access_key=box.decrypt(conn.access_key_ct or ""),
            secret_key=box.decrypt(conn.secret_key_ct or ""),
            bucket=conn.bucket,
            region=conn.aws_region,
        )
    return CustomerStore(_stores[key], conn.organization_id)


_reported: dict[tuple, float] = {}


def _report_failure(org_id: uuid.UUID, code: str) -> None:
    """Tell the system queue that this organisation's bucket failed. No database work here: callers often hold a
    transaction, and a second connection from the same request is how pools starve. Rate-limited per organisation."""
    now = time.monotonic()
    if now - _reported.get((org_id, code), -1e9) < 60:
        return
    _reported[(org_id, code)] = now
    try:
        from .celery_app import celery_app  # noqa: PLC0415

        celery_app.send_task("security.storage_failed", args=[str(org_id), code], queue="system")
    except Exception:  # noqa: BLE001 - never turn a storage error into a different one
        log.warning("could not queue the storage-failure task for %s", org_id)


class CustomerStore:
    """Wraps the customer's S3 store: keeps every key under our prefix, and turns failures into `OwnStorageError`s that say
    what to do, reporting each one so the organisation is told."""

    def __init__(self, inner: S3Store, org_id: uuid.UUID) -> None:
        self._inner = inner
        self._org_id = org_id
        self._prefix = org_prefix(org_id)

    def _guard(self, key: str) -> None:
        if not key.startswith(self._prefix) or ".." in key:
            raise OwnStorageError("provider_error", "key outside the organisation prefix")

    def _fail(self, e: StorageError, step: str) -> OwnStorageError:
        cause = e.__cause__
        code = classify(cause, step) if cause is not None else "provider_error"
        err = OwnStorageError(code, type(cause).__name__ if cause else "")
        _report_failure(self._org_id, code)
        return err

    async def put(self, key: str, data: bytes) -> None:
        self._guard(key)
        try:
            await self._inner.put(key, data)
        except StorageError as e:
            raise self._fail(e, "write") from e

    async def get(self, key: str) -> bytes:
        self._guard(key)
        try:
            return await self._inner.get(key)
        except ObjectNotFound:
            raise
        except StorageError as e:
            raise self._fail(e, "read") from e

    async def delete(self, key: str) -> None:
        self._guard(key)
        try:
            await self._inner.delete(key)
        except StorageError as e:
            raise self._fail(e, "delete") from e

    async def exists(self, key: str) -> bool:
        self._guard(key)
        try:
            return await self._inner.exists(key)
        except StorageError as e:
            raise self._fail(e, "read") from e


@dataclass(frozen=True)
class WriteTarget:
    store: ObjectStore
    target: str  # 'platform' | 'org'
    region: str


async def write_target(org_id: uuid.UUID, platform_region: str) -> WriteTarget:
    """Where a NEW file goes. If the organisation has its own storage switched on, it goes there or the job fails with a
    reason: there is no fall back to the platform's storage. Raises OwnStorageError."""
    conn = await get_connection(org_id)
    if conn is None or not conn.write_enabled:
        return WriteTarget(await store_for(platform_region), "platform", platform_region)
    if await killed(org_id):
        raise OwnStorageError("disabled_by_platform")
    if not await entitled(org_id):
        raise OwnStorageError("not_entitled")
    return WriteTarget(customer_store(conn), "org", platform_region)


async def store_of(doc, db=None) -> ObjectStore:
    """The store that holds this file. A file is read from, and deleted in, the place it was written, never anywhere else.
    Pass `db` when the caller already holds a tenant session (so we never open a second connection)."""
    if doc.storage_target != "org":
        return await store_for(doc.region)
    conn = await get_connection(doc.organization_id, db)
    if conn is None:
        # Not found under this session: the key was removed, or a reviewer's session cannot see customer credentials.
        raise OwnStorageError("not_connected")
    if await killed(doc.organization_id):
        raise OwnStorageError("disabled_by_platform")
    return customer_store(conn)


async def files_held(org_id: uuid.UUID, db=None) -> int:
    # Only files whose bytes are still there: a refused file's bytes are scrubbed at once and need nothing from the bucket.
    q = text(
        "SELECT count(*) FROM documents WHERE storage_target = 'org' AND status <> 'DELETED' AND storage_key IS NOT NULL"
    )
    if db is not None:
        return (await db.execute(q)).scalar_one()
    async with tenant_session(org_id) as s:
        return (await s.execute(q)).scalar_one()


# --- what the page shows, and the changes the administrator makes ----------------------------------------------


def policy_snippet(bucket: str, org_id: uuid.UUID) -> str:
    """The least-privilege policy the customer attaches to the key's user or role."""
    prefix = org_prefix(org_id)
    return json.dumps(
        {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Sid": "A11yObjects",
                    "Effect": "Allow",
                    "Action": ["s3:PutObject", "s3:GetObject", "s3:DeleteObject"],
                    "Resource": f"arn:aws:s3:::{bucket or 'YOUR-BUCKET'}/{prefix}*",
                },
                {
                    "Sid": "A11yList",
                    "Effect": "Allow",
                    "Action": "s3:ListBucket",
                    "Resource": f"arn:aws:s3:::{bucket or 'YOUR-BUCKET'}",
                    "Condition": {"StringLike": {"s3:prefix": [f"{prefix}*"]}},
                },
            ],
        },
        indent=2,
    )


async def public_state(org_id: uuid.UUID) -> dict:
    async with tenant_session(org_id) as db:
        c = await get_connection(org_id, db)
        held = await files_held(org_id, db)
    out: dict = {
        "prefix": org_prefix(org_id),
        "connected": c is not None,
        "files_held": held,
        "policy": policy_snippet(c.bucket if c else "", org_id),
        "killed": await killed(org_id),
    }
    if c is None:
        return out
    out |= {
        "bucket": c.bucket,
        "aws_region": c.aws_region,
        "endpoint_url": c.endpoint_url,
        "key_hint": c.key_hint,
        "write_enabled": c.write_enabled,
        "status": c.status,
        "status_since": c.status_since,
        "last_test": {
            "at": c.last_test_at,
            "ok": c.last_test_ok,
            "code": c.last_test_code,
            "message": c.last_test_detail,
        }
        if c.last_test_at
        else None,
        "last_failure": {"at": c.last_failure_at, "code": c.last_failure_code}
        if c.last_failure_at
        else None,
        "updated_at": c.updated_at,
    }
    return out


class StorageRefused(Exception):
    def __init__(self, field: str, message: str, code: str = "refused") -> None:
        super().__init__(message)
        self.field, self.message, self.code = field, message, code


async def _audit(org_id, actor, action: str, **detail) -> None:
    async with tenant_session(org_id) as db:
        db.add(AuditLog(organization_id=org_id, actor_user_id=actor, action=action, detail=detail))


async def tell_admins(org_id: uuid.UUID, area: str, what: str, who: str, dedupe: str) -> None:
    """Email the organisation's administrators about a change to its security settings. Never raises."""
    from . import notify  # noqa: PLC0415

    try:
        await notify.emit(
            "security.changed",
            org_id=org_id,
            recipients=await notify.org_admin_emails(org_id),
            variables={"area": area, "what": what, "who": who},
            dedupe_key=dedupe,
        )
    except Exception:  # noqa: BLE001
        log.exception("could not queue the security-change email for %s", org_id)


async def connect(
    org_id: uuid.UUID,
    actor_id: uuid.UUID,
    actor_email: str,
    *,
    bucket: str,
    region: str,
    endpoint: str | None,
    access_key: str | None,
    secret_key: str | None,
) -> TestResult:
    """Test, and only if the test passes save, the organisation's connection. Returns the test result; check `.ok`."""
    if not await entitled(org_id):
        raise StorageRefused(
            "", "Using your own storage is part of the Enterprise plan.", "not_in_plan"
        )
    if await killed(org_id):
        raise StorageRefused("", MESSAGES["disabled_by_platform"], "disabled_by_platform")
    existing = await get_connection(org_id)
    same_place = (
        existing is not None
        and existing.bucket == bucket
        and existing.aws_region == region
        and (existing.endpoint_url or None) == (endpoint or None)
    )
    if not access_key or not secret_key:
        # A different place always needs the key typed again: a stored key is never sent to an address it was not given for.
        if existing is None or not same_place:
            raise StorageRefused(
                "access_key_id",
                "Enter the access key and secret again when you change the bucket, region or endpoint.",
            )
        box = get_box()
        access_key = access_key or box.decrypt(existing.access_key_ct or "")
        secret_key = secret_key or box.decrypt(existing.secret_key_ct or "")
    if existing is not None and not same_place:
        held = await files_held(org_id)
        if held:
            raise StorageRefused(
                "bucket",
                f"{held} file{'s are' if held != 1 else ' is'} still stored in {existing.bucket}. "
                "They can only be read there, so keep that bucket until they have expired or been deleted.",
                "files_held",
            )
    result = await run_test(
        org_id,
        bucket=bucket,
        region=region,
        endpoint=endpoint,
        access_key=access_key,
        secret_key=secret_key,
    )
    now = datetime.now(UTC)
    if not result.ok:
        await _audit(
            org_id, actor_id, "security.storage.test_failed", bucket=bucket, code=result.code
        )
        return result
    box = get_box()
    fp = fingerprint(bucket, region, endpoint, access_key, secret_key)
    async with tenant_session(org_id) as db:
        c = await get_connection(org_id, db)
        if c is None:
            c = OrgStorageConnection(id=uuid.uuid4(), organization_id=org_id, created_by=actor_id)
            db.add(c)
        c.bucket, c.aws_region, c.endpoint_url = bucket, region, endpoint or None
        c.access_key_ct, c.secret_key_ct = box.encrypt(access_key), box.encrypt(secret_key)
        c.key_hint = access_key[-4:]
        c.fingerprint = fp
        c.write_enabled = True
        c.status, c.status_since = "HEALTHY", now
        c.last_test_at, c.last_test_ok, c.last_test_code, c.last_test_detail = (
            now,
            True,
            "ok",
            result.message,
        )
        c.updated_by, c.updated_at = actor_id, now
    _stores.clear()
    await _audit(
        org_id,
        actor_id,
        "security.storage.connected",
        bucket=bucket,
        region=region,
        endpoint=endpoint or None,
        key_hint=access_key[-4:],
    )
    await tell_admins(
        org_id,
        "Storage",
        f"Your own storage ({bucket}) was connected. New files are stored there.",
        actor_email,
        f"storage.connected:{org_id}:{now.isoformat()}",
    )
    return result


async def retest(org_id: uuid.UUID, actor_id: uuid.UUID | None) -> TestResult:
    """Test the saved connection with its stored key. Updates its health, so the page and the platform overview are current."""
    c = await get_connection(org_id)
    if c is None:
        raise StorageRefused("", MESSAGES["not_connected"], "not_connected")
    box = get_box()
    result = await run_test(
        org_id,
        bucket=c.bucket,
        region=c.aws_region,
        endpoint=c.endpoint_url,
        access_key=box.decrypt(c.access_key_ct or ""),
        secret_key=box.decrypt(c.secret_key_ct or ""),
    )
    now = datetime.now(UTC)
    async with tenant_session(org_id) as db:
        c = await get_connection(org_id, db)
        if c is not None:
            was = c.status
            c.last_test_at, c.last_test_ok, c.last_test_code = now, result.ok, result.code
            c.last_test_detail = result.message
            if result.ok and was != "HEALTHY":
                c.status, c.status_since = "HEALTHY", now
            elif not result.ok and was != "FAILING":
                c.status, c.status_since = "FAILING", now
                c.last_failure_at, c.last_failure_code = now, result.code
    await _audit(
        org_id,
        actor_id,
        "security.storage.tested",
        ok=result.ok,
        code=result.code,
    )
    return result


async def disconnect(org_id: uuid.UUID, actor_id: uuid.UUID, actor_email: str) -> int:
    """Stop writing to the organisation's bucket. Returns how many files are still held there. While files remain we keep the
    key (encrypted) so we can read and delete them; with none left the connection is removed entirely."""
    async with tenant_session(org_id) as db:
        c = await get_connection(org_id, db)
        if c is None:
            raise StorageRefused("", MESSAGES["not_connected"], "not_connected")
        held = await files_held(org_id, db)
        bucket = c.bucket
        if held:
            c.write_enabled = False
            c.updated_by, c.updated_at = actor_id, datetime.now(UTC)
        else:
            await db.delete(c)
    _stores.clear()
    await _audit(org_id, actor_id, "security.storage.disconnected", bucket=bucket, files_held=held)
    await tell_admins(
        org_id,
        "Storage",
        f"Your own storage ({bucket}) was disconnected. New files go to the platform's storage"
        + (
            f"; {held} existing file{'s' if held != 1 else ''} stay in your bucket until they expire."
            if held
            else "."
        ),
        actor_email,
        f"storage.disconnected:{org_id}:{datetime.now(UTC).isoformat()}",
    )
    return held


async def release_if_empty(org_id: uuid.UUID) -> bool:
    """After the last file in a disconnected bucket is deleted, remove the stored key. Returns True if it was removed."""
    async with tenant_session(org_id) as db:
        c = await get_connection(org_id, db)
        if c is None or c.write_enabled or await files_held(org_id, db):
            return False
        await db.delete(c)
    _stores.clear()
    return True


# --- failure handling (system queue) ---------------------------------------------------------------------------


async def mark_failing(org_id: uuid.UUID, code: str) -> bool:
    """Record that the bucket failed. Tells the organisation's administrators once per failure, not once per file."""
    now = datetime.now(UTC)
    async with tenant_session(org_id) as db:
        c = await get_connection(org_id, db)
        if c is None:
            return False
        first = c.status != "FAILING"
        if first:
            c.status, c.status_since = "FAILING", now
        c.last_failure_at, c.last_failure_code = now, code
        bucket, since = c.bucket, c.status_since
    if not first:
        return False
    await _audit(org_id, None, "security.storage.failed", bucket=bucket, code=code)
    from . import notify  # noqa: PLC0415

    try:
        await notify.emit(
            "security.storage_failed",
            org_id=org_id,
            recipients=await notify.org_admin_emails(org_id),
            variables={"bucket": bucket, "reason": MESSAGES.get(code, MESSAGES["provider_error"])},
            dedupe_key=f"storage.failed:{org_id}:{since.isoformat()}",
        )
    except Exception:  # noqa: BLE001
        log.exception("could not queue the storage-failure email for %s", org_id)
    return True


def _register_tasks() -> None:
    from .celery_app import celery_app  # noqa: PLC0415
    from .db import dispose_engines  # noqa: PLC0415

    @celery_app.task(name="security.storage_failed", acks_late=True)
    def storage_failed(org_id: str, code: str) -> bool:
        async def run() -> bool:
            try:
                return await mark_failing(uuid.UUID(org_id), code)
            finally:
                await dispose_engines()

        return asyncio.run(run())


_register_tasks()
