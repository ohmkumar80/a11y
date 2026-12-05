# ruff: noqa: S608  (the only text put into the SQL is this module's own constant column list; every value is a bound parameter)
"""The test-account login of a project, used to audit pages behind a sign-in (ADR 0036, US-230).

Rules that hold everywhere this module is used:
* the username and password are encrypted with the platform master key and are never returned, logged or put in an error;
* only the web worker reads them back (``load_secret``), to sign in at the start of an audit;
* three failed sign-ins in a row stop the login being used until someone tests it successfully, so a schedule cannot lock the customer's test account.
"""

from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass
from urllib.parse import urlsplit

from sqlalchemy import text

from .config.crypto import get_box
from .db import tenant_session
from .site_urls import normalise_url, site_key
from .ssrf import BlockedTarget, dev_allow_hosts, parse_url

log = logging.getLogger(__name__)

FEATURE = "authenticated_scans"
LOCK_AFTER = 3
TESTS_PER_HOUR = 5
MAX_SELECTOR = 200

# What a person is told. Nothing from the customer's site is repeated: a page can put anything in an error message.
MESSAGES = {
    "login_unreachable": "We could not open the sign-in page. Check the address and that the site is up.",
    "login_form_not_found": "We could not find the username or password field on the sign-in page. Enter the selectors for them under “Fields”.",
    "login_rejected": "The site did not accept the username and password, or the page still looks like a sign-in page afterwards.",
    "login_needs_verification": "The site asked for a verification code or a second step. Use a test account that does not need one.",
    "login_captcha": "The sign-in page shows a CAPTCHA, which we cannot complete. Use a test account or address that does not show one.",
    "login_redirected_away": "The sign-in address leads to a page on another website, so we did not type the password there. Use the site's own sign-in page.",
    "login_timeout": "Signing in took too long.",
    "login_failing": "Signing in failed three times in a row, so it is paused to protect the test account. Test the login again to resume.",
    "login_required": "The site sent us back to the sign-in page, so this page was not audited.",
    "logout_page": "This address looks like a sign-out page, so it was not opened. Opening it would end the session.",
    "off_site": "This page is not on the project's site, so it was not opened with the login.",
    "login_error": "Signing in did not finish.",
}
# Failures that say nothing about the password: they do not count towards the lock-out.
NOT_THE_PASSWORD = {"login_unreachable", "login_timeout", "login_error"}


class LoginRefused(Exception):
    """The login cannot be saved or used. ``field`` names the form field to focus; the message is for the person."""

    def __init__(self, field: str, message: str, code: str = "invalid") -> None:
        super().__init__(message)
        self.field, self.message, self.code = field, message, code


@dataclass
class LoginSecret:
    """What the worker needs to sign in. Never serialised, never logged."""

    login_url: str
    username: str
    password: str
    username_selector: str | None
    password_selector: str | None
    submit_selector: str | None
    success_selector: str | None
    screenshots: bool
    site_host: str

    def __repr__(self) -> str:  # a stray log line or traceback must not print the password
        return f"LoginSecret(login_url={self.login_url!r}, username=•••, password=•••)"


def mask_username(u: str) -> str:
    """``test.user@example.com`` -> ``te•••@example.com``: enough to tell which account is saved."""
    u = u.strip()
    local, at, domain = u.partition("@")
    head = local[:2]
    return f"{head}•••{at}{domain}"[:80]


_SELECTOR_BAD = re.compile(r"[\x00-\x1f\x7f]|</?script|javascript:", re.I)


def clean_selector(value: str | None, field: str) -> str | None:
    v = (value or "").strip()
    if not v:
        return None
    if len(v) > MAX_SELECTOR or _SELECTOR_BAD.search(v):
        raise LoginRefused(
            field, "Enter a CSS selector of at most 200 characters, like #email.", "bad_selector"
        )
    return v


def check_login_url(url: str, project_host: str | None) -> str:
    """The sign-in address must be https (or an allowed development host) and on the project's own site."""
    clean = normalise_url(url or "")
    if clean is None:
        raise LoginRefused(
            "login_url",
            "Enter the full address of the sign-in page, like https://example.com/login.",
        )
    try:
        scheme, host, _ = parse_url(clean)
    except BlockedTarget as e:
        raise LoginRefused("login_url", e.message, e.code) from None
    if scheme != "https" and host not in dev_allow_hosts():
        raise LoginRefused(
            "login_url",
            "The sign-in page must use https, so the password is not sent in the clear.",
            "not_https",
        )
    if not project_host or site_key(clean) != site_key(f"https://{project_host}/"):
        raise LoginRefused(
            "login_url",
            f"The sign-in page must be on this project's site ({project_host}).",
            "other_site",
        )
    return clean


def is_logout_url(url: str) -> bool:
    p = urlsplit(url)
    return bool(
        re.search(r"(log[-_]?out|sign[-_]?out|disconnect)", (p.path + "?" + p.query).lower())
    )


