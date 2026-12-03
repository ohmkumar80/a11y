# ruff: noqa: F811
"""Email events: catalog integrity, admin-editable wording, idempotent logged delivery, and the product's triggers."""

import uuid

import pytest
from a11y_core import billing, notify
from a11y_core.billing_jobs import expire_trials, send_trial_reminders
from a11y_core.config import Scope, get_config
from a11y_core.config.registry import GuardrailError
from a11y_core.db import tenant_session
from a11y_core.mail import Mailer, OutboxMailer
from a11y_core.scan_jobs import fail_scan
from a11y_web_audit.tasks import run_scan
from sqlalchemy import text

from .conftest import make_org, sql
from .test_billing import auth
from .test_scans_api import FAST, _cfg_reset, create, dev, high_ports, site  # noqa: F401  (fixtures)


@pytest.fixture(autouse=True)
async def _clean():
    async def wipe():
        await sql("DELETE FROM setting_versions WHERE comment LIKE 'test-%'")
        r = get_config()._r()
        for k in await r.keys("cfg:*"):
            await r.delete(k)

    await wipe()
    yield
    await wipe()


async def save_templates(items, comment="test-tpl"):
    await get_config().save(
        "notify.templates", Scope.GLOBAL, "", {"items": items}, comment=comment, actor=None
    )


async def log_rows(org, event=None):
    q = "SELECT event, to_email, status, attempts, dedupe_key, subject FROM notification_log WHERE organization_id=$1"
    rows = await sql(
        q + (" AND event=$2" if event else "") + " ORDER BY created_at",
        org,
        *([event] if event else []),
    )
    return rows


# -- the catalog ----------------------------------------------------------------------------------
@pytest.mark.parametrize("key", sorted(notify.EVENTS))
def test_every_event_is_complete_and_renders_an_accessible_email(key):
    ev = notify.EVENTS[key]
    for label, value in (
        ("subject", ev.subject),
        ("intro", ev.intro),
        ("outro", ev.outro),
        ("action_label", ev.action_label),
        ("action_path", ev.action_path or ""),
    ):
        notify.check_placeholders(ev, label, value)  # no placeholder the event cannot fill
    assert set(ev.sample) == set(ev.variables), (
        "a sample value for every variable, so the preview is real"
    )
    r = notify.render_event(key, ev.sample)
    assert notify.check_email_html(r.html) == []
    assert (
        "{" not in r.subject + r.text and "{" not in r.html.split("</head>")[1]
    )  # nothing left unfilled
    assert "http" in r.text and r.subject
    if ev.action_path:
        assert (
            r.text.count("http") >= 1 and "copy this address" in r.html
        )  # a visible address as well as the link


def test_the_accessibility_check_really_catches_problems():
    bad = '<html><head></head><body><h1>a</h1><h1>b</h1><img src="x"><a href="/x">click here</a><table></table></body></html>'
    problems = " ".join(notify.check_email_html(bad))
    for expect in (
        "language",
        "title",
        "exactly one main heading",
        "text alternative",
        "tables",
        "click here",
    ):
        assert expect in problems


# -- admin-editable wording -----------------------------------------------------------------------
async def test_an_admin_can_change_the_wording_and_variables_are_escaped():
    await save_templates(
        [
            {
                "event": "scan.completed",
                "subject": "Done: {url}",
                "intro": "Finished. {summary}",
                "action_label": "Open the results",
            }
        ]
    )
    o, _ = await notify.override_for("scan.completed")
    r = notify.render_event(
        "scan.completed",
        {"url": "https://x.example/<b>", "summary": "No problems.", "scan_id": "1"},
        o,
    )
    assert r.subject == "Done: https://x.example/<b>" and r.edited
    assert (
        "&lt;b&gt;" in r.html and "<b>" not in r.html.split("<main")[1]
    )  # a hostile value cannot inject markup
    assert (
        "Open the results" in r.html and "Automated tests find only some" in r.html
    )  # unedited parts keep their defaults
    assert notify.check_email_html(r.html) == []


def test_placeholders_cannot_reach_attributes_or_code():
    ev = notify.EVENTS["auth.invite"]
    o = notify.TemplateOverride(event="auth.invite", intro="{org_name.__class__} {0} {token}")
    r = notify.render_event("auth.invite", {"token": "t", "org_name": "Acme"}, o)
    assert (
        "{org_name.__class__}" in r.text and "Acme" not in r.text.split("\n")[2]
    )  # left as plain text, never evaluated
    assert ev.required


