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
MAX_CROPS = 8  # pictures of anomalies per page, worst first (the AI check looks at them)
CROP_PAD = 24
CROP_MIN = (200, 90)
CROP_MAX = (900, 520)
CROP_QUALITY = 60
SEVERITY_RANK = {"critical": 0, "serious": 1, "moderate": 2, "minor": 3}


def empty_reading(error: str) -> dict:
    return {"ok": False, "error": error, "tier": TIER, "label": LABEL}


async def capture_reading(
    page, *, max_steps: int = MAX_STEPS, max_ms: int = MAX_MS, crops: bool = False
) -> dict:
    """Never raises. Returns ``{"ok": True, ...}`` or ``{"ok": False, "error": <code>}``. ``crops``: also take a small picture of the
    worst anomalies (only when the audit may take pictures of the page: a signed-in page may not)."""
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
    checks = run_checks(steps, visible, rtl=bool(raw.get("rtl")), truncated=bool(raw["truncated"]))
    tree = await _tree(page)
    await _element_trees(page, checks.anomalies)
    if crops:
        await _crops(page, checks.anomalies)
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


def crop_clip(a: dict) -> dict | None:
    """The part of the page to photograph for one anomaly: its element (and, for an order problem, the item spoken before it too),
    with some room around it, never smaller or larger than a readable picture."""
    rects = [
        r
        for r in (a.get("rect"), (a.get("detail") or {}).get("earlier_rect"))
        if r and r.get("w") and r.get("h")
    ]
    if not rects:
        return None
    x0 = min(r["x"] for r in rects) - CROP_PAD
    y0 = min(r["y"] for r in rects) - CROP_PAD
    x1 = max(r["x"] + r["w"] for r in rects) + CROP_PAD
    y1 = max(r["y"] + r["h"] for r in rects) + CROP_PAD
    x0, y0 = max(0, x0), max(0, y0)
    w = min(CROP_MAX[0], max(CROP_MIN[0], x1 - x0))
    h = min(CROP_MAX[1], max(CROP_MIN[1], y1 - y0))
    return {"x": x0, "y": y0, "width": w, "height": h}


async def _crops(page, anomalies: list[dict]) -> None:
    order = sorted(
        anomalies, key=lambda a: (SEVERITY_RANK.get(a["severity"], 9), a.get("step_index") or 0)
    )
    taken = 0
    for a in order:
        if taken >= MAX_CROPS:
            break
        clip = crop_clip(a)
        if clip is None:
            continue
        try:
            a["crop"] = await page.screenshot(
                full_page=True, type="jpeg", quality=CROP_QUALITY, clip=clip
            )
            taken += 1
        except (PlaywrightError, TimeoutError) as e:
            log.warning(
                "anomaly picture failed url=%s: %s", getattr(page, "url", "?"), str(e)[:120]
            )
