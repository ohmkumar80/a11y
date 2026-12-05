"""The ``web.scan`` Celery task: runs one scan end to end.

State machine: QUEUED -> RUNNING -> SUCCEEDED | FAILED. Properties (PROJECT_PLAN 3.15, layer 0):
* idempotent: a redelivered task on a finished scan does nothing; on a half-done scan it restarts
  cleanly (partial pages/findings are discarded first), so credits are never double-charged;
* heartbeat after every page, so the sweeper can tell a dead worker from a slow site;
* credit rule (PROJECT_PLAN 3.5): customer faults (bad URL, blocked, unreachable site) keep the
  credit, platform faults (browser/engine/worker failure) give it back;
* the engine versions, rule-registry version and config versions are recorded on the scan.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid

from a11y_core import billing, flags, notify, project_issues, project_logins, sr_verify
from a11y_core.celery_app import celery_app
from a11y_core.config import definitions as _definitions  # noqa: F401
from a11y_core.config import get_config
from a11y_core.db import dispose_engines, tenant_session
from a11y_core.models import PageReading, PageScreenshot, ReadingAnomaly, ScanFinding, ScanPage
from a11y_core.rules import get_registry
from a11y_core.scan_jobs import USAGE_FEATURE, fail_scan, is_customer_fault, settle_pages_credits
from sqlalchemy import func, text

from .engines import load_bundles
from .scanner import PageResult, ScanOptions, SignInFailed, scan_site

log = logging.getLogger(__name__)
MAX_SHOT_BYTES = (
    1_500_000  # below the table's 2 MB limit; a bigger image is dropped, the scan still succeeds
)
_is_customer_fault = is_customer_fault  # the rule lives in a11y_core so the sweeper can share it


async def run_scan(
    org_id: uuid.UUID, scan_id: uuid.UUID, *, opts_override: ScanOptions | None = None
) -> str:
    """Returns the final status. Never raises for scan-level problems."""
    async with tenant_session(org_id) as db:
        job = (
            await db.execute(
                text(
                    "SELECT status, start_url, max_pages, attempts, mode, project_id, authenticated FROM scan_jobs WHERE id=:i FOR UPDATE"
                ),
                {"i": scan_id},
            )
        ).first()
        if job is None:
            return "MISSING"
        if job.status in ("SUCCEEDED", "FAILED", "CANCELLED"):
            return job.status  # redelivery after completion: nothing to do
        sub = await billing.load_subscription(db)
        plan_id = sub.plan_id
        if job.status == "RUNNING":  # redelivered mid-run: start over from a clean slate
            await db.execute(text("DELETE FROM scan_findings WHERE scan_id=:i"), {"i": scan_id})
            await db.execute(text("DELETE FROM scan_pages WHERE scan_id=:i"), {"i": scan_id})
        await db.execute(
            text(
                "UPDATE scan_jobs SET status='RUNNING', started_at=now(), heartbeat_at=now(), attempts=attempts+1, pages_scanned=0, findings_count=0 WHERE id=:i"
            ),
            {"i": scan_id},
        )
    cfg = get_config()
    eff = await cfg.effective("scan.engines", org_id=org_id, plan_id=plan_id)
    s = eff.value
    reg = get_registry()
    versions = load_bundles()[1]
    opts = opts_override or ScanOptions(
        engines=s.enabled(),
        page_timeout_s=s.page_timeout_seconds,
        politeness_delay_ms=s.politeness_delay_ms,
        respect_robots=s.respect_robots,
        screenshot=s.screenshots and s.screenshot_pages > 0,
        screenshot_quality=s.screenshot_quality,
        screenshot_max_height=s.screenshot_max_height,
        screen_reader=await _screen_reader_on(org_id, plan_id, s),
        screen_reader_max_pages=s.screen_reader_pages,
    )
    async with tenant_session(org_id) as db:
        await db.execute(
            text(
                "UPDATE scan_jobs SET engine_versions=CAST(:v AS jsonb), rules_version=:r, config_refs=CAST(:c AS jsonb) WHERE id=:i"
            ),
            {
                "v": json.dumps(versions),
                "r": reg.standards_version,
                "c": json.dumps([eff.ref]),
                "i": scan_id,
            },
        )

    chosen: list[str] = []
    if job.mode == "pages":
        async with tenant_session(org_id) as db:
            chosen = [
                r[0]
                for r in (
                    await db.execute(
                        text("SELECT url FROM scan_job_pages WHERE scan_id=:i ORDER BY position"),
                        {"i": scan_id},
                    )
                ).all()
            ]
    login = None
    if job.authenticated and job.project_id:
        try:
            login = await _load_login(org_id, job.project_id)
        except Exception:  # noqa: BLE001 - the credential could not be read (for example a retired master key): our fault, and nothing is logged
            log.error("scan %s: the project's login could not be read", scan_id)
            await fail_scan(
                org_id, scan_id, "system_error",
                "Something went wrong on our side. Your credit was returned. Please try again.",
                system_fault=True,
            )  # fmt: skip
            return "FAILED"
        if login is None:
            await fail_scan(
                org_id, scan_id, "login_error",
                "The project's login was removed before the audit started. No credits were used.",
                system_fault=False,
            )  # fmt: skip
            return "FAILED"
        if (
            not login.screenshots
        ):  # a signed-in page can hold personal data: no pictures unless the project asks for them
            opts.screenshot = False

    async def on_login(res) -> None:
        await project_logins.record_result(
            org_id, job.project_id, res.ok, res.code, res.landed_path, from_audit=True
        )

    totals = {"pages": 0, "findings": 0, "shots": 0}
    first: list[PageResult] = []

    async def on_page(r: PageResult) -> None:
        if not first:
            first.append(r)
        async with tenant_session(org_id) as db:
            page = ScanPage(
                organization_id=org_id,
                scan_id=scan_id,
                url=r.url,
                final_url=r.final_url,
                status=r.status,
                error_code=r.error_code,
                error_detail=r.error_detail,
                http_status=r.http_status,
                title=r.title,
                lang=r.lang,
                engines=r.engines,
                duration_ms=r.duration_ms,
            )
            db.add(page)
            await db.flush()
            db.add_all(
                ScanFinding(
                    organization_id=org_id,
                    scan_id=scan_id,
                    page_id=page.id,
                    canonical_rule_id=f.canonical_rule_id,
                    title=f.title,
                    sc=f.sc,
                    kind=f.kind,
                    severity=f.severity,
                    confidence=f.confidence,
                    engines=f.engines,
                    covering=f.covering,
                    engine_rule_ids=f.engine_rule_ids,
                    xpath=f.xpath,
                    css=f.css,
                    tag=f.tag,
                    html=f.html,
                    message=f.message,
                    rect=f.rect,
                    cluster_key=f.cluster_key,
                    fingerprint=f.fingerprint,
                    help_url=f.help_url,
                    mapped=f.mapped,
                    evidence=f.evidence,
                )
                for f in r.findings
            )
            if r.reading is not None:
                _add_reading(db, org_id, scan_id, page.id, r.reading)
            if (
                r.screenshot
                and r.screenshot_meta
                and totals["shots"] < s.screenshot_pages
                and len(r.screenshot) <= MAX_SHOT_BYTES
            ):
                m = r.screenshot_meta
                db.add(
                    PageScreenshot(
                        organization_id=org_id,
                        scan_id=scan_id,
                        page_id=page.id,
                        content=r.screenshot,
                        width=m["width"],
                        height=m["height"],
                        page_height=m["page_height"],
                        truncated=m["truncated"],
                        size_bytes=len(r.screenshot),
                    )
                )
                totals["shots"] += 1
            if r.status == "OK":
                totals["pages"] += 1
                totals["findings"] += len(r.findings)
            await db.execute(
                text(
                    "UPDATE scan_jobs SET heartbeat_at=now(), pages_scanned=:p, findings_count=:f WHERE id=:i"
                ),
                {"p": totals["pages"], "f": totals["findings"], "i": scan_id},
            )

    try:
        await scan_site(
            chosen[0] if chosen else job.start_url,
            max_pages=len(chosen) or job.max_pages,
            opts=opts,
            on_page=on_page,
            only_urls=chosen or None,
            login=login,
            on_login=on_login if login else None,
        )
    except SignInFailed as e:
        await fail_scan(
            org_id,
            scan_id,
            e.code,
            project_logins.MESSAGES.get(e.code, project_logins.MESSAGES["login_error"])
            + " No credits were used.",
            system_fault=False,
        )
        return "FAILED"
    except Exception as e:  # noqa: BLE001 - anything unexpected is OUR fault: fail cleanly, give the credit back
        log.exception("scan %s crashed", scan_id)
        await fail_scan(
            org_id,
            scan_id,
            "system_error",
            "Something went wrong on our side. Your credit was returned. Please try again.",
            system_fault=True,
        )
        return "FAILED" if not isinstance(e, asyncio.CancelledError) else "CANCELLED"

    if job.mode == "pages":
        done = await _finish_pages_audit(org_id, scan_id, totals["pages"], len(chosen))
        if done == "SUCCEEDED":
            await _check_readings(org_id, scan_id, opts)
        return done
    start = first[0] if first else None
    if start is None or start.status != "OK":
        code = start.error_code if start else "no_result"
        detail = (start.error_detail if start else None) or "The scan produced no result."
        await fail_scan(
            org_id,
            scan_id,
            code or "scan_failed",
            detail,
            system_fault=not _is_customer_fault(code),
        )
        return "FAILED"
    async with tenant_session(org_id) as db:
        await db.execute(
            text(
                "UPDATE scan_jobs SET status='SUCCEEDED', finished_at=now() WHERE id=:i AND status='RUNNING'"
            ),
            {"i": scan_id},
        )
        await billing.commit_usage(db, USAGE_FEATURE, str(scan_id))
    await notify.notify_scan_done(org_id, scan_id)
    await _check_readings(org_id, scan_id, opts)
    return "SUCCEEDED"


async def _check_readings(org_id: uuid.UUID, scan_id: uuid.UUID, opts: ScanOptions) -> None:
    """After the audit is saved and the person told, the AI looks at the anomalies the screen reader checks raised (ADR 0037). It only
    adds verdicts to rows that already exist and never raises, so it cannot change how the audit ended."""
    if opts.screen_reader:
        await sr_verify.check_scan(org_id, scan_id)


async def _screen_reader_on(org_id: uuid.UUID, plan_id: str, s) -> bool:
    """The screen reader reading runs when the setting, the feature flag and the plan all allow it (ADR 0037)."""
    if not s.screen_reader or s.screen_reader_pages <= 0:
        return False
    if not await flags.enabled("screen_reader_audit", org_id=org_id, plan_id=plan_id):
        return False
    async with tenant_session(org_id) as db:
        return (await billing.entitlement(db, plan_id, "screen_reader_audit")).enabled


def _add_reading(db, org_id: uuid.UUID, scan_id: uuid.UUID, page_id: uuid.UUID, rd: dict) -> None:
    """Saves one page's reading and its anomalies. A reading that could not be taken is saved as FAILED so the page says so."""
    if not rd.get("ok"):
        db.add(
            PageReading(
                organization_id=org_id,
                scan_id=scan_id,
                page_id=page_id,
                status="FAILED",
                error_code=str(rd.get("error") or "capture_failed")[:40],
                tier=rd.get("tier", 1),
                label=rd.get("label", "automated screen reader simulation"),
            )
        )
        return
    reading = PageReading(
        id=uuid.uuid4(),  # now, not at flush: the anomalies below point at it
        organization_id=org_id,
        scan_id=scan_id,
        page_id=page_id,
        status="OK",
        tier=rd["tier"],
        label=rd["label"],
        reader_name=rd["reader"]["name"],
        reader_version=rd["reader"]["version"],
        steps=rd["steps"],
        step_count=len(rd["steps"]),
        tree=rd.get("tree"),
        truncated=rd["truncated"],
        reason=rd.get("reason"),
        duration_ms=rd["ms"],
        counts=rd["counts"],
        capped=rd["capped"],
    )
    db.add(reading)
    db.add_all(
        ReadingAnomaly(
            organization_id=org_id,
            scan_id=scan_id,
            page_id=page_id,
            reading_id=reading.id,
            key=a["id"],
            type=a["type"],
            severity=a["severity"],
            sc=a["sc"],
            xpath=a["xpath"],
            tag=a.get("tag"),
            rect=a.get("rect"),
            step_index=a.get("step_index"),
            message=a["message"],
            spoken=a.get("spoken", []),
            shown=a.get("shown"),
            detail=a.get("detail", {}),
            aria=a.get("aria"),
            crop=a.get("crop"),
        )
        for a in rd["anomalies"]
    )