@pytest.mark.parametrize(
    "item,why",
    [
        ({"event": "scan.completed", "subject": "Hi {nope}"}, "not available"),
        ({"event": "scan.completed", "action_label": "Click here"}, "does not say where"),
        ({"event": "auth.verify_email", "enabled": False}, "cannot be switched off"),
        (
            {"event": "trial.ending", "intro": "Ends {days_left}"},
            "days_left_text",
        ),  # the message lists what is allowed
    ],
)
async def test_bad_wording_is_refused_with_a_helpful_reason(item, why):
    with pytest.raises(GuardrailError, match=why):
        await save_templates([item])


async def test_each_email_can_be_changed_only_once():
    with pytest.raises(GuardrailError):
        await save_templates(
            [{"event": "quota.reached"}, {"event": "quota.reached", "subject": "x"}]
        )


async def test_auth_emails_use_the_admins_wording():
    from a11y_api import mail as m

    await save_templates([{"event": "auth.reset_password", "subject": "Reset your a11y password"}])
    mail = await m.reset_password_mail("a@example.com", "tok123")
    assert mail.subject == "Reset your a11y password" and "tok123" in mail.text


# -- delivery -------------------------------------------------------------------------------------
class Failing(Mailer):
    async def send(self, mail, *, raise_errors=False):
        raise ConnectionError("smtp down")


async def test_emit_is_idempotent_and_delivery_sends_once(dev):
    org, user, email = await make_org()
    for _ in range(3):  # a retried job or repeated schedule
        await notify.emit(
            "quota.reached",
            org_id=org,
            recipients=[email, email.upper()],
            variables={"used": "10", "limit": "10"},
            dedupe_key="quota.reached:2026-11-01",
        )
    rows = await log_rows(org)
    assert len(rows) == 1 and rows[0]["status"] == "QUEUED"
    assert [d[0] for d in dev] == ["notify.deliver"] and dev[0][2] == "system"

    box = OutboxMailer()
    nid = (await sql("SELECT id FROM notification_log WHERE organization_id=$1", org))[0]["id"]
    assert await notify.deliver(org, nid, box) == "SENT"
    assert await notify.deliver(org, nid, box) == "SENT"  # redelivery of the task changes nothing
    assert len(box.sent) == 1 and box.sent[0].to == email.lower()
    assert "10 of 10" in box.sent[0].text
    row = (await log_rows(org))[0]
    assert row["status"] == "SENT" and row["subject"] == box.sent[0].subject


async def test_failed_sends_are_retried_then_marked_failed_and_never_resent(dev):
    org, user, email = await make_org()
    await notify.emit(
        "quota.reached",
        org_id=org,
        recipients=[email],
        variables={"used": "1", "limit": "1"},
        dedupe_key="k",
    )
    nid = (await sql("SELECT id FROM notification_log WHERE organization_id=$1", org))[0]["id"]
    for attempt in range(1, notify.MAX_ATTEMPTS):
        with pytest.raises(notify.DeliveryError):
            await notify.deliver(org, nid, Failing())
        assert (await log_rows(org))[0]["attempts"] == attempt and (await log_rows(org))[0][
            "status"
        ] == "QUEUED"
    assert await notify.deliver(org, nid, Failing()) == "FAILED"
    box = OutboxMailer()
    assert await notify.deliver(org, nid, box) == "FAILED" and box.sent == []
    assert (
        "ConnectionError"
        in (await sql("SELECT error FROM notification_log WHERE id=$1", nid))[0]["error"]
    )


async def test_a_switched_off_email_is_logged_not_sent(dev):
    org, user, email = await make_org()
    await save_templates([{"event": "quota.reached", "enabled": False}])
    await notify.emit(
        "quota.reached",
        org_id=org,
        recipients=[email],
        variables={"used": "1", "limit": "1"},
        dedupe_key="k",
    )
    assert (await log_rows(org))[0]["status"] == "SKIPPED" and dev == []
    # switched off AFTER it was queued
    await save_templates([], comment="test-on")
    await notify.emit(
        "quota.reached",
        org_id=org,
        recipients=[email],
        variables={"used": "1", "limit": "1"},
        dedupe_key="k2",
    )
    await save_templates([{"event": "quota.reached", "enabled": False}], comment="test-off")
    nid = (
        await sql(
            "SELECT id FROM notification_log WHERE organization_id=$1 AND dedupe_key='k2'", org
        )
    )[0]["id"]
    box = OutboxMailer()
    assert await notify.deliver(org, nid, box) == "SKIPPED" and box.sent == []