# --- storing ------------------------------------------------------------------------------------------------------------------------
async def save(
    org_id: uuid.UUID,
    actor_id: uuid.UUID,
    project_id: uuid.UUID,
    project_host: str | None,
    *,
    login_url: str,
    username: str | None,
    password: str | None,
    username_selector: str | None = None,
    password_selector: str | None = None,
    submit_selector: str | None = None,
    success_selector: str | None = None,
    screenshots: bool = False,
    enabled: bool = True,
) -> None:
    """Create the login, or replace it. On a replace, a blank username or password keeps the saved one. A changed address, username
    or password makes the login untested again and clears the failure count."""
    url = check_login_url(login_url, project_host)
    sels = {
        "username_selector": clean_selector(username_selector, "username_selector"),
        "password_selector": clean_selector(password_selector, "password_selector"),
        "submit_selector": clean_selector(submit_selector, "submit_selector"),
        "success_selector": clean_selector(success_selector, "success_selector"),
    }
    username, password = (username or "").strip(), password or ""
    if len(username) > 200 or len(password) > 200:
        raise LoginRefused("password", "The username and password can be at most 200 characters.")
    box = get_box()
    async with tenant_session(org_id, user_id=actor_id, org_admin=True) as db:
        row = (
            await db.execute(
                text(
                    "SELECT id, login_url, username_ct, password_ct, username_hint FROM project_logins WHERE project_id=:p FOR UPDATE"
                ),
                {"p": project_id},
            )
        ).first()
        if row is None and (not username or not password):
            raise LoginRefused(
                "username" if not username else "password",
                "Enter the test account's username and password.",
                "required",
            )
        changed = row is None or url != row.login_url or bool(username) or bool(password)
        user_ct = box.encrypt(username) if username else row.username_ct
        pass_ct = box.encrypt(password) if password else row.password_ct
        hint = mask_username(username) if username else row.username_hint
        values = {
            "p": project_id, "o": org_id, "u": url, "uc": user_ct, "pc": pass_ct, "h": hint, "by": actor_id,
            "shots": screenshots, "en": enabled, "reset": changed, **sels,
        }  # fmt: skip
        if row is None:
            await db.execute(
                text(
                    "INSERT INTO project_logins (id, organization_id, project_id, login_url, username_ct, password_ct, username_hint, "
                    "username_selector, password_selector, submit_selector, success_selector, screenshots, enabled, created_by, updated_by) "
                    "VALUES (gen_random_uuid(), :o, :p, :u, :uc, :pc, :h, :username_selector, :password_selector, :submit_selector, "
                    ":success_selector, :shots, :en, :by, :by)"
                ),
                values,
            )
        else:
            await db.execute(
                text(
                    "UPDATE project_logins SET login_url=:u, username_ct=:uc, password_ct=:pc, username_hint=:h, "
                    "username_selector=:username_selector, password_selector=:password_selector, submit_selector=:submit_selector, "
                    "success_selector=:success_selector, screenshots=:shots, enabled=:en, updated_by=:by, updated_at=now(), "
                    "status=CASE WHEN :reset THEN 'UNTESTED' ELSE status END, "
                    "consecutive_failures=CASE WHEN :reset THEN 0 ELSE consecutive_failures END, "
                    "last_test_ok=CASE WHEN :reset THEN NULL ELSE last_test_ok END, "
                    "last_test_code=CASE WHEN :reset THEN NULL ELSE last_test_code END, "
                    "last_test_detail=CASE WHEN :reset THEN NULL ELSE last_test_detail END "
                    "WHERE project_id=:p"
                ),
                values,
            )


async def remove(org_id: uuid.UUID, actor_id: uuid.UUID, project_id: uuid.UUID) -> bool:
    async with tenant_session(org_id, user_id=actor_id, org_admin=True) as db:
        n = await db.execute(
            text("DELETE FROM project_logins WHERE project_id=:p"), {"p": project_id}
        )
    return bool(n.rowcount)


async def set_enabled(
    org_id: uuid.UUID, actor_id: uuid.UUID, project_id: uuid.UUID, enabled: bool
) -> bool:
    async with tenant_session(org_id, user_id=actor_id, org_admin=True) as db:
        n = await db.execute(
            text(
                "UPDATE project_logins SET enabled=:e, updated_by=:u, updated_at=now() WHERE project_id=:p"
            ),
            {"e": enabled, "u": actor_id, "p": project_id},
        )
    return bool(n.rowcount)


# --- reading ------------------------------------------------------------------------------------------------------------------------
PUBLIC_COLUMNS = (
    "login_url, username_hint, username_selector, password_selector, submit_selector, success_selector, screenshots, enabled, "
    "status, consecutive_failures, (testing_since > now() - interval '3 minutes') AS testing, last_test_at, last_test_ok, last_test_code, last_test_detail, last_landed_path, last_used_at, updated_at"
)