async def _load_login(org_id: uuid.UUID, project_id: uuid.UUID):
    async with tenant_session(org_id, org_admin=True) as db:
        host = (
            await db.execute(text("SELECT host FROM projects WHERE id=:p"), {"p": project_id})
        ).scalar_one_or_none()
    return await project_logins.load_secret(org_id, project_id, host or "")


async def _finish_pages_audit(
    org_id: uuid.UUID, scan_id: uuid.UUID, audited: int, total: int
) -> str:
    """End of an audit of chosen pages (ADR 0032). It succeeded if at least one page got a result; each page that did keeps one credit and
    every other page gives its credit back. A page that failed is listed on the audit and can be re-run."""
    if audited == 0:
        async with tenant_session(org_id) as db:
            first = (
                await db.execute(
                    text(
                        "SELECT error_code, error_detail FROM scan_pages WHERE scan_id=:i AND status <> 'OK' ORDER BY scanned_at LIMIT 1"
                    ),
                    {"i": scan_id},
                )
            ).first()
        await fail_scan(
            org_id,
            scan_id,
            (first.error_code if first and first.error_code else "no_result"),
            "None of the chosen pages could be audited. No credits were used."
            + (f" The first problem: {first.error_detail}" if first and first.error_detail else ""),
            system_fault=False,
        )
        return "FAILED"
    async with tenant_session(org_id) as db:
        await db.execute(
            text(
                "UPDATE scan_jobs SET status='SUCCEEDED', finished_at=now() WHERE id=:i AND status='RUNNING'"
            ),
            {"i": scan_id},
        )
        await settle_pages_credits(db, scan_id)
    await notify.notify_scan_done(org_id, scan_id)
    return "SUCCEEDED"


