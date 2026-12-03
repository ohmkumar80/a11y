"""The picture of a problem that goes into reports: the saved screenshot of its page, cropped around the element and with the
element outlined. The crop rules and the outline are the same as the Fix Workbench's (``PageShot.tsx``), so a report shows what
people saw there. It is small on purpose (``MAX_W`` pixels wide, shown about half a page wide), and it is never the only way to
learn about the problem: the element's HTML and the page address are printed beside it.

A page's screenshot is a JPEG of the top of the page. An element that is hidden, off to the side or lower than the saved part has
no picture, and the report simply omits it."""

from __future__ import annotations

import base64
import io
from dataclasses import dataclass

from PIL import Image, ImageDraw

PAD, MIN_W, MIN_H = 56, 480, 270  # as in PageShot.tsx
MAX_W = 640  # pixels in the embedded picture
RING = 5  # the outline: a white ring (2 px) inside a dark-red ring (3 px), so it shows on light and dark backgrounds
RED, WHITE = (176, 0, 32), (255, 255, 255)
MAX_PIXELS = 40_000_000  # refuse absurd images instead of decoding them


@dataclass(frozen=True)
class Shot:
    b64: str
    w: int
    h: int


def alt(page_url: str) -> str:
    return (
        f"Screenshot of {page_url}, zoomed in on the element with the problem, which is outlined."
    )


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def crop(jpeg: bytes, rect: dict | None) -> Shot | None:
    """The element's picture, or ``None`` when it cannot be shown (hidden, off to the side, below the saved part, bad image)."""
    if not rect:
        return None
    try:
        x, y, w, h = (float(rect[k]) for k in ("x", "y", "w", "h"))
        img = Image.open(io.BytesIO(jpeg))
        if img.width * img.height > MAX_PIXELS:
            return None
        img = img.convert("RGB")
    except Exception:  # noqa: BLE001 - a missing or damaged picture must never stop a report
        return None
    full_w, full_h = img.size
    if w <= 0 or h <= 0 or x >= full_w or x + w <= 0 or y >= full_h:
        return None
    cw = min(full_w, max(MIN_W, w + 2 * PAD))
    ch = min(full_h, max(MIN_H, h + 2 * PAD))
    cx = _clamp(x - (cw - w) / 2, 0, full_w - cw)
    cy = _clamp(y - (ch - h) / 2, 0, full_h - ch)
    out = img.crop((round(cx), round(cy), round(cx + cw), round(cy + ch)))
    # Draw on the crop, in its own pixels.
    ex0, ey0 = x - round(cx), y - round(cy)
    ex1, ey1 = ex0 + max(w, 6), ey0 + max(h, 6)
    d = ImageDraw.Draw(out)
    d.rectangle([ex0 - RING, ey0 - RING, ex1 + RING - 1, ey1 + RING - 1], outline=RED, width=3)
    d.rectangle([ex0 - 2, ey0 - 2, ex1 + 1, ey1 + 1], outline=WHITE, width=2)
    if out.width > MAX_W:
        out = out.resize((MAX_W, max(1, round(out.height * MAX_W / out.width))), Image.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, "JPEG", quality=82, optimize=True)
    return Shot(base64.b64encode(buf.getvalue()).decode("ascii"), out.width, out.height)