async def public_state(db, project_id: uuid.UUID) -> dict | None:
    """What the page may show. No ciphertext, no password, no username (only the masked hint)."""
    r = (
        await db.execute(
            text(f"SELECT {PUBLIC_COLUMNS} FROM project_logins WHERE project_id=:p"),
            {"p": project_id},
        )
    ).first()
    if r is None:
        return None
    d = dict(r._mapping)
    d["testing"] = bool(d["testing"])
    d["usable"] = bool(d["enabled"]) and d["status"] != "FAILING"
    d["paused"] = d["status"] == "FAILING" and d["consecutive_failures"] >= LOCK_AFTER
    d["message"] = MESSAGES.get(d["last_test_code"] or "") if not d["last_test_ok"] else None
    for k in ("last_test_at", "last_used_at", "updated_at"):
        d[k] = d[k].isoformat() if d[k] else None
    return d


async def usable_for_audit(db, project_id: uuid.UUID) -> str | None:
    """None when audits of this project can sign in; otherwise the code saying why not ('no_login', 'disabled' or 'login_failing')."""
    r = (
        await db.execute(
            text("SELECT enabled, status FROM project_logins WHERE project_id=:p"),
            {"p": project_id},
        )
    ).first()
    if r is None:
        return "no_login"
    if r.status == "FAILING":
        return "login_failing"
    return None if r.enabled else "disabled"


async def load_secret(
    org_id: uuid.UUID, project_id: uuid.UUID, site_host: str
) -> LoginSecret | None:
    """For the web worker only: decrypts the credentials. Returns None if there is no login."""
    async with tenant_session(org_id, org_admin=True) as db:
        r = (
            await db.execute(
                text(
                    "SELECT login_url, username_ct, password_ct, username_selector, password_selector, submit_selector, "
                    "success_selector, screenshots FROM project_logins WHERE project_id=:p"
                ),
                {"p": project_id},
            )
        ).first()
    if r is None:
        return None
    box = get_box()
    return LoginSecret(
        login_url=r.login_url,
        username=box.decrypt(r.username_ct),
        password=box.decrypt(r.password_ct),
        username_selector=r.username_selector,
        password_selector=r.password_selector,
        submit_selector=r.submit_selector,
        success_selector=r.success_selector,
        screenshots=r.screenshots,
        site_host=site_host,
    )


async def begin_test(org_id: uuid.UUID, actor_id: uuid.UUID, project_id: uuid.UUID) -> None:
    """Refuses a sixth test in an hour, and marks one as running so the page can show it. A test that never reports back stops showing after three minutes."""
    async with tenant_session(org_id, user_id=actor_id, org_admin=True) as db:
        r = (
            await db.execute(
                text(
                    "SELECT (testing_since > now() - interval '3 minutes') AS busy FROM project_logins WHERE project_id=:p FOR UPDATE"
                ),
                {"p": project_id},
            )
        ).first()
        if r is None:
            raise LoginRefused("", "This project has no login to test.", "no_login")
        if r.busy:
            raise LoginRefused("", "A test is already running.", "test_running")
        if await recent_tests(db, project_id) >= TESTS_PER_HOUR:
            raise LoginRefused(
                "", "The login can be tested five times an hour. Try again later.", "too_many_tests"
            )
        await db.execute(
            text("UPDATE project_logins SET testing_since=now() WHERE project_id=:p"),
            {"p": project_id},
        )


async def recent_tests(db, project_id: uuid.UUID) -> int:
    return (
        await db.execute(
            text(
                "SELECT count(*) FROM audit_log WHERE action='project.login_tested' AND detail->>'project_id'=:p "
                "AND created_at > now() - interval '1 hour'"
            ),
            {"p": str(project_id)},
        )
    ).scalar_one()


async def record_result(
    org_id: uuid.UUID,
    project_id: uuid.UUID,
    ok: bool,
    code: str | None,
    landed_path: str | None = None,
    *,
    from_audit: bool = False,
) -> None:
    """Remember how a sign-in went. A success clears the failure count. A failure counts towards the lock-out unless it says nothing about
    the password (the site was down, it timed out). Never raises: losing this note must not fail an audit."""
    try:
        async with tenant_session(org_id, org_admin=True) as db:
            await db.execute(
                text(
                    "UPDATE project_logins SET last_test_at=now(), last_test_ok=:ok, last_test_code=:c, "
                    "last_test_detail=:d, last_landed_path=:lp, testing_since=NULL, last_used_at=CASE WHEN :au THEN now() ELSE last_used_at END, "
                    "consecutive_failures=CASE WHEN :ok THEN 0 WHEN :counts THEN consecutive_failures+1 ELSE consecutive_failures END, "
                    "status=CASE WHEN :ok THEN 'WORKING' "
                    "WHEN :counts AND consecutive_failures+1 >= :lock THEN 'FAILING' "
                    "WHEN :counts AND status <> 'FAILING' THEN 'UNTESTED' ELSE status END "
                    "WHERE project_id=:p"
                ),
                {
                    "p": project_id, "ok": ok, "c": None if ok else code,
                    "d": None if ok else MESSAGES.get(code or "", MESSAGES["login_error"]),
                    "lp": (landed_path or "")[:300] or None, "au": from_audit,
                    "counts": (not ok) and (code not in NOT_THE_PASSWORD), "lock": LOCK_AFTER,
                },
            )  # fmt: skip
    except Exception:  # noqa: BLE001
        log.exception("could not record the sign-in result for project %s", project_id)
