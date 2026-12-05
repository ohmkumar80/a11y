"""Signs in to a project's site with its test account (ADR 0036).

Rules this file keeps:
* the credential is typed only into a page on the site's own host (checked before every field is filled);
* nothing from the customer's site and nothing we typed is put in an error, a log line or a result: failures are a code from ``MESSAGES``;
* the session (cookies and storage) is returned in memory to the caller and is never written anywhere here;
* after signing in nothing is clicked or submitted: this module only opens the sign-in page.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from a11y_core.project_logins import LoginSecret
from a11y_core.site_urls import site_key
from a11y_core.ssrf import BlockedTarget, check_url
from playwright.async_api import Browser
from playwright.async_api import Error as PlaywrightError

from .scanner import ScanOptions, _Guard, _prepare_page

log = logging.getLogger(__name__)

USERNAME_CANDIDATES = (
    'input[autocomplete="username"]',
    'input[type="email"]',
    'input[name*="email" i]',
    'input[id*="email" i]',
    'input[name*="user" i]',
    'input[id*="user" i]',
    'input[name*="login" i]',
    'input[id*="login" i]',
    'input[type="text"]',
    "input:not([type])",
)
SUBMIT_CANDIDATES = (
    'button[type="submit"]',
    'input[type="submit"]',
    "button:not([type])",
)
CAPTCHA = 'iframe[src*="recaptcha"], iframe[src*="hcaptcha"], iframe[src*="turnstile"], .g-recaptcha, .h-captcha, .cf-turnstile'
VERIFY_FIELD = (
    'input[autocomplete="one-time-code"], input[name*="otp" i], input[id*="otp" i], input[name*="totp" i], '
    'input[name*="mfa" i], input[name*="verification" i], input[id*="verification" i], input[name*="2fa" i]'
)
VERIFY_TEXT = re.compile(
    r"verification code|two[- ]factor|2[- ]step|authenticator app|one[- ]time (code|password)",
    re.I,
)
WAIT_MS = 10_000


@dataclass
class LoginResult:
    ok: bool
    code: str | None = None
    landed_path: str | None = None
    state: dict | None = field(default=None, repr=False)  # the session; in memory only


class _Stop(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _path(url: str) -> str:
    return urlsplit(url).path.rstrip("/") or "/"


def on_login_page(url: str | None, login_url: str) -> bool:
    """A page that sent the browser back to the sign-in page (the session ended)."""
    return bool(url) and site_key(url) == site_key(login_url) and _path(url) == _path(login_url)


async def _visible(page, selector: str):
    """The first visible element for a selector, or None. A selector the browser rejects counts as not found."""
    try:
        loc = page.locator(selector)
        for i in range(min(await loc.count(), 6)):
            el = loc.nth(i)
            if await el.is_visible():
                return el
    except PlaywrightError:
        return None
    return None


async def _first_visible(page, selectors) -> object | None:
    for sel in selectors:
        el = await _visible(page, sel)
        if el is not None:
            return el
    return None


def _same_site(page, secret: LoginSecret) -> None:
    if site_key(page.url) != site_key(secret.login_url):
        raise _Stop("login_redirected_away")


async def _wait_for(check, timeout_ms: int = WAIT_MS):
    """Poll an async check until it returns something truthy."""
    waited = 0
    while waited <= timeout_ms:
        got = await check()
        if got:
            return got
        await asyncio.sleep(0.25)
        waited += 250
    return None


async def _submit(page, secret: LoginSecret, within) -> None:
    if secret.submit_selector:
        btn = await _visible(page, secret.submit_selector)
        if btn is None:
            raise _Stop("login_form_not_found")
        await btn.click(timeout=5000)
        return
    btn = await _first_visible(page, SUBMIT_CANDIDATES)
    if btn is not None:
        await btn.click(timeout=5000)
    else:
        await within.press("Enter", timeout=5000)


async def _settle(page) -> None:
    try:
        await page.wait_for_load_state("networkidle", timeout=6000)
    except PlaywrightError:
        pass


async def _refuse_if_blocked(page) -> None:
    if await _visible(page, CAPTCHA) is not None:
        raise _Stop("login_captcha")
    if await _visible(page, VERIFY_FIELD) is not None:
        raise _Stop("login_needs_verification")
    try:
        body = await page.inner_text("body", timeout=3000)
    except PlaywrightError:
        return
    if (
        VERIFY_TEXT.search(body[:4000])
        and await _first_visible(page, ('input[type="password"]',)) is None
    ):
        raise _Stop("login_needs_verification")


async def _do_sign_in(page, secret: LoginSecret, opts: ScanOptions) -> str:
    try:
        resp = await page.goto(
            secret.login_url, wait_until="load", timeout=opts.page_timeout_s * 1000
        )
    except PlaywrightError as e:
        raise _Stop("login_timeout" if "Timeout" in str(e) else "login_unreachable") from None
    if resp is None or resp.status >= 400:
        raise _Stop("login_unreachable")
    _same_site(page, secret)
    await _settle(page)
    if await _visible(page, CAPTCHA) is not None:
        raise _Stop("login_captcha")

    password = await _visible(page, secret.password_selector or 'input[type="password"]')
    username = await _visible(page, secret.username_selector) if secret.username_selector else None
    if username is None and secret.username_selector is None:
        username = await _first_visible(page, USERNAME_CANDIDATES)
    if secret.username_selector and username is None:
        raise _Stop("login_form_not_found")

    if username is not None:
        _same_site(page, secret)
        await username.fill(secret.username, timeout=5000)
    elif password is None:
        raise _Stop("login_form_not_found")

    if password is None:  # a two-step sign-in: the password field arrives after the username
        await _submit(page, secret, username)
        await _settle(page)
        _same_site(page, secret)
        await _refuse_if_blocked(page)
        password = await _wait_for(
            lambda: _visible(page, secret.password_selector or 'input[type="password"]')
        )
        if password is None:
            raise _Stop("login_form_not_found")

    _same_site(page, secret)  # the password goes only into a page on the site's own host
    await password.fill(secret.password, timeout=5000)
    await _submit(page, secret, password)
    await _settle(page)
    await _refuse_if_blocked(page)

    if secret.success_selector:
        ok = await _wait_for(lambda: _visible(page, secret.success_selector))
        if ok is None:
            raise _Stop("login_rejected")
    else:

        async def gone() -> bool:
            return await _visible(
                page, secret.password_selector or 'input[type="password"]'
            ) is None and not on_login_page(page.url, secret.login_url)

        if not await _wait_for(gone):
            await _refuse_if_blocked(page)
            raise _Stop("login_rejected")
    return _path(page.url)


async def sign_in(
    browser: Browser, secret: LoginSecret, opts: ScanOptions, guard: _Guard | None = None
) -> LoginResult:
    """Never raises. On success ``state`` is the browser session to give each page's context."""
    guard = guard or _Guard(opts)
    try:
        await check_url(secret.login_url, ports=opts.ports)
    except BlockedTarget:
        return LoginResult(False, "login_unreachable")
    ctx, page = await _prepare_page(browser, guard)
    try:
        landed = await asyncio.wait_for(
            _do_sign_in(page, secret, opts), timeout=opts.page_timeout_s * 3
        )
        return LoginResult(True, None, landed, await ctx.storage_state())
    except _Stop as e:
        return LoginResult(False, e.code)
    except TimeoutError:
        return LoginResult(False, "login_timeout")
    except PlaywrightError:
        return LoginResult(
            False, "login_error"
        )  # the message is not kept: it may name what we typed into
    except Exception:  # noqa: BLE001
        log.error(
            "sign-in crashed (details withheld)"
        )  # no exception text: it could hold the credential
        return LoginResult(False, "login_error")
    finally:
        await ctx.close()
