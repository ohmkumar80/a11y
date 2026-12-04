"""Signing in during a real audit (ADR 0036): Chromium against a fixture site with sign-in pages of every awkward kind."""

import threading
import uuid
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

import pytest
from a11y_core.project_logins import LoginSecret
from a11y_core.settings import get_settings
from a11y_web_audit.login import sign_in
from a11y_web_audit.scanner import ScanOptions, SignInFailed, scan_site
from playwright.async_api import async_playwright

USER, PASS = "qa-tester", "S3cret-pass-for-tests"
HITS: Counter = Counter()  # "GET /path" and "POST /path" -> how many times each was asked for
POSTED: list[tuple[str, dict]] = []  # every form the fixture received, with the host it arrived at
SESSIONS: set[str] = set()
STATE = {"expired_once": False, "always_expire": False}


def page(title: str, body: str) -> bytes:
    return f'<!doctype html><html lang="en"><head><title>{title}</title></head><body><main><h1>{title}</h1>{body}</main></body></html>'.encode()


FORM = (
    '<form method="post"><label for="u">Username</label><input id="u" name="username" type="text">'
    '<label for="p">Password</label><input id="p" name="password" type="password"><button type="submit">Sign in</button></form>'
)
STEP1 = '<form method="post"><label for="u">Email</label><input id="u" name="email" type="text"><button type="submit">Next</button></form>'
STEP2 = '<form method="post"><label for="p">Password</label><input id="p" name="password" type="password"><button type="submit">Sign in</button></form>'


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, code, body=b"", ctype="text/html", headers=()):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def redirect(self, to, headers=()):
        self.reply(302, b"", headers=[("Location", to), *headers])

    def session(self) -> str | None:
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "sid" and v in SESSIONS:
                return v
        return None

    def new_session(self):
        sid = uuid.uuid4().hex
        SESSIONS.add(sid)
        return ("Set-Cookie", f"sid={sid}; Path=/; HttpOnly")

    def do_GET(self):  # noqa: N802
        path = self.path.split("?")[0]
        HITS[f"GET {path}"] += 1
        if path == "/login":
            return self.reply(200, page("Sign in", FORM))
        if path == "/login-two-step":
            return self.reply(200, page("Sign in", STEP1))
        if path == "/login-two-step/password":
            return self.reply(200, page("Sign in", STEP2))
        if path == "/login-captcha":
            return self.reply(
                200, page("Sign in", FORM + '<div class="g-recaptcha">I am not a robot</div>')
            )
        if path == "/login-verify" or path == "/verify":
            return self.reply(
                200,
                page(
                    "Sign in",
                    FORM
                    if path == "/login-verify"
                    else '<input name="otp" autocomplete="one-time-code">',
                ),
            )
        if path == "/login-away":
            return self.redirect(f"http://localhost:{self.server.server_address[1]}/login")
        if path == "/logout":
            SESSIONS.discard(self.session() or "")
            return self.redirect("/login")
        if path.startswith("/account") or path in ("/expiring", "/always-login"):
            sid = self.session()
            if (
                sid is None
                or path == "/always-login"
                or (path == "/expiring" and not STATE["expired_once"])
            ):
                if path == "/expiring":
                    STATE["expired_once"] = True
                    SESSIONS.discard(sid or "")
                return self.redirect("/login")
            return self.reply(200, page("Account " + path, '<img src="/x.png">'))
        return self.reply(404, b"no")

    def do_POST(self):  # noqa: N802
        path = self.path.split("?")[0]
        HITS[f"POST {path}"] += 1
        n = int(self.headers.get("Content-Length") or 0)
        form = {k: v[0] for k, v in parse_qs(self.rfile.read(n).decode()).items()}
        POSTED.append((self.headers.get("Host", ""), form))
        if path == "/login-two-step":
            return self.redirect("/login-two-step/password")
        ok = form.get("password") == PASS and form.get("username", USER) == USER
        if path == "/login-two-step/password":
            return (
                self.redirect("/account", [self.new_session()])
                if ok
                else self.reply(200, page("Sign in", STEP2 + "<p>Wrong</p>"))
            )
        if path == "/login-verify":
            return self.redirect("/verify") if ok else self.reply(200, page("Sign in", FORM))
        if path == "/login":
            return (
                self.redirect("/account", [self.new_session()])
                if ok
                else self.reply(200, page("Sign in", FORM + "<p>Wrong</p>"))
            )
        return self.reply(404, b"no")


@pytest.fixture(scope="module")
def site():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(get_settings(), "scan_dev_allow_hosts", "127.0.0.1,localhost")
    HITS.clear()
    POSTED.clear()
    SESSIONS.clear()
    STATE.update(expired_once=False, always_expire=False)


OPTS = ScanOptions(
    engines=("axe",),
    page_timeout_s=20,
    settle_ms=50,
    politeness_delay_ms=0,
    reveal_max_ms=0,
    respect_robots=False,
    ports=(80, 443, 8080, 8443) + tuple(range(1024, 65536)),
)


