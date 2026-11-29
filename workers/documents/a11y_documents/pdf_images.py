"""The picture behind a tagged figure in a PDF, so a model that can see can describe it (ADR 0026).

A tagged PDF ties each Figure element to marked content on a page (an MCID). The page's content stream wraps the drawing
commands for that figure in BDC/EMC with the same MCID; when the figure is a bitmap, one of those commands is `Do` of an image
XObject. We find that image, decode it, shrink it and re-encode it as a plain PNG or JPEG, so the model never receives the PDF's
own bytes or any filter we have not decoded ourselves.

A figure drawn with vector graphics (icons, shapes, a chart made of lines) has no bitmap. For those we work out where the figure
is drawn on its page (the bounding box of its drawing commands, tracked through the page's transformations), render the page with
pdfium and crop that area, so a model still sees the figure. A figure smaller than a few points across is a line, dot or
decoration: it is reported as too small, not sent.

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
MIN_FIGURE_PT = (
    6  # a drawn figure narrower or shorter than this (in points) is a rule, dot or decoration
)
PAD_PT = 6
RENDER_SCALE = 2.0  # 144 dpi
MAX_RENDER_PIXELS = 16_000_000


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


def _mul(m, n):
    """Matrix product for PDF's row-vector convention: apply `m`, then `n`."""
    a, b, c, d, e, f = m
    a2, b2, c2, d2, e2, f2 = n
    return (
        a * a2 + b * c2,
        a * b2 + b * d2,
        c * a2 + d * c2,
        c * b2 + d * d2,
        e * a2 + f * c2 + e2,
        e * b2 + f * d2 + f2,
    )


def _apply(m, x, y):
    return (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5])


_PAINT = {"S", "s", "f", "F", "f*", "B", "B*", "b", "b*"}


class _Box:
    def __init__(self) -> None:
        self.v: list[float] | None = None

    def add(self, x: float, y: float) -> None:
        if self.v is None:
            self.v = [x, y, x, y]
        else:
            self.v[0], self.v[1] = min(self.v[0], x), min(self.v[1], y)
            self.v[2], self.v[3] = max(self.v[2], x), max(self.v[3], y)

    def merge(self, other: list[float]) -> None:
        self.add(other[0], other[1])
        self.add(other[2], other[3])