async def _count_issues(org_id: uuid.UUID, scan_id: uuid.UUID) -> None:
    """A finished audit of a project updates the project's issues (ADR 0034). Never raises: the issues are brought up to date again whenever
    they are listed, so a problem here cannot lose anything."""
    try:
        async with tenant_session(org_id, org_admin=True) as db:
            job = (
                await db.execute(
                    text("SELECT project_id, status FROM scan_jobs WHERE id=:i"), {"i": scan_id}
                )
            ).first()
            if job is not None and job.project_id and job.status in ("SUCCEEDED", "FAILED"):
                await project_issues.sync_audit(db, org_id, job.project_id, scan_id)
    except Exception:  # noqa: BLE001
        log.exception("could not count audit %s into the project's issues", scan_id)


@celery_app.task(name="web.scan", acks_late=True, max_retries=0)
def scan_task(org_id: str, scan_id: str) -> str:
    async def run() -> str:
        try:
            status = await run_scan(uuid.UUID(org_id), uuid.UUID(scan_id))
            await _count_issues(uuid.UUID(org_id), uuid.UUID(scan_id))
            return status
        finally:
            await dispose_engines()  # asyncio.run closes the loop; drop its connections

    return asyncio.run(run())


# -- test sign-in (ADR 0036): signs in once, reads no page, costs nothing ---------------------------------------------------
async def run_login_test(org_id: uuid.UUID, project_id: uuid.UUID) -> bool:
    from a11y_core.ssrf import dev_allow_hosts
    from playwright.async_api import async_playwright

    from .egress import EgressProxy
    from .login import sign_in
    from .scanner import CHROMIUM_ARGS, _Guard

    try:
        secret = await _load_login(org_id, project_id)
    except Exception:  # noqa: BLE001
        log.error("login test for project %s: the credential could not be read", project_id)
        await project_logins.record_result(org_id, project_id, False, "login_error")
        return False
    if secret is None:
        return False
    opts = ScanOptions()
    ok, code, landed = False, "login_error", None
    try:
        async with async_playwright() as p:
            proxy = EgressProxy(ports=opts.ports, allow_hosts=dev_allow_hosts())
            port = await proxy.start()
            browser = await p.chromium.launch(
                args=[*CHROMIUM_ARGS, "--proxy-bypass-list=<-loopback>"],
                chromium_sandbox=False,
                proxy={"server": f"http://127.0.0.1:{port}"},
            )
            try:
                res = await sign_in(browser, secret, opts, _Guard(opts, proxy))
                ok, code, landed = res.ok, res.code, res.landed_path
            finally:
                await browser.close()
                await proxy.stop()
    except Exception:  # noqa: BLE001
        log.error("login test for project %s did not finish", project_id)
    await project_logins.record_result(org_id, project_id, ok, code, landed)
    return ok


