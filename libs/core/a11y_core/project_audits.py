"""Starting an audit of chosen pages (ADR 0032), shared by the API and the scheduler (ADR 0034) so both obey exactly the same rules:
the organisation's running-audit limit, one atomic reservation of the credits, and the audit and its pages stored together."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence

from sqlalchemy import text

from . import billing, flags, notify, project_logins
from .celery_app import celery_app
from .config import definitions as _definitions  # noqa: F401
from .config import get_config
from .db import tenant_session
from .models import AuditLog
from .scan_jobs import USAGE_FEATURE, fail_scan

log = logging.getLogger(__name__)


class AuditStartError(Exception):
    """The audit could not be started. The message is meant for the person."""

    def __init__(
        self, message: str, code: str, status: int = 409, retry_after: int | None = None
    ) -> None:
        super().__init__(message)
        self.message, self.code, self.status, self.retry_after = message, code, status, retry_after


async def sign_in_outlook(org_id: uuid.UUID, project_id: uuid.UUID, plan_id: str) -> str:
    """What an audit of this project does about signing in, as one word: ``none`` (no login saved), ``off`` (saved, switched off), ``ready``,
    ``paused`` (three failed sign-ins in a row) or ``not_available`` (the plan or an administrator's switch does not allow it)."""
    async with tenant_session(org_id, org_admin=True) as db:
        why_not = await project_logins.usable_for_audit(db, project_id)
        if why_not == "no_login":
            return "none"
        if why_not == "disabled":
            return "off"
        ent = await billing.entitlement(db, plan_id, project_logins.FEATURE)
    if not ent.enabled or not await flags.enabled(
        "signed_in_audits", org_id=org_id, plan_id=plan_id
    ):
        return "not_available"
    return "paused" if why_not == "login_failing" else "ready"


async def _decide_sign_in(
    org_id: uuid.UUID, project_id: uuid.UUID, plan_id: str, signed_in: bool | None
) -> bool:
    """Whether this audit signs in (ADR 0036). Refuses with a plain reason instead of quietly auditing as a visitor."""
    if signed_in is False:
        return False
    outlook = await sign_in_outlook(org_id, project_id, plan_id)
    if outlook == "none" or (outlook == "off" and signed_in is None):
        if signed_in:
            raise AuditStartError(
                "This project has no test-account login. Add one in Settings, then try again.",
                "no_login",
                409,
            )
        return False
    if outlook == "not_available":
        raise AuditStartError(
            "Signed-in audits are not available on your plan at the moment, so this audit was not started. "
            "Choose to audit as a visitor, or switch the login off.",
            "login_not_available",
            403,
        )
    if outlook == "off":  # asked for explicitly while switched off
        raise AuditStartError(
            "The login is switched off for this project. Switch it on in Settings, or audit as a visitor.",
            "login_disabled",
            409,
        )
    if outlook == "paused":
        raise AuditStartError(project_logins.MESSAGES["login_failing"], "login_failing", 409)
    return True


async def start_pages_audit(
    org_id: uuid.UUID,
    user_id: uuid.UUID,
    project_id: uuid.UUID,
    rows: Sequence,
    standards: list[str],
    *,
    parent: uuid.UUID | None = None,
    schedule_id: uuid.UUID | None = None,
    org_admin: bool = False,
    signed_in: bool | None = None,
) -> uuid.UUID:
    """Reserve one credit for each page, store the audit and its pages, and queue it. Nothing is created if the credits are not there
    (``billing.QuotaExceeded``). ``rows`` have a ``url`` and, when the page is in the project's list, an ``id``.

    ``signed_in``: True signs in with the project's login (refused if it cannot be used), False audits as a visitor, None follows the project's login:
    sign in if it has one that is switched on, and refuse (rather than quietly audit as a visitor) if that login is paused or no longer in the plan."""
    if not rows:
        raise AuditStartError("There are no pages to audit.", "no_pages", 422)
    async with tenant_session(org_id) as db:
        plan_id = (await billing.load_subscription(db)).plan_id
    s = (await get_config().effective("scan.engines", org_id=org_id, plan_id=plan_id)).value
    scan_id = uuid.uuid4()
    authenticated = await _decide_sign_in(org_id, project_id, plan_id, signed_in)
    try:
        async with tenant_session(org_id, user_id=user_id, org_admin=org_admin) as db:
            await billing.require_writable(
                db, lock=True
            )  # serialises per organisation, so the cap below cannot be raced past
            running = (
                await db.execute(
                    text("SELECT count(*) FROM scan_jobs WHERE status IN ('QUEUED','RUNNING')")
                )
            ).scalar_one()
            if running >= s.max_concurrent_per_org:
                raise AuditStartError(
                    f"{running} audits are already running. Wait for one to finish.",
                    "too_many_scans",
                    429,
                    retry_after=30,
                )
            await billing.reserve(
                db, org_id, USAGE_FEATURE, str(scan_id), len(rows)
            )  # QuotaExceeded: nothing is created
            await db.execute(
                text(
                    "INSERT INTO scan_jobs (id, organization_id, created_by, start_url, mode, max_pages, standards, project_id, parent_scan_id, schedule_id, authenticated) "
                    "VALUES (:i, :o, :u, :url, 'pages', :n, :s, :pr, :par, :sch, :auth)"
                ),
                {
                    "i": scan_id,
                    "o": org_id,
                    "u": user_id,
                    "url": rows[0].url,
                    "n": len(rows),
                    "s": standards,
                    "pr": project_id,
                    "par": parent,
                    "sch": schedule_id,
                    "auth": authenticated,
                },
            )
            for pos, r in enumerate(rows):
                await db.execute(
                    text(
                        "INSERT INTO scan_job_pages (id, organization_id, scan_id, project_page_id, url, position) "
                        "VALUES (gen_random_uuid(), :o, :s, :pp, :u, :pos)"
                    ),
                    {
                        "o": org_id,
                        "s": scan_id,
                        "pp": getattr(r, "id", None),
                        "u": r.url,
                        "pos": pos,
                    },
                )
            db.add(
                AuditLog(
                    organization_id=org_id,
                    actor_user_id=user_id,
                    action="project.audit_started",
                    detail={
                        "project_id": str(project_id),
                        "scan_id": str(scan_id),
                        "pages": len(rows),
                        "rerun_of": str(parent) if parent else None,
                        "schedule_id": str(schedule_id) if schedule_id else None,
                        "signed_in": authenticated,
                    },
                )
            )
    except billing.QuotaExceeded as e:
        if e.code == "quota_exceeded" and e.extra.get("limit") is not None:
            await notify.notify_quota_reached(
                org_id, e.extra["used"], e.extra["limit"], str(billing.period_start())
            )
        raise
    try:
        celery_app.send_task("web.scan", args=[str(org_id), str(scan_id)], queue="web")
    except Exception:  # noqa: BLE001
        await fail_scan(
            org_id, scan_id, "queue_unavailable", "We could not start the audit. Your credits were returned. Try again shortly.",
            system_fault=True, email=False,
        )  # fmt: skip
        raise AuditStartError(
            "We could not start the audit right now. Please try again shortly.",
            "queue_unavailable",
            503,
        ) from None
    return scan_id
