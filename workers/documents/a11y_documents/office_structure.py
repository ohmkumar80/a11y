"""What can be changed in a Word or PowerPoint file, and the one place that says which element an id points at (ADR 0026).

The fix page lists these things; the plan names them by id; the fix engine finds them again by the SAME enumeration here.
Because both sides count the same way, an id cannot silently point at a different image after the file changes: the worker also
re-checks every id against the real file and refuses a plan that no longer fits.

Ids: ``img:N`` an image or chart (Nth in document / slide order), ``p:N`` a heading paragraph (Nth paragraph of the body),
``tbl:N`` a table, ``sl:N`` a slide (its number in the presentation).

Parsing uses lxml with entities, DTDs and network access off. The upload pipeline already refused archives with entity
declarations; this module refuses them again, because it is the one that writes."""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field

from lxml import etree

from .docx_audit import _heading_levels, _language
from .docx_audit import _text as w_text
from .ooxml import MAX_PART_BYTES, alt_problem, local, open_zip, q, relationships, snippet
from .pdf_audit import AuditError
from .pptx_audit import TITLE_TYPES, _slide_parts
from .pptx_audit import _t as a_text

PIC_NS = "http://schemas.openxmlformats.org/drawingml/2006/picture"
CONTEXT_CHARS = 240
MAX_ITEMS = 2000  # a file with more images/tables/headings than this lists the first ones only

_PARSER_ARGS = {
    "resolve_entities": False,
    "no_network": True,
    "load_dtd": False,
    "dtd_validation": False,
    "huge_tree": False,
    "remove_blank_text": False,
}


def parse(data: bytes) -> etree._Element:
    if b"<!DOCTYPE" in data[:2048].upper() or b"<!ENTITY" in data.upper():
        raise AuditError(
            "corrupt", "That file contains content we do not accept.", customer_fault=True
        )
    try:
        return etree.fromstring(data, etree.XMLParser(**_PARSER_ARGS))  # noqa: S320  (entities, DTDs and network are off)
    except etree.XMLSyntaxError:
        raise AuditError(
            "corrupt",
            "That file contains damaged content and cannot be read.",
            customer_fault=True,
        ) from None


def read_xml(zf: zipfile.ZipFile, name: str, *, required: bool = False) -> etree._Element | None:
    try:
        info = zf.getinfo(name)
    except KeyError:
        if required:
            raise AuditError(
                "corrupt",
                "That file is missing a part Office needs, so it cannot be read.",
                customer_fault=True,
            ) from None
        return None
    if info.file_size > MAX_PART_BYTES:
        raise AuditError("corrupt", "That file has a part too large to read.", customer_fault=True)
    try:
        with zf.open(info) as f:
            return parse(f.read(MAX_PART_BYTES + 1))
    except (zipfile.BadZipFile, RuntimeError, ValueError):
        raise AuditError(
            "corrupt", "That file contains damaged content.", customer_fault=True
        ) from None


def elements(root: etree._Element, tag: str):
    """Every element with this tag, in document order (comments and processing instructions never appear)."""
    return root.iter(tag)


def decorative(el: etree._Element) -> bool:
    for d in el.iter(etree.Element):
        if local(d) == "decorative" and d.get("val") in ("1", "true"):
            return True
    return False


def core_title(zf: zipfile.ZipFile) -> str:
    core = read_xml(zf, "docProps/core.xml")
    if core is None:
        return ""
    t = core.find(q("dc", "title"))
    return (t.text or "").strip() if t is not None else ""


@dataclass
class OfficeStructure:
    kind: str
    title: str = ""
    language: str | None = None
    figures: list[dict] = field(default_factory=list)
    headings: list[dict] = field(default_factory=list)
    tables: list[dict] = field(default_factory=list)
    slides: list[dict] = field(default_factory=list)
    truncated: bool = False

    def as_dict(self) -> dict:
        return {
            "kind": self.kind,
            "has_structure": True,  # Word and PowerPoint always have the structure we edit
            "title": self.title,
            "language": self.language,
            "figures": self.figures,
            "headings": self.headings,
            "tables": self.tables,
            "slides": self.slides,
            "truncated": self.truncated,
        }


