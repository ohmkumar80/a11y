"""Starting an audit of chosen pages (ADR 0032), shared by the API and the scheduler (ADR 0034) so both obey exactly the same rules:
the organisation's running-audit limit, one atomic reservation of the credits, and the audit and its pages stored together."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence

from sqlalchemy import text

from . import billing, notify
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
) -> uuid.UUID:
    """Reserve one credit for each page, store the audit and its pages, and queue it. Nothing is created if the credits are not there
    (``billing.QuotaExceeded``). ``rows`` have a ``url`` and, when the page is in the project's list, an ``id``."""
    if not rows:
        raise AuditStartError("There are no pages to audit.", "no_pages", 422)
    async with tenant_session(org_id) as db:
        plan_id = (await billing.load_subscription(db)).plan_id
    s = (await get_config().effective("scan.engines", org_id=org_id, plan_id=plan_id)).value
    scan_id = uuid.uuid4()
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
                    "INSERT INTO scan_jobs (id, organization_id, created_by, start_url, mode, max_pages, standards, project_id, parent_scan_id, schedule_id) "
                    "VALUES (:i, :o, :u, :url, 'pages', :n, :s, :pr, :par, :sch)"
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