async def test_the_log_is_private_to_the_organisation_and_its_keys_cannot_be_edited():
    org, user, email = await make_org()
    org2, _, _ = await make_org()
    await notify.emit(
        "quota.reached",
        org_id=org,
        recipients=[email],
        variables={"used": "1", "limit": "1"},
        dedupe_key="k",
    )
    async with tenant_session(org2) as db:
        assert (await db.execute(text("SELECT count(*) FROM notification_log"))).scalar_one() == 0
    with pytest.raises(Exception, match="permission denied"):
        async with tenant_session(org) as db:
            await db.execute(text("UPDATE notification_log SET to_email='x@example.com'"))


# -- the product's triggers -----------------------------------------------------------------------
async def test_a_finished_scan_emails_the_person_who_started_it(client, site, dev):
    org, user, email = await make_org(plan="GROWTH")
    h = auth(org, user)
    sid = uuid.UUID((await create(client, h, f"{site}/bad.html")).json()["id"])
    dev.clear()
    assert await run_scan(org, sid, opts_override=FAST) == "SUCCEEDED"
    assert [d[0] for d in dev] == ["notify.deliver"]
    box = OutboxMailer()
    nid = (await sql("SELECT id FROM notification_log WHERE organization_id=$1", org))[0]["id"]
    await notify.deliver(org, nid, box)
    m = box.sent[0]
    assert m.to == email.lower() and f"{site}/bad.html" in m.subject
    assert "problems" in m.text and f"/workspace/scan?id={sid}" in m.text
    assert notify.check_email_html(m.html) == []
    assert (
        await run_scan(org, sid, opts_override=FAST) == "SUCCEEDED"
    )  # redelivered scan task: no second email
    assert len(await log_rows(org, "scan.completed")) == 1


async def test_a_failed_scan_says_whether_the_credit_came_back(client, site, dev):
    org, user, email = await make_org(plan="GROWTH")
    h = auth(org, user)
    ours = uuid.UUID((await create(client, h, f"{site}/good.html")).json()["id"])
    theirs = uuid.UUID((await create(client, h, f"{site}/good.html")).json()["id"])
    assert await fail_scan(
        org, ours, "worker_lost", "The scan worker stopped responding.", system_fault=True
    )
    assert await fail_scan(
        org, theirs, "timeout", "The page took too long to load.", system_fault=False
    )
    assert not await fail_scan(
        org, ours, "worker_lost", "again", system_fault=True
    )  # already finished: no second email
    box = OutboxMailer()
    for r in await sql(
        "SELECT id FROM notification_log WHERE organization_id=$1 ORDER BY created_at", org
    ):
        await notify.deliver(org, r["id"], box)
    assert len(box.sent) == 2
    texts = {("returned" in m.text): m.text for m in box.sent}
    assert (
        "stopped responding" in texts[True]
        and "took too long" in texts[False]
        and "was used" in texts[False]
    )


async def test_hitting_the_monthly_limit_emails_the_admins_once(client, site, dev):
    org, user, email = await make_org(plan="TRIAL", trial_days=5)
    h = auth(org, user)
    lim = (
        await sql(
            "SELECT limit_value FROM plan_entitlements WHERE plan_id='TRIAL' AND feature_key='urls_monthly'"
        )
    )[0]["limit_value"]
    async with tenant_session(org) as db:
        for i in range(lim):
            await billing.reserve(db, org, "urls_monthly", f"seed-{i}")
    for _ in range(3):
        assert (await create(client, h, f"{site}/good.html")).status_code == 402
    rows = await log_rows(org, "quota.reached")
    assert len(rows) == 1 and rows[0]["to_email"] == email.lower()  # three refusals, one email


async def test_trial_reminders_and_expiry_each_email_once(dev):
    ending, u1, e1 = await make_org(plan="TRIAL", trial_days=2)
    far, _, _ = await make_org(plan="TRIAL", trial_days=10)
    expired, u3, e3 = await make_org(plan="TRIAL", trial_days=-1)
    await send_trial_reminders()
    await send_trial_reminders()
    rows = await log_rows(ending, "trial.ending")
    assert (
        len(rows) == 1
        and rows[0]["to_email"] == e1.lower()
        and rows[0]["dedupe_key"] == "trial.ending:3"
    )
    assert await log_rows(far, "trial.ending") == []
    box = OutboxMailer()
    await notify.deliver(
        ending,
        (await sql("SELECT id FROM notification_log WHERE organization_id=$1", ending))[0]["id"],
        box,
    )
    assert "ends in 2 days" in box.sent[0].subject and "read-only" in box.sent[0].text

    await expire_trials()
    await expire_trials()
    got = await log_rows(expired, "trial.expired")
    assert len(got) == 1 and got[0]["to_email"] == e3.lower()


