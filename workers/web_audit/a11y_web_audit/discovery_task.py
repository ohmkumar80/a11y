"""The ``web.discover`` Celery task: one discovery run for a project (ADR 0031).

QUEUED -> RUNNING -> SUCCEEDED | FAILED. No audit credit is involved, so there is nothing to give back. Pages are saved as they are found
(so the list fills while it runs) and a heartbeat is written with each batch so the sweeper can tell a dead worker from a slow site.
Re-crawl: pages that were not seen again are marked removed, but only when the run was not cut short by the page cap and the site answered."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid

from a11y_core.celery_app import celery_app
from a11y_core.config import definitions as _definitions  # noqa: F401
from a11y_core.config import get_config
from a11y_core.db import dispose_engines, tenant_session
from a11y_core.site_urls import excluded_by
from sqlalchemy import text

from .discovery import DiscoveryOptions, FoundPage, discover

log = logging.getLogger(__name__)
DIFF_LIST_CAP = 200
UNREACHABLE = {"unreachable", "timeout", "blocked"}


def _sess(org_id: uuid.UUID):
    # Workers act for the whole organisation, so they see every project of it (ADR 0030).
    return tenant_session(org_id, org_admin=True)


async def _fail(org_id: uuid.UUID, run_id: uuid.UUID, code: str, detail: str) -> None:
    async with _sess(org_id) as db:
        await db.execute(
            text(
                "UPDATE discovery_runs SET status='FAILED', error_code=:c, error_detail=:d, finished_at=now() "
                "WHERE id=:i AND status IN ('QUEUED','RUNNING')"
            ),
            {"c": code, "d": detail, "i": run_id},
        )


async def run_discovery(
    org_id: uuid.UUID, run_id: uuid.UUID, *, opts_override: DiscoveryOptions | None = None
) -> str:
    """Returns the final status. Never raises for run-level problems."""
    async with _sess(org_id) as db:
        run = (
            await db.execute(
                text("SELECT * FROM discovery_runs WHERE id=:i FOR UPDATE"), {"i": run_id}
            )
        ).first()
        if run is None:
            return "MISSING"
        if run.status in ("SUCCEEDED", "FAILED"):
            return run.status  # redelivery after completion
        proj = (
            await db.execute(
                text("SELECT base_url, crawl_settings FROM projects WHERE id=:p"),
                {"p": run.project_id},
            )
        ).first()
        if proj is None or not proj.base_url:
            await db.execute(
                text(
                    "UPDATE discovery_runs SET status='FAILED', error_code='no_site', error_detail='This project has no site address.', finished_at=now() WHERE id=:i"
                ),
                {"i": run_id},
            )
            return "FAILED"
        started = (
            await db.execute(
                text(
                    "UPDATE discovery_runs SET status='RUNNING', started_at=now(), heartbeat_at=now(), attempts=attempts+1, "
                    "pages_found=0, pages_new=0, pages_removed=0, pages_changed=0, capped=false, diff='{}'::jsonb "
                    "WHERE id=:i RETURNING started_at"
                ),
                {"i": run_id},
            )
        ).scalar_one()
        seeds = [
            (r.url, r.source)
            for r in (
                await db.execute(
                    text(
                        "SELECT url, source FROM project_pages WHERE project_id=:p AND source IN ('manual','csv') "
                        "AND removed_at IS NULL ORDER BY first_seen LIMIT 1000"
                    ),
                    {"p": run.project_id},
                )
            ).all()
        ]
        indexed = (
            await db.execute(
                text(
                    "SELECT count(*) FROM project_pages WHERE project_id=:p AND removed_at IS NULL"
                ),
                {"p": run.project_id},
            )
        ).scalar_one()
        plan_id = (await db.execute(text("SELECT plan_id FROM subscriptions"))).scalar_one_or_none()
    limits = (
        await get_config().effective("discovery.limits", org_id=org_id, plan_id=plan_id)
    ).value
    patterns = list((proj.crawl_settings or {}).get("exclude") or [])
    opts = opts_override or DiscoveryOptions(
        max_pages=run.max_pages,
        max_depth=run.max_depth,
        exclude=patterns,
        politeness_delay_ms=limits.politeness_delay_ms,
        request_timeout_s=limits.request_timeout_seconds,
        max_page_bytes=limits.max_page_kb * 1024,
        max_sitemaps=limits.max_sitemaps,
        seeds=seeds,
    )
    if opts_override is not None and not opts.seeds:
        opts.seeds = seeds  # an override (tests) still checks the pages people added by hand
    state = {"found": 0, "indexed": indexed, "skipped_cap": 0}
    new: list[str] = []
    changed: list[dict] = []
    counts = {"new": 0, "changed": 0}
    sources: dict[str, int] = {}

    async def save(batch: list[FoundPage]) -> None:
        async with _sess(org_id) as db:
            existing = {
                r.url: r
                for r in (
                    await db.execute(
                        text(
                            "SELECT url, title, template_key, http_status, excluded FROM project_pages "
                            "WHERE project_id=:p AND url = ANY(:u)"
                        ),
                        {"p": run.project_id, "u": [b.url for b in batch]},
                    )
                ).all()
            }
            for pg in batch:
                sources[pg.source] = sources.get(pg.source, 0) + 1
                row = {
                    "p": run.project_id, "o": org_id, "u": pg.url, "c": pg.canonical_url, "t": pg.title, "s": pg.section,
                    "k": pg.template_key, "h": pg.http_status, "e": pg.error_code, "d": pg.error_detail, "r": pg.redirect_to,
                    "dp": pg.depth, "src": pg.source, "run": run_id,
                }  # fmt: skip
                old = existing.get(pg.url)
                if old is not None:
                    await db.execute(
                        text(
                            "UPDATE project_pages SET canonical_url=:c, title=:t, section=:s, template_key=:k, http_status=:h, "
                            "error_code=:e, error_detail=:d, redirect_to=:r, depth=coalesce(:dp, depth), last_seen=now(), "
                            "removed_at=NULL, run_id=:run WHERE project_id=:p AND url=:u"
                        ),
                        row,
                    )
                    what = [
                        n
                        for n, a, b in (("title", old.title, pg.title), ("layout", old.template_key, pg.template_key), ("status", old.http_status, pg.http_status))
                        if old.http_status is not None and a != b
                    ]  # fmt: skip
                    if what:
                        counts["changed"] += 1
                        if len(changed) < DIFF_LIST_CAP:
                            changed.append({"url": pg.url, "what": what})
                else:
                    if state["indexed"] >= run.max_pages:
                        state["skipped_cap"] += 1
                        continue
                    pattern = excluded_by(pg.url, patterns)
                    await db.execute(
                        text(
                            "INSERT INTO project_pages (id, organization_id, project_id, url, canonical_url, title, section, "
                            "template_key, http_status, error_code, error_detail, redirect_to, depth, source, excluded, excluded_by, "
                            "last_seen, run_id) VALUES (gen_random_uuid(), :o, :p, :u, :c, :t, :s, :k, :h, :e, :d, :r, :dp, :src, "
                            ":x, :xb, now(), :run) ON CONFLICT (project_id, url) DO NOTHING"
                        ),
                        row | {"x": pattern, "xb": "pattern" if pattern else None},
                    )
                    state["indexed"] += 1
                    counts["new"] += 1
                    if len(new) < DIFF_LIST_CAP:
                        new.append(pg.url)
            state["found"] += len(batch)
            await db.execute(
                text(
                    "UPDATE discovery_runs SET heartbeat_at=now(), pages_found=:f, pages_new=:n, pages_changed=:c WHERE id=:i"
                ),
                {"f": state["found"], "n": counts["new"], "c": counts["changed"], "i": run_id},
            )

    try:
        result = await discover(proj.base_url, opts, on_batch=save)
    except Exception:  # noqa: BLE001 - anything unexpected is our fault: fail cleanly
        log.exception("discovery %s crashed", run_id)
        await _fail(
            org_id, run_id, "system_error", "Something went wrong on our side. Please try again."
        )
        return "FAILED"

    reached = [
        p
        for p in result.pages
        if p.http_status is not None and p.http_status < 400 and p.error_code is None
    ]
    if not reached:
        first = result.pages[0] if result.pages else None
        code = first.error_code if first and first.error_code else "no_pages"
        detail = (
            first.error_detail if first else None
        ) or "We could not find any pages on that site."
        await _fail(org_id, run_id, code, detail)
        return "FAILED"

    removed: list[str] = []
    async with _sess(org_id) as db:
        if not result.capped:
            removed = [
                r[0]
                for r in (
                    await db.execute(
                        text(
                            "UPDATE project_pages SET removed_at=now() WHERE project_id=:p AND source IN ('sitemap','link') "
                            "AND removed_at IS NULL AND (last_seen IS NULL OR last_seen < :s) "
                            "AND NOT (excluded AND excluded_by='pattern') RETURNING url"
                        ),
                        {"p": run.project_id, "s": started},
                    )
                ).all()
            ]
        diff = {
            "new": new,
            "removed": removed[:DIFF_LIST_CAP],
            "changed": changed,
            "skipped_for_plan_cap": state["skipped_cap"],
            "sitemaps_read": result.sitemaps_read,
            "robots_blocked": result.robots_blocked,
            "excluded_by_patterns": result.excluded_skipped,
        }
        await db.execute(
            text(
                "UPDATE discovery_runs SET status='SUCCEEDED', finished_at=now(), pages_removed=:r, capped=:cap, "
                "sources=CAST(:src AS jsonb), diff=CAST(:diff AS jsonb) WHERE id=:i AND status='RUNNING'"
            ),
            {
                "r": len(removed),
                "cap": result.capped or state["skipped_cap"] > 0,
                "src": json.dumps(sources),
                "diff": json.dumps(diff),
                "i": run_id,
            },
        )
    return "SUCCEEDED"


@celery_app.task(name="web.discover", acks_late=True, max_retries=0)
def discover_task(org_id: str, run_id: str) -> str:
    async def run() -> str:
        try:
            return await run_discovery(uuid.UUID(org_id), uuid.UUID(run_id))
        finally:
            await dispose_engines()

    return asyncio.run(run())