# --- Word -----------------------------------------------------------------------------------------------------


def _para_of(el: etree._Element):
    for a in el.iterancestors(q("w", "p")):
        return a
    return None


def _nearby_text(p) -> str:
    """The words around an image: its own paragraph, else the nearest text before it and after it (a caption usually follows)."""
    if p is None:
        return ""
    own = w_text(p).strip()
    if own:
        return snippet(own, CONTEXT_CHARS)

    def near(step) -> str:
        sib = step(p)
        for _ in range(3):
            if sib is None:
                return ""
            if local(sib) == "p" and (t := w_text(sib).strip()):
                return snippet(t, CONTEXT_CHARS // 2)
            sib = step(sib)
        return ""

    before, after = near(lambda e: e.getprevious()), near(lambda e: e.getnext())
    return " ".join(
        x
        for x in (
            f"Before the image: {before}." if before else "",
            f"After the image: {after}." if after else "",
        )
        if x
    )


def word_images(doc: etree._Element) -> list[etree._Element]:
    """The Word 'document properties' element of every picture, chart and shape drawing, in document order."""
    return list(elements(doc, q("wp", "docPr")))[:MAX_ITEMS]


def word_heading_paragraphs(doc, styles) -> list[tuple[int, etree._Element, int]]:
    """(paragraph number, paragraph, level) for each paragraph that is a heading and has text. The paragraph number counts every
    paragraph in the document, so it is stable for an unchanged file."""
    levels = _heading_levels(styles)
    out = []
    for n, p in enumerate(elements(doc, q("w", "p")), 1):
        text = w_text(p).strip()
        if not text:
            continue
        ppr = p.find(q("w", "pPr"))
        level = None
        if ppr is not None:
            ps = ppr.find(q("w", "pStyle"))
            if ps is not None:
                level = levels.get(ps.get(q("w", "val"), ""))
            ol = ppr.find(q("w", "outlineLvl"))
            if level is None and ol is not None and (ol.get(q("w", "val")) or "9").isdigit():
                v = int(ol.get(q("w", "val")))
                if v < 9:
                    level = v + 1
        if level:
            out.append((n, p, level))
        if len(out) >= MAX_ITEMS:
            break
    return out


def word_tables(doc) -> list[etree._Element]:
    return list(elements(doc, q("w", "tbl")))[:MAX_ITEMS]


def word_table_has_header(tbl) -> bool:
    rows = tbl.findall(q("w", "tr"))
    return bool(rows) and rows[0].find(f"{q('w', 'trPr')}/{q('w', 'tblHeader')}") is not None


def inspect_docx(zf: zipfile.ZipFile) -> OfficeStructure:
    doc = read_xml(zf, "word/document.xml", required=True)
    styles = read_xml(zf, "word/styles.xml")
    st = OfficeStructure("docx", title=core_title(zf), language=_language(styles, doc))
    for n, dp in enumerate(word_images(doc), 1):
        if decorative(dp):
            continue
        descr = dp.get("descr") or dp.get("title") or ""
        st.figures.append(
            {
                "id": f"img:{n}",
                "kind": "image",
                "where": f"Image {n}",
                "page": None,
                "alt": " ".join(descr.split()),
                "state": alt_problem(dp.get("descr"), dp.get("title")) or "ok",
                "context": _nearby_text(_para_of(dp)),
                "editable": True,
            }
        )
    for n, p, level in word_heading_paragraphs(doc, styles):
        st.headings.append(
            {
                "id": f"p:{n}",
                "level": level,
                "text": snippet(w_text(p), 100),
                "page": None,
                "editable": level <= 6,
            }
        )
    for n, tbl in enumerate(word_tables(doc), 1):
        rows = tbl.findall(q("w", "tr"))
        has_header = word_table_has_header(tbl)
        st.tables.append(
            {
                "id": f"tbl:{n}",
                "where": f"Table {n}, starting “{snippet(w_text(rows[0]), 40)}”"
                if rows
                else f"Table {n}",
                "page": None,
                "has_header": has_header,
                "rows": len(rows),
                "editable": len(rows) >= 2 and not has_header,
            }
        )
    return st


# --- PowerPoint -------------------------------------------------------------------------------------------


def slide_text(tree) -> str:
    """The words on a slide, one paragraph after another, for a person to recognise the slide and for a model to read."""
    paras = (a_text(p).strip() for p in tree.iter(q("a", "p")))
    return " ".join(t for t in paras if t)


def slide_title_shape(tree):
    """(shape, text) of the slide's title placeholder, or (None, '')."""
    for c in tree:
        if local(c) != "sp":
            continue
        ph = c.find(f"{q('p', 'nvSpPr')}/{q('p', 'nvPr')}/{q('p', 'ph')}")
        if ph is not None and ph.get("type") in TITLE_TYPES:
            return c, a_text(c).strip()
    return None, ""


def slide_trees(
    zf: zipfile.ZipFile,
) -> tuple[etree._Element, list[tuple[int, str, etree._Element]]]:
    """(presentation root, [(slide number, part name, slide root)]) in presentation order."""
    pres = read_xml(zf, "ppt/presentation.xml", required=True)
    # _slide_parts reads relationships with the audit's safe reader and only needs .iter on the presentation
    parts = _slide_parts(zf, pres)
    out = []
    for n, part in enumerate(parts, 1):
        root = read_xml(zf, part)
        if root is not None:
            out.append((n, part, root))
    return pres, out


def slide_pictures(root) -> list[etree._Element]:
    """The non-visual properties element (carrying the alternative text) of each picture and chart on a slide."""
    out = []
    for pic in elements(root, q("p", "pic")):
        c = pic.find(f"{q('p', 'nvPicPr')}/{q('p', 'cNvPr')}")
        if c is not None:
            out.append(c)
    for gf in elements(root, q("p", "graphicFrame")):
        data_el = gf.find(f"{q('a', 'graphic')}/{q('a', 'graphicData')}")
        uri = (data_el.get("uri") if data_el is not None else "") or ""
        if (
            data_el is not None
            and data_el.find(q("a", "tbl")) is None
            and ("chart" in uri or "diagram" in uri)
        ):
            c = gf.find(f"{q('p', 'nvGraphicFramePr')}/{q('p', 'cNvPr')}")
            if c is not None:
                out.append(c)
    return out


def slide_tables(root) -> list[etree._Element]:
    return list(elements(root, q("a", "tbl")))


def inspect_pptx(zf: zipfile.ZipFile) -> OfficeStructure:
    pres, slides = slide_trees(zf)
    lang = None
    for d in elements(pres, q("a", "defRPr")):
        if d.get("lang"):
            lang = d.get("lang")
            break
    st = OfficeStructure("pptx", title=core_title(zf))
    img = tbl_n = 0
    for n, _part, root in slides:
        tree = root.find(f"{q('p', 'cSld')}/{q('p', 'spTree')}")
        if tree is None:
            continue
        shape, title_text = slide_title_shape(tree)
        slide_text_ = snippet(slide_text(tree), CONTEXT_CHARS)
        st.slides.append(
            {
                "id": f"sl:{n}",
                "number": n,
                "title": title_text,
                "text": slide_text_,
                "editable": not title_text,
            }
        )
        for el in slide_pictures(root):
            img += 1
            if img > MAX_ITEMS:
                st.truncated = True
                break
            is_chart = local(el.getparent().getparent()) == "graphicFrame"
            if decorative(el):
                continue
            st.figures.append(
                {
                    "id": f"img:{img}",
                    "kind": "chart" if is_chart else "image",
                    "where": f"Slide {n}: {el.get('name') or ('a chart' if is_chart else 'a picture')}",
                    "page": n,
                    "alt": " ".join((el.get("descr") or el.get("title") or "").split()),
                    "state": alt_problem(el.get("descr"), el.get("title")) or "ok",
                    "context": (f"Slide title: {title_text}. " if title_text else "") + slide_text_,
                    "editable": True,
                }
            )
        for t in slide_tables(root):
            tbl_n += 1
            rows = t.findall(q("a", "tr"))
            pr = t.find(q("a", "tblPr"))
            has_header = pr is not None and pr.get("firstRow") in ("1", "true")
            st.tables.append(
                {
                    "id": f"tbl:{tbl_n}",
                    "where": f"Slide {n}: a table starting “{snippet(a_text(rows[0]), 40)}”"
                    if rows
                    else f"Slide {n}: a table",
                    "page": n,
                    "has_header": has_header,
                    "rows": len(rows),
                    "editable": len(rows) >= 2 and not has_header,
                }
            )
        if lang is None:
            for r in elements(root, q("a", "rPr")):
                if r.get("lang"):
                    lang = r.get("lang")
                    break
    st.language = lang
    return st


def inspect_office(data: bytes, kind: str) -> OfficeStructure:
    zf = open_zip(data)
    if kind == "docx":
        return inspect_docx(zf)
    if kind == "pptx":
        return inspect_pptx(zf)
    raise AuditError("unsupported_kind", "That kind of file cannot be read.", customer_fault=True)


# --- the picture itself, for a model that can see ---------------------------------------------------------

_MEDIA = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
}