@celery_app.task(name="web.login_test", max_retries=0)
def login_test_task(org_id: str, project_id: str) -> bool:
    async def run() -> bool:
        try:
            return await run_login_test(uuid.UUID(org_id), uuid.UUID(project_id))
        finally:
            await dispose_engines()

    return asyncio.run(run())


# -- AI code-fix suggestion (PROJECT_PLAN 3.13) ----------------------------------------------------
FIX_FAILED = "We could not check a fix right now. Please try again in a few minutes."


async def run_fix(org_id: uuid.UUID, fix_id: uuid.UUID) -> str:
    """Resolve one fix suggestion: recipe, then model, each judged by the re-scan oracle. Idempotent: a finished
    suggestion is never recomputed, so a redelivered task cannot change what the person already saw."""
    from a11y_core.ai import LLMRequest, get_gateway
    from a11y_core.models import FixSuggestion
    from playwright.async_api import async_playwright
    from sqlalchemy import select, update

    from .fixes.ladder import suggest

    async with tenant_session(org_id) as db:
        row = (
            await db.execute(select(FixSuggestion).where(FixSuggestion.id == fix_id))
        ).scalar_one_or_none()
        if row is None or row.status not in ("PENDING", "RUNNING"):
            return row.status if row else "MISSING"
        f = (
            await db.execute(
                text(
                    "SELECT title, sc, message, css, rect, evidence FROM scan_findings WHERE id=:i"
                ),
                {"i": row.finding_id},
            )
        ).first()
        sub = await billing.load_subscription(db)
        await db.execute(
            update(FixSuggestion).where(FixSuggestion.id == fix_id).values(status="RUNNING")
        )
        rule, original = row.rule, row.original_html
        # The credit held for this job (if the plan still had one when it was requested). Without one only ready-made
        # recipes may answer, and they cost nothing.
        held = (
            await db.execute(
                text(
                    "SELECT job_id FROM usage_reservations WHERE feature_key=:f AND job_id LIKE :p AND status='RESERVED' "
                    "ORDER BY created_at DESC LIMIT 1"
                ),
                {"f": billing.FIX_FEATURE, "p": f"{fix_id}%"},
            )
        ).scalar_one_or_none()

    gw = get_gateway()
    policy = (await get_config().effective("ai.code_fix", org_id=org_id, plan_id=sub.plan_id)).value
    ai_ok = held is not None

    def caller(task: str):
        async def call(messages):
            return await gw.complete(
                LLMRequest(
                    task=task,
                    messages=messages,
                    org_id=org_id,
                    job_id=str(fix_id),
                    plan_id=sub.plan_id,
                    json_mode=True,
                )
            )

        return call

    complete = caller("code_fix")

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(chromium_sandbox=False)
            try:
                out = await suggest(
                    browser,
                    rule=rule,
                    title=f.title if f else rule,
                    criteria=list(f.sc) if f else [],
                    message=f.message if f else "",
                    original_html=original,
                    evidence=dict(f.evidence or {}) if f else None,
                    css=f.css if f else "",
                    rect=dict(f.rect) if f and f.rect else None,
                    complete=complete if policy.use_ai and ai_ok else None,
                    complete_escalate=caller("code_fix_escalate")
                    if policy.use_ai and policy.escalate and ai_ok
                    else None,
                    complete_validate=caller("code_fix_validate")
                    if policy.use_ai and ai_ok
                    else None,
                    validation=policy.validation,
                    sample_rate=policy.validation_sample_rate,
                )
            finally:
                await browser.close()
    except Exception:  # noqa: BLE001 - a platform fault: say so plainly, keep the detail in our logs
        log.exception("fix %s failed", fix_id)
        async with tenant_session(org_id) as db:
            if held:  # our fault: the customer is not charged
                await billing.release_usage(db, billing.FIX_FEATURE, held)
            await db.execute(
                update(FixSuggestion)
                .where(FixSuggestion.id == fix_id)
                .values(status="FAILED", error_detail=FIX_FAILED, finished_at=func.now())
            )
        return "FAILED"

    from .fixes.ladder import REASONS

    if (
        out.status == "NEEDS_REVIEW"
        and out.reason == "ai_unavailable"
        and not ai_ok
        and policy.use_ai
    ):
        out.reason = "ai_quota_reached"
    paid = out.status == "READY" and out.rung in (
        "light",
        "standard",
    )  # only a fix an AI model produced and we accepted
    async with tenant_session(org_id) as db:
        if held:
            if paid:
                await billing.commit_usage(db, billing.FIX_FEATURE, held)
            else:
                await billing.release_usage(db, billing.FIX_FEATURE, held)
        await db.execute(
            update(FixSuggestion)
            .where(FixSuggestion.id == fix_id)
            .values(
                status=out.status,
                rung=out.rung,
                fixed_html=out.fixed_html,
                explanation=out.explanation,
                notes=out.notes,
                checks=out.checks,
                reason=out.reason,
                model_id=out.model_id,
                attempts=out.attempts,
                error_detail=REASONS.get(out.reason or "") if out.status != "READY" else None,
                finished_at=func.now(),
            )
        )
    return out.status


