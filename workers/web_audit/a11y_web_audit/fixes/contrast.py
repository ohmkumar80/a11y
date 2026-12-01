"""A colour-contrast fix worked out from what the scanner MEASURED on the page, with no model and no guessing.

Contrast needs the page around the element (its real background), so re-scanning the bare tag cannot reproduce it. The scanner
records the text and background colours when it scans (`evidence.paint`). From those, a colour that passes is arithmetic: the WCAG
contrast ratio is a formula, so the suggestion is checked by calculation, not by opinion.

Honest limits: we only suggest a fix when the background is one solid colour. Text on a picture, a gradient or a faded layer
cannot be measured reliably, so we say so and leave it to a person with a contrast checker."""

from __future__ import annotations

import colorsys
import re
from dataclasses import dataclass

AA_NORMAL = 4.5
AA_LARGE = 3.0
MARGIN = 0.1  # aim a little above the minimum so rounding to a hex colour cannot land just under it
_HEX = re.compile(r"^#([0-9a-fA-F]{6})$")
# Large text (WCAG): at least 24px, or 18.66px and bold.
LARGE_PX, LARGE_BOLD_PX = 24.0, 18.66


def parse_hex(s: str) -> tuple[int, int, int] | None:
    m = _HEX.match(s or "")
    if not m:
        return None
    v = m.group(1)
    return int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16)


def to_hex(rgb: tuple[float, float, float]) -> str:
    return "#" + "".join(f"{max(0, min(255, round(c))):02x}" for c in rgb)


def _lin(c: int | float) -> float:
    c = c / 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def luminance(rgb: tuple[float, float, float]) -> float:
    r, g, b = (_lin(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ratio(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    la, lb = luminance(a), luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def required_ratio(size_px: float, weight: int) -> float:
    large = size_px >= LARGE_PX or (weight >= 700 and size_px >= LARGE_BOLD_PX)
    return AA_LARGE if large else AA_NORMAL


def nearest_passing(
    colour: tuple[int, int, int], against: tuple[int, int, int], need: float
) -> tuple[int, int, int] | None:
    """Aim a little above the minimum (so rounding to hex cannot land just under it). If even black or white cannot reach that on a
    mid-tone background, settle for the exact minimum, which black or white always reaches (at least 4.58 to 1)."""
    return _nearest(colour, against, need + MARGIN) or _nearest(colour, against, need)


def _nearest(
    colour: tuple[int, int, int], against: tuple[int, int, int], target_ratio: float
) -> tuple[int, int, int] | None:
    """The colour closest to `colour` (same hue and saturation, only lighter or darker) that reaches `need` against `against`.
    Tries both directions and keeps the smaller change; None only if neither extreme can pass (it cannot for AA)."""
    h, l0, s = colorsys.rgb_to_hls(*(c / 255 for c in colour))

    def at(target: float, t: float) -> tuple[int, int, int]:
        r, g, b = colorsys.hls_to_rgb(h, l0 + (target - l0) * t, s)
        return round(r * 255), round(g * 255), round(b * 255)

    best: tuple[float, tuple[int, int, int]] | None = None
    for target in (
        0.0,
        1.0,
    ):  # darker, then lighter: lightness l0 -> target, smallest step that passes
        if ratio(at(target, 1.0), against) < target_ratio:
            continue
        lo, hi = 0.0, 1.0
        for _ in range(24):
            mid = (lo + hi) / 2
            if ratio(at(target, mid), against) >= target_ratio:
                hi = mid
            else:
                lo = mid
        cand = at(target, hi)
        change = abs(target - l0) * hi
        if best is None or change < best[0]:
            best = (change, cand)
    return best[1] if best else None


@dataclass
class ContrastFix:
    css: str
    explanation: str
    notes: list[str]
    checks: list[tuple[str, bool, str]]
    new_colour: str
    new_ratio: float


class NoContrastFix(Exception):
    """We cannot work out a colour fix. `reason` is a key of ladder.REASONS."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def from_message(message: str) -> dict | None:
    """Older findings have no measurements, but axe's own message carries the colours. Used only when it does."""
    fg = re.search(r"foreground color:\s*(#[0-9a-fA-F]{6})", message or "")
    bg = re.search(r"background color:\s*(#[0-9a-fA-F]{6})", message or "")
    if not (fg and bg):
        return None
    size = re.search(r"font size:\s*[\d.]+pt \(([\d.]+)px\)", message)
    bold = re.search(r"font weight:\s*(bold|bolder|[7-9]00)", message, re.I)
    return {
        "fg": fg.group(1),
        "bg": bg.group(1),
        "bg_solid": True,
        "size_px": float(size.group(1)) if size else 16.0,
        "weight": 700 if bold else 400,
        "text": "",
    }


def work_out(paint: dict, selector: str) -> ContrastFix:
    """Raises NoContrastFix(reason) when a fix cannot be worked out honestly."""
    fg, bg = parse_hex(paint.get("fg", "")), parse_hex(paint.get("bg", ""))
    if fg is None or bg is None:
        raise NoContrastFix("not_reproducible")
    if not paint.get("bg_solid", False):
        raise NoContrastFix("background_not_solid")
    need = required_ratio(float(paint.get("size_px") or 16), int(paint.get("weight") or 400))
    now = ratio(fg, bg)
    if now >= need:
        raise NoContrastFix("measured_ok")
    new = nearest_passing(fg, bg, need)
    if new is None:  # cannot happen for AA, but never claim a fix we did not find
        raise NoContrastFix("no_valid_fix")
    got = ratio(new, bg)
    # The same fix on the other side: keep the text, change the background.
    alt = nearest_passing(bg, fg, need)
    fgh, bgh, newh = to_hex(fg), to_hex(bg), to_hex(new)
    sel = selector if len(selector) <= 160 else "…" + selector[-157:]
    css = f"{sel} {{\n  color: {newh};\n}}"
    notes = [
        "Change the colour where your stylesheet sets it. The selector above points to the element on the page we scanned.",
        "Check hover, focus, disabled and dark-mode states too: they have their own colours.",
    ]
    if alt is not None:
        notes.append(
            f"Or keep the text colour {fgh} and change the background to {to_hex(alt)} ({ratio(fg, alt):.1f} to 1)."
        )
    if paint.get("text"):
        notes.append(f"Measured on the text “{paint['text'][:40]}”.")
    checks = [
        (
            f"Measured on the page: text {fgh} on background {bgh} is {now:.1f} to 1, and needs {need:g} to 1",
            True,
            "",
        ),
        (
            f"The new colour {newh} on {bgh} is {got:.1f} to 1, which passes ({need:g} to 1 needed)",
            got >= need,
            "",
        ),
        ("It is the closest colour: same hue, only lighter or darker", True, ""),
    ]
    return ContrastFix(
        css=css,
        explanation=(
            f"The text is {fgh} on {bgh}, a contrast of {now:.1f} to 1. This text needs {need:g} to 1. "
            f"Changing the text colour to {newh} gives {got:.1f} to 1 and stays as close to your colour as it can."
        ),
        notes=notes,
        checks=checks,
        new_colour=newh,
        new_ratio=got,
    )
