"""The picture behind a tagged figure in a PDF, so a model that can see can describe it (ADR 0026).

A tagged PDF ties each Figure element to marked content on a page (an MCID). The page's content stream wraps the drawing
commands for that figure in BDC/EMC with the same MCID; when the figure is a bitmap, one of those commands is `Do` of an image
XObject. We find that image, decode it, shrink it and re-encode it as a plain PNG or JPEG, so the model never receives the PDF's
own bytes or any filter we have not decoded ourselves.

Read-only and bounded, because the file is untrusted: pixel count is checked BEFORE decoding, the number of content operators
and nested forms is capped, and anything that cannot be decoded gives None (the caller then uses the words around the figure).
Vector drawings (charts made of lines and text) have no image object and give None too: that is said, not guessed at."""

from __future__ import annotations

import contextlib
import io
import threading

import pikepdf
from PIL import Image

from .pdf_structure import _mcids, find_element

MAX_OPERATORS = 200_000
MAX_FORM_DEPTH = 3
MAX_PIXELS = 40_000_000  # refuse to decode anything larger than this
MAX_SIDE = 1024  # what a model is sent: enough to read a chart, small enough to be cheap


def _mcid_of(operands, resources) -> int | None:
    """The MCID of a BDC's property list: an inline dictionary, or a name looked up in the page's /Properties."""
    if len(operands) < 2:
        return None
    props = operands[1]
    if isinstance(props, pikepdf.Name):
        with contextlib.suppress(Exception):
            props = resources.Properties[str(props)]
    if isinstance(props, pikepdf.Dictionary) and "/MCID" in props:
        with contextlib.suppress(Exception):
            return int(props.MCID)
    return None


def _images_in(xobjects, name: str, depth: int, found: list) -> None:
    try:
        xo = xobjects[name]
    except Exception:  # noqa: BLE001
        return
    sub = str(xo.get("/Subtype", ""))
    if sub == "/Image":
        found.append(xo)
    elif sub == "/Form" and depth < MAX_FORM_DEPTH:
        inner = xo.get("/Resources")
        xs = inner.get("/XObject") if inner is not None else None
        if xs is None:
            return
        with contextlib.suppress(Exception):
            for op, name2 in _do_ops(xo):
                if op == "Do":
                    _images_in(xs, name2, depth + 1, found)


def _do_ops(stream_or_page):
    n = 0
    for operands, operator in pikepdf.parse_content_stream(stream_or_page):
        n += 1
        if n > MAX_OPERATORS:
            return
        if str(operator) == "Do" and operands:
            yield "Do", str(operands[0])


class PdfPictures:
    """Opens a PDF once and answers 'what picture is this figure?' for many figures. One lock: pikepdf is not thread-safe."""

    def __init__(self, data: bytes) -> None:
        self._pdf = pikepdf.open(io.BytesIO(data))
        self._lock = threading.Lock()
        self._by_page: dict[int, dict[int, list]] = {}

    def close(self) -> None:
        with self._lock:
            self._pdf.close()

    def __enter__(self) -> PdfPictures:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def _page_images(self, page_no: int) -> dict[int, list]:
        """{mcid: [image XObjects drawn inside that marked content]} for one page, parsed once."""
        if page_no in self._by_page:
            return self._by_page[page_no]
        out: dict[int, list] = {}
        self._by_page[page_no] = out
        if not 1 <= page_no <= len(self._pdf.pages):
            return out
        page = self._pdf.pages[page_no - 1]
        res = page.get("/Resources")
        xobjects = res.get("/XObject") if res is not None else None
        if xobjects is None:
            return out
        stack: list[
            int | None
        ] = []  # the MCID of each open marked-content sequence (None when it has none)
        n = 0
        with contextlib.suppress(Exception):
            for operands, operator in pikepdf.parse_content_stream(page):
                n += 1
                if n > MAX_OPERATORS:
                    break
                op = str(operator)
                if op == "BDC":
                    stack.append(_mcid_of(operands, res))
                elif op == "BMC":
                    stack.append(None)
                elif op == "EMC":
                    if stack:
                        stack.pop()
                elif op == "Do" and operands:
                    found: list = []
                    _images_in(xobjects, str(operands[0]), 0, found)
                    for mcid in {m for m in stack if m is not None}:
                        out.setdefault(mcid, []).extend(found)
        return out

    def page_text(self, page_no: int | None, limit: int = 600) -> str:
        """The readable text of one page (tagged text, in marked-content order), cut at `limit` characters. Best effort."""
        from .pdf_text import mcid_text  # noqa: PLC0415

        if not page_no or not 1 <= page_no <= len(self._pdf.pages):
            return ""
        with self._lock, contextlib.suppress(Exception):
            by_id = mcid_text(self._pdf, self._pdf.pages[page_no - 1], set(range(4000)))
            text = " ".join(" ".join(by_id[k].split()) for k in sorted(by_id) if by_id[k].strip())
            return text[:limit]
        return ""

    def picture(
        self, fig_id: str, page_no: int | None, *, max_bytes: int
    ) -> tuple[str, bytes] | None:
        """(media type, bytes) of the largest bitmap inside the figure, or None."""
        if not page_no:
            return None
        with self._lock:
            el = find_element(self._pdf, fig_id)
            if not isinstance(el, pikepdf.Dictionary):
                return None
            images: list = []
            by_mcid = self._page_images(page_no)
            for mcid in _mcids(el):
                images.extend(by_mcid.get(mcid, []))
            candidates = []
            for im in images:
                with contextlib.suppress(Exception):
                    w, h = int(im.Width), int(im.Height)
                    if 0 < w * h <= MAX_PIXELS:
                        candidates.append((w * h, im))
            for _px, im in sorted(candidates, key=lambda c: -c[0]):
                out = _encode(im, max_bytes)
                if out is not None:
                    return out
        return None


def _encode(im, max_bytes: int) -> tuple[str, bytes] | None:
    try:
        pil = pikepdf.PdfImage(im).as_pil_image()
        pil.load()
    except Exception:  # noqa: BLE001  (an exotic filter or colour space: the caller falls back to the words around it)
        return None
    if pil.mode in ("RGBA", "LA", "P"):
        pil = pil.convert("RGBA")
        bg = Image.new("RGB", pil.size, (255, 255, 255))  # transparency shown on white, like a page
        bg.paste(pil, mask=pil.split()[-1])
        pil = bg
    elif pil.mode not in ("RGB", "L"):
        pil = pil.convert("RGB")
    pil.thumbnail((MAX_SIDE, MAX_SIDE))
    for fmt, kwargs, media in (
        ("PNG", {"optimize": True}, "image/png"),
        ("JPEG", {"quality": 85}, "image/jpeg"),
        ("JPEG", {"quality": 60}, "image/jpeg"),
    ):
        buf = io.BytesIO()
        with contextlib.suppress(Exception):
            pil.convert("RGB").save(buf, fmt, **kwargs) if fmt == "JPEG" else pil.save(
                buf, fmt, **kwargs
            )
        if 0 < buf.tell() <= max_bytes:
            return media, buf.getvalue()
    return None