def secret(site, path="/login", password=PASS, **kw):
    return LoginSecret(
        login_url=site + path,
        username=USER,
        password=password,
        username_selector=kw.get("username_selector"),
        password_selector=kw.get("password_selector"),
        submit_selector=kw.get("submit_selector"),
        success_selector=kw.get("success_selector"),
        screenshots=False,
        site_host="127.0.0.1",
    )


async def run(s, urls, **kw):
    logins = []

    async def on_login(res):
        logins.append(res)

    results = await scan_site(
        urls[0], max_pages=len(urls), opts=OPTS, only_urls=urls, login=s, on_login=on_login, **kw
    )
    return results, logins


# --- signing in --------------------------------------------------------------------------------------------------------------------------
async def test_a_signed_in_audit_reaches_pages_that_a_visitor_cannot(site):
    visitor = await scan_site(
        site + "/account", max_pages=1, opts=OPTS, only_urls=[site + "/account"]
    )
    assert visitor[0].title == "Sign in"  # a visitor is sent to the sign-in page
    results, logins = await run(secret(site), [site + "/account", site + "/account/settings"])
    assert [r.status for r in results] == ["OK", "OK"]
    assert [r.title for r in results] == ["Account /account", "Account /account/settings"]
    assert len(logins) == 1 and logins[0].ok and logins[0].landed_path == "/account"
    assert HITS["POST /login"] == 1  # one sign-in for the whole audit


async def test_a_two_step_sign_in_works_without_extra_setup(site):
    results, logins = await run(secret(site, "/login-two-step"), [site + "/account"])
    assert logins[0].ok and results[0].status == "OK"


async def test_selectors_and_a_success_check_can_be_given(site):
    s = secret(
        site,
        username_selector="#u",
        password_selector="#p",
        submit_selector="button[type=submit]",
        success_selector="h1",
    )
    async with async_playwright() as p:
        browser = await p.chromium.launch(chromium_sandbox=False)
        try:
            res = await sign_in(browser, s, OPTS)
            bad = await sign_in(browser, secret(site, username_selector="#nope"), OPTS)
        finally:
            await browser.close()
    assert res.ok and res.state and any(c["name"] == "sid" for c in res.state["cookies"])
    assert not bad.ok and bad.code == "login_form_not_found"


async def test_a_wrong_password_stops_the_audit_before_any_page_is_opened(site):
    with pytest.raises(SignInFailed) as e:
        await run(secret(site, password="wrong"), [site + "/account"])
    assert e.value.code == "login_rejected"
    assert HITS["POST /login"] == 1 and HITS["GET /account"] == 0  # one try, and no page after it


async def test_things_we_cannot_do_are_named_not_guessed(site):
    for path, code in [
        ("/login-captcha", "login_captcha"),
        ("/login-verify", "login_needs_verification"),
    ]:
        with pytest.raises(SignInFailed) as e:
            await run(secret(site, path), [site + "/account"])
        assert e.value.code == code, path
    with pytest.raises(SignInFailed) as e:
        await run(secret(site, "/nothing-here"), [site + "/account"])
    assert e.value.code == "login_unreachable"


async def test_the_password_is_never_typed_into_a_page_on_another_host(site):
    with pytest.raises(SignInFailed) as e:
        await run(secret(site, "/login-away"), [site + "/account"])
    assert e.value.code == "login_redirected_away"
    assert POSTED == []  # nothing was submitted anywhere


# --- during the audit ----------------------------------------------------------------------------------------------------------------------
async def test_sign_out_pages_and_other_sites_are_never_opened(site):
    urls = [
        site + "/account",
        site + "/logout",
        "http://localhost:" + site.rsplit(":", 1)[1] + "/account",
    ]
    results, _ = await run(secret(site), urls)
    assert [r.status for r in results] == ["OK", "BLOCKED", "BLOCKED"]
    assert [r.error_code for r in results[1:]] == ["logout_page", "off_site"]
    assert HITS["GET /logout"] == 0


async def test_a_session_that_ends_is_renewed_once_and_the_page_is_tried_again(site):
    results, logins = await run(
        secret(site), [site + "/account", site + "/expiring", site + "/account/settings"]
    )
    assert [r.status for r in results] == ["OK", "OK", "OK"]
    assert len(logins) == 2 and all(x.ok for x in logins)


async def test_a_page_that_always_sends_us_back_is_reported_and_signing_in_is_limited(site):
    results, logins = await run(secret(site), [site + "/always-login", site + "/account"])
    assert (
        results[0].status == "FAILED"
        and results[0].error_code == "login_required"
        and not results[0].findings
    )
    assert results[1].status == "OK"  # the next page is still audited
    assert len(logins) <= 1 + 2  # the first sign-in and at most two more


async def test_nothing_secret_is_in_what_the_audit_returns(site):
    results, logins = await run(secret(site), [site + "/account"])
    blob = (
        repr(results) + repr(logins) + str([r.__dict__ for r in results if True][0].get("engines"))
    )
    assert PASS not in blob and USER not in blob
    assert logins[0].state is not None and PASS not in repr(
        logins[0]
    )  # the session is held in memory, never printed