@celery_app.task(name="web.suggest_fix", acks_late=True, max_retries=0)
def suggest_fix_task(org_id: str, fix_id: str) -> str:
    async def run() -> str:
        try:
            return await run_fix(uuid.UUID(org_id), uuid.UUID(fix_id))
        finally:
            await dispose_engines()

    return asyncio.run(run())


# -- canary (PROJECT_PLAN 3.15): proves the browser, the engines and the normaliser work, with no network and no credits ---
_BAD = '<img src="data:image/gif;base64,R0lGODlhAQABAAAAACw=">'
_GOOD = '<img src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" alt="Canary test image">'


async def run_canary() -> bool:
    from a11y_core import canaries
    from playwright.async_api import async_playwright

    from .oracle import found, scan_snippet

    async def check() -> str:
        async with async_playwright() as p:
            browser = await p.chromium.launch(chromium_sandbox=False)
            try:
                before = await scan_snippet(browser, _BAD)
                after = await scan_snippet(browser, _GOOD)
            finally:
                await browser.close()
        hit = found(before, "image-alt")
        if not hit:
            raise RuntimeError("the engines no longer find a missing image description")
        if found(after, "image-alt"):
            raise RuntimeError("the engines still flag a correct image description")
        return f"3 engines agree on the planted problem ({', '.join(hit[0].engines)})"

    return await canaries.run_timed("web_scan", check)


@celery_app.task(name="web.canary", max_retries=0)
def canary_task() -> bool:
    async def run() -> bool:
        try:
            return await run_canary()
        finally:
            await dispose_engines()

    return asyncio.run(run())