# -- the shared email layout (a11y_core.email_layout) ----------------------------------------------------
def _ratio(fg: str, bg: str) -> float:
    def lum(h: str) -> float:
        c = [int(h.lstrip("#")[i : i + 2], 16) / 255 for i in (0, 2, 4)]
        c = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

    a, b = sorted((lum(fg), lum(bg)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def test_every_email_has_the_shared_layout_header_button_footer_and_credit():
    for key, ev in notify.EVENTS.items():
        r = notify.render_event(key, ev.sample)
        assert "<header" in r.html and "<main" in r.html and "<footer" in r.html, key
        assert (
            "Powered by" in r.html
            and "9th Direction Technology Solutions Private Limited" in r.html
        ), key
        assert "https://www.9th-direction.com" in r.html and "Accessibility statement" in r.html, (
            key
        )
        assert "Powered by 9th Direction Technology Solutions Private Limited" in r.text, key
        if ev.action_path:
            assert 'class="btn"' in r.html, (
                key
            )  # a button-styled link, with its address printed under it too


def test_the_layout_works_without_styles_or_images():
    r = notify.render_event("auth.verify_email", notify.EVENTS["auth.verify_email"].sample)
    assert "<img" not in r.html and "<table" not in r.html
    body = r.html.split("</head>")[1]
    assert "{" not in body  # no CSS or placeholder left in the message itself
    assert (
        "prefers-color-scheme: dark" in r.html and 'content="light dark"' in r.html
    )  # dark mode where supported
    assert r.html.count("<h1") == 1


def test_the_preheader_is_the_first_sentence_and_is_hidden():
    r = notify.render_event("auth.verify_email", notify.EVENTS["auth.verify_email"].sample)
    first = notify.EVENTS["auth.verify_email"].intro.split(". ")[0].rstrip(".")
    pre = r.html.split('<div style="display:none')[1].split("</div>")[0]
    assert first[:40] in pre and "display:none" in r.html


def test_blank_lines_make_paragraphs_and_everything_typed_is_escaped():
    from a11y_core import email_layout

    html = email_layout.render_html(
        title="T <i>", intro="One.\n\nTwo <script>x</script>\nline", action_label="Go <b>",
        url="https://x.example/a?b=1&c=2", outro="", web_base="https://w.example/",
    )  # fmt: skip
    assert html.count('<p class="ink"') == 2 and "<br>line" in html
    assert "<script>" not in html and "&lt;script&gt;" in html and "&amp;c=2" in html
    assert "Go &lt;b&gt;" in html and 'href="https://w.example/accessibility"' in html


def test_the_colours_are_strong_enough_in_light_and_dark():
    from a11y_core import email_layout as L

    pairs = [
        (L.INK, "#ffffff"), (L.ACCENT_FG, L.ACCENT), (L.MUTED, L.PAPER), (L.MUTED, L.SOFT),
        (L.ACCENT, "#ffffff"), (L.ACCENT, L.SOFT), ("#fbf9f3", L.INK),
        ("#f4efe3", "#1d1a14"), ("#16130e", "#ff9d6b"), ("#b9b1a0", "#13110d"), ("#ff9d6b", "#13110d"),
    ]  # fmt: skip
    for fg, bg in pairs:
        assert _ratio(fg, bg) >= 4.5, (fg, bg, _ratio(fg, bg))


def test_nothing_depends_on_styles_placed_on_header_main_or_footer():
    """A real inbox ignored the padding on <main>, so the text ran into the border. Spacing and colour sit on plain divs around
    those elements, and the email still looks right when a client removes the elements altogether."""
    import re

    r = notify.render_event("scan.completed", notify.EVENTS["scan.completed"].sample)
    for tag in ("header", "main", "footer"):
        assert re.search(rf"<{tag}>", r.html), f"<{tag}> has no attributes"  # no style, no class
    stripped = re.sub(r"</?(header|main|footer)>", "", r.html)
    assert (
        'style="padding:28px 28px 12px"' in stripped
        and 'class="band"' in stripped
        and 'class="foot"' in stripped
    )