class PdfPictures:
    """Opens a PDF once and answers 'what picture is this figure?' for many figures. One lock: pikepdf is not thread-safe."""

    def __init__(self, data: bytes) -> None:
        self._data = data
        self._pdf = pikepdf.open(io.BytesIO(data))
        self._lock = threading.Lock()
        self._by_page: dict[int, tuple[dict[int, list], dict[int, list[float]]]] = {}
        self._pdfium = None
        self._text: dict[int, str] = {}
        self._rendered: tuple[int, tuple | None] | None = None

    def close(self) -> None:
        with self._lock:
            self._rendered = None
            if self._pdfium is not None:
                with contextlib.suppress(Exception):
                    self._pdfium.close()
            self._pdf.close()

    def __enter__(self) -> PdfPictures:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def _scan(self, page_no: int) -> tuple[dict[int, list], dict[int, list[float]]]:
        """For one page, parsed once: ({mcid: image XObjects drawn inside it}, {mcid: [x0, y0, x1, y1] drawn area in page space})."""
        if page_no in self._by_page:
            return self._by_page[page_no]
        imgs: dict[int, list] = {}
        boxes: dict[int, _Box] = {}
        self._by_page[page_no] = (imgs, {})
        if not 1 <= page_no <= len(self._pdf.pages):
            return self._by_page[page_no]
        page = self._pdf.pages[page_no - 1]
        res = page.get("/Resources")
        xobjects = res.get("/XObject") if res is not None else None
        stack: list[
            int | None
        ] = []  # the MCID of each open marked-content sequence (None when it has none)
        ctm = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
        saved: list[tuple] = []
        path = _Box()
        n = 0

        def active() -> set[int]:
            return {m for m in stack if m is not None}

        def paint(box: list[float] | None) -> None:
            if box is not None:
                for m in active():
                    boxes.setdefault(m, _Box()).merge(box)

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
                elif op == "q":
                    saved.append(ctm)
                elif op == "Q":
                    if saved:
                        ctm = saved.pop()
                elif op == "cm" and len(operands) == 6:
                    ctm = _mul(tuple(float(x) for x in operands), ctm)
                elif op in ("m", "l") and len(operands) == 2:
                    path.add(*_apply(ctm, float(operands[0]), float(operands[1])))
                elif op == "c" and len(operands) == 6:
                    for i in (0, 2, 4):
                        path.add(*_apply(ctm, float(operands[i]), float(operands[i + 1])))
                elif op in ("v", "y") and len(operands) == 4:
                    for i in (0, 2):
                        path.add(*_apply(ctm, float(operands[i]), float(operands[i + 1])))
                elif op == "re" and len(operands) == 4:
                    x, y, w, h = (float(v) for v in operands)
                    for cx, cy in ((x, y), (x + w, y), (x, y + h), (x + w, y + h)):
                        path.add(*_apply(ctm, cx, cy))
                elif op in _PAINT:
                    paint(path.v)
                    path = _Box()
                elif op == "n":
                    path = _Box()
                elif op == "Do" and operands and xobjects is not None:
                    found: list = []
                    _images_in(xobjects, str(operands[0]), 0, found)
                    for mcid in active():
                        imgs.setdefault(mcid, []).extend(found)
                    unit = _Box()
                    try:
                        xo = xobjects[str(operands[0])]
                        bb = xo.get("/BBox") if str(xo.get("/Subtype", "")) == "/Form" else None
                        corners = (
                            [(float(bb[0]), float(bb[1])), (float(bb[2]), float(bb[3]))]
                            if bb is not None
                            else [(0.0, 0.0), (1.0, 1.0)]
                        )
                        fm = tuple(float(v) for v in xo.get("/Matrix", [1, 0, 0, 1, 0, 0]))
                        for cx, cy in (
                            (corners[0][0], corners[0][1]),
                            (corners[1][0], corners[0][1]),
                            (corners[0][0], corners[1][1]),
                            (corners[1][0], corners[1][1]),
                        ):
                            unit.add(*_apply(ctm, *_apply(fm, cx, cy)))
                    except Exception:  # noqa: BLE001
                        unit = _Box()
                    paint(unit.v)
        self._by_page[page_no] = (imgs, {m: b.v for m, b in boxes.items() if b.v})
        return self._by_page[page_no]

    def _page_images(self, page_no: int) -> dict[int, list]:
        return self._scan(page_no)[0]

    def drawn_box(self, fig_id: str, page_no: int | None) -> list[float] | None:
        """[x0, y0, x1, y1] in page space where the figure's drawing commands put ink, or None if it draws nothing we can place."""
        if not page_no:
            return None
        with self._lock:
            el = find_element(self._pdf, fig_id)
            if not isinstance(el, pikepdf.Dictionary):
                return None
            _imgs, boxes = self._scan(page_no)
            union = _Box()
            for mcid in _mcids(el):
                if mcid in boxes:
                    union.merge(boxes[mcid])
            return union.v

    def too_small(self, fig_id: str, page_no: int | None) -> bool:
        """True when the figure is drawn but is only a few points across: a rule, a dot, a decoration."""
        box = self.drawn_box(fig_id, page_no)
        return box is not None and min(box[2] - box[0], box[3] - box[1]) < MIN_FIGURE_PT

    def rendering(
        self, fig_id: str, page_no: int | None, *, max_bytes: int
    ) -> tuple[str, bytes] | None:
        """A picture of a vector figure: the page rendered and the figure's area cropped out. None when it cannot be placed."""
        box = self.drawn_box(fig_id, page_no)
        if box is None or not page_no:
            return None
        with self._lock:
            try:
                page = self._render_page(page_no)
                if page is None:
                    return None
                img, (left, top), scale = page
                x0 = (box[0] - PAD_PT - left) * scale
                x1 = (box[2] + PAD_PT - left) * scale
                y0 = (top - (box[3] + PAD_PT)) * scale
                y1 = (top - (box[1] - PAD_PT)) * scale
                crop = img.crop(
                    (
                        max(0, int(x0)),
                        max(0, int(y0)),
                        min(img.width, int(x1) + 1),
                        min(img.height, int(y1) + 1),
                    )
                )
                if crop.width < 4 or crop.height < 4:
                    return None
            except Exception:  # noqa: BLE001  (pdfium could not draw this page)
                return None
        return _shrink_and_encode(crop, max_bytes)

    def _render_page(self, page_no: int):
        """(image, (page left, page top), pixels per point) of one page, rendered once and kept until another page is asked for."""
        if self._rendered and self._rendered[0] == page_no:
            return self._rendered[1]
        out = None
        try:
            import pypdfium2 as pdfium  # noqa: PLC0415

            if self._pdfium is None:
                self._pdfium = pdfium.PdfDocument(self._data)
            page = self._pdfium[page_no - 1]
            if (
                page.get_rotation() == 0
            ):  # a rotated page needs another mapping: those figures use the words instead
                left, bottom, right, top = page.get_cropbox()
                w, h = right - left, top - bottom
                scale = min(RENDER_SCALE, (MAX_RENDER_PIXELS / max(w * h, 1)) ** 0.5)
                if w > 0 and h > 0 and scale > 0.2:
                    out = (page.render(scale=scale).to_pil().convert("RGB"), (left, top), scale)
            page.close()
        except Exception:  # noqa: BLE001
            out = None
        self._rendered = (page_no, out)
        return out

    def page_text(self, page_no: int | None, limit: int = 600) -> str:
        """The readable text of one page (tagged text, in marked-content order), cut at `limit` characters. Best effort."""
        from .pdf_text import mcid_text  # noqa: PLC0415

        if not page_no or not 1 <= page_no <= len(self._pdf.pages):
            return ""
        with self._lock:
            if page_no not in self._text:
                self._text[page_no] = ""
                with contextlib.suppress(Exception):
                    by_id = mcid_text(self._pdf, self._pdf.pages[page_no - 1], set(range(4000)))
                    self._text[page_no] = " ".join(
                        " ".join(by_id[k].split()) for k in sorted(by_id) if by_id[k].strip()
                    )
            return self._text[page_no][:limit]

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
    return _shrink_and_encode(pil, max_bytes)


def _shrink_and_encode(pil, max_bytes: int) -> tuple[str, bytes] | None:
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