def _target_part(base_part: str, target: str) -> str:
    if target.startswith("/"):
        return target.lstrip("/")
    folder = base_part.rpartition("/")[0]
    parts = [p for p in f"{folder}/{target}".split("/") if p]
    out: list[str] = []
    for p in parts:
        if p == "..":
            if out:
                out.pop()
        elif p != ".":
            out.append(p)
    return "/".join(out)


def image_for_model(
    zf: zipfile.ZipFile, kind: str, fig_id: str, *, max_bytes: int
) -> tuple[str, bytes] | None:
    """(media type, bytes) of the picture behind an `img:N` id when a model can be shown it (PNG, JPEG, GIF or WebP, small
    enough). None for charts, drawings and formats a model cannot read (EMF, WMF, TIFF, SVG)."""
    m = re.fullmatch(r"img:(\d{1,6})", fig_id)
    if not m:
        return None
    want = int(m.group(1))
    if kind == "docx":
        doc = read_xml(zf, "word/document.xml", required=True)
        imgs = word_images(doc)
        if want > len(imgs):
            return None
        dp = imgs[want - 1]
        blip = None
        for b in dp.getparent().iter(f"{{{NS_A}}}blip"):
            blip = b
            break
        part, rels = "word/document.xml", relationships(zf, "word/document.xml")
    elif kind == "pptx":
        pres, slides = slide_trees(zf)
        k = 0
        blip, part, rels = None, "", {}
        for _n, spart, root in slides:
            for el in slide_pictures(root):
                k += 1
                if k == want:
                    pic = el.getparent().getparent()  # cNvPr -> nvPicPr -> pic
                    blip = next(pic.iter(f"{{{NS_A}}}blip"), None) if local(pic) == "pic" else None
                    part, rels = spart, relationships(zf, spart)
                    break
            if k >= want:
                break
        if k < want:
            return None
    else:
        return None
    if blip is None:
        return None
    rid = blip.get(q("r", "embed"))
    target = rels.get(rid or "", ("", ""))[0]
    if not target:
        return None
    name = _target_part(part, target)
    media = _MEDIA.get("." + name.rsplit(".", 1)[-1].lower())
    try:
        info = zf.getinfo(name)
    except KeyError:
        return None
    if media is None or info.file_size > max_bytes:
        return None
    with zf.open(info) as f:
        return media, f.read(max_bytes + 1)[:max_bytes]


NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
