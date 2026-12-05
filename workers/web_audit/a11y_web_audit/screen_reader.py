"""Screen reader capture for one scanned page (ADR 0037, US-384 and US-385): what a screen reader would say, from the top of the
page to the end, plus the browser's accessibility tree, plus the anomalies the code checks find (US-386).

Tier 1 evidence: a *virtual* screen reader that follows the accessibility tree and the specifications. It is a simulation, and
every result carries that label. Nothing here ever fails a scan: any problem is returned on the reading, and the scan goes on.
"""

from __future__ import annotations

import asyncio
import logging

from playwright.async_api import Error as PlaywrightError

from .engines import load_reader, reader_runner_source
from .sr_checks import run_checks

log = logging.getLogger(__name__)
TIER = 1
LABEL = "automated screen reader simulation"
MAX_STEPS = 2500
MAX_MS = 20_000
MAX_TREE_CHARS = 200_000
MAX_ELEMENT_TREES = (
    30  # anomalies that also get the browser's own view of the element, for the AI check
)
ELEMENT_TREE_CHARS = 1500


def empty_reading(error: str) -> dict:
    return {"ok": False, "error": error, "tier": TIER, "label": LABEL}


async def capture_reading(page, *, max_steps: int = MAX_STEPS, max_ms: int = MAX_MS) -> dict:
    """Never raises. Returns ``{"ok": True, ...}`` or ``{"ok": False, "error": <code>}``."""
    try:
        source, version = load_reader()
        await page.add_script_tag(content=source)
        await page.add_script_tag(content=reader_runner_source())
        raw = await asyncio.wait_for(
            page.evaluate(
                "(o) => window.__a11yReadScreen(o)", {"maxSteps": max_steps, "maxMs": max_ms}
            ),
            timeout=max_ms / 1000 + 10,
        )
    except (PlaywrightError, TimeoutError, OSError, RuntimeError) as e:
        log.warning(
            "screen reader capture failed url=%s: %s", getattr(page, "url", "?"), str(e)[:200]
        )
        return empty_reading("capture_failed")
    steps, visible = raw["steps"], raw["visible"]
    checks = run_checks(steps, visible, rtl=bool(raw.get("rtl")))
    tree = await _tree(page)
    await _element_trees(page, checks.anomalies)
    return {
        "ok": True,
        "tier": TIER,
        "label": LABEL,
        "reader": {"name": "virtual-screen-reader", "version": version},
        "steps": steps,
        "truncated": bool(raw["truncated"]),
        "reason": raw.get("reason"),
        "ms": raw["ms"],
        "tree": tree,
        "anomalies": checks.anomalies,
        "counts": checks.counts,
        "capped": checks.capped,
        "visible_text_items": len(visible),
    }


async def _tree(page) -> str | None:
    """The browser's accessibility tree for the whole page, as the compact text Playwright writes. Best effort."""
    try:
        text = await page.locator("body").aria_snapshot(timeout=8000)
    except (PlaywrightError, TimeoutError) as e:
        log.warning("accessibility tree failed url=%s: %s", getattr(page, "url", "?"), str(e)[:160])
        return None
    return text[:MAX_TREE_CHARS]


async def _element_trees(page, anomalies: list[dict]) -> None:
    n = 0
    for a in anomalies:
        if n >= MAX_ELEMENT_TREES:
            break
        if not a.get("xpath"):
            continue
        try:
            a["aria"] = (
                await page.locator(f"xpath={a['xpath']}").first.aria_snapshot(timeout=1500)
            )[:ELEMENT_TREE_CHARS]
            n += 1
        except (PlaywrightError, TimeoutError):
            continue
