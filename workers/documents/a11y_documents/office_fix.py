"""Apply a guided-fix plan to a Word or PowerPoint file (ADR 0026). The original is never touched: this returns new bytes.

Only changes that do not alter what a sighted reader sees, or that Office users expect to be made, are made:

* **Both:** document title, language, a description for a picture or chart, a header row on a table.
* **Word:** the level of a heading (the paragraph is given the Heading N style; its look then follows that style).
* **PowerPoint:** a title for a slide that has none. It is added as a real title placeholder placed just above the slide, so
  it is read first by a screen reader and the slide looks exactly as before (Microsoft's own accessibility guidance).

Every element is found again with the same enumeration the structure reader used (`office_structure`), and a plan that points
at something the file no longer has is refused, never guessed at. lxml keeps the XML prefixes (`w:`, `a:`, `mc:`...) exactly as
they were; rewriting a file with a library that renames prefixes can leave Office reporting the file as damaged."""

from __future__ import annotations

import io
import re
import zipfile

from a11y_core.doc_fix import FixPlan
from lxml import etree

from .office_structure import (
    PIC_NS,
    read_xml,
    slide_pictures,
    slide_tables,
    slide_title_shape,
    slide_trees,
    word_heading_paragraphs,
    word_images,
    word_tables,
)
from .ooxml import NS, local, open_zip, q
from .pdf_fix import FixError

CORE = "docProps/core.xml"
CONTENT_TYPES = "[Content_Types].xml"
ROOT_RELS = "_rels/.rels"
CORE_CT = "application/vnd.openxmlformats-package.core-properties+xml"
CORE_REL = "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
CP_NS = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
DCTERMS_NS = "http://purl.org/dc/terms/"
XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"
_STALE = FixError(
    "stale_plan", "Something you changed is no longer in the file. Open the fix page again."
)
# Heading look when a file has no such style yet: bold, sized by level (half-points).
_HEADING_HALF_POINTS = {1: 32, 2: 26, 3: 24, 4: 22, 5: 22, 6: 22}
_SLIDE_TITLE_OFFSET_EMU = 685800  # the added title sits this far above the top edge of the slide


class Package:
    """The parts of an Office file, with the ones we change held as parsed XML until it is written out."""

    def __init__(self, data: bytes) -> None:
        self.zf = open_zip(data)
        self._xml: dict[str, etree._Element] = {}
        self._new: dict[str, bytes] = {}

    def xml(self, name: str, *, required: bool = False) -> etree._Element | None:
        if name not in self._xml:
            root = read_xml(self.zf, name, required=required)
            if root is None:
                return None
            self._xml[name] = root
        return self._xml[name]

    def add_xml(self, name: str, root: etree._Element) -> None:
        self._xml[name] = root

    def to_bytes(self) -> bytes:
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
            seen = set()
            for info in self.zf.infolist():
                seen.add(info.filename)
                if info.is_dir():
                    continue
                if info.filename in self._xml:
                    blob = _serialise(self._xml[info.filename])
                else:
                    blob = self.zf.read(info)
                zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                zi.compress_type = zipfile.ZIP_DEFLATED
                zi.external_attr = info.external_attr
                zout.writestr(zi, blob)
            for name, root in self._xml.items():
                if name not in seen:
                    zi = zipfile.ZipInfo(name, date_time=(2024, 1, 1, 0, 0, 0))
                    zi.compress_type = zipfile.ZIP_DEFLATED
                    zout.writestr(zi, _serialise(root))
        return out.getvalue()


def _serialise(root: etree._Element) -> bytes:
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def _sub(parent: etree._Element, tag: str, **attrs: str) -> etree._Element:
    el = etree.SubElement(parent, tag)
    for k, v in attrs.items():
        el.set(k, v)
    return el


# --- document properties (both) -------------------------------------------------------------------------------


def set_title(pkg: Package, title: str) -> None:
    core = pkg.xml(CORE)
    if core is None:
        core = etree.Element(
            f"{{{CP_NS}}}coreProperties",
            nsmap={"cp": CP_NS, "dc": NS["dc"], "dcterms": DCTERMS_NS, "xsi": XSI_NS},
        )
        pkg.add_xml(CORE, core)
        ct = pkg.xml(CONTENT_TYPES, required=True)
        if not any(
            o.get("PartName") == "/docProps/core.xml" for o in ct.findall(f"{{{CT_NS}}}Override")
        ):
            _sub(ct, f"{{{CT_NS}}}Override", PartName="/docProps/core.xml", ContentType=CORE_CT)
        rels = pkg.xml(ROOT_RELS, required=True)
        if not any(r.get("Type") == CORE_REL for r in rels):
            used = {r.get("Id") for r in rels}
            n = 1
            while f"rId{n}" in used:
                n += 1
            _sub(
                rels,
                f"{{{NS['rel']}}}Relationship",
                Id=f"rId{n}",
                Type=CORE_REL,
                Target="docProps/core.xml",
            )
    t = core.find(q("dc", "title"))
    if t is None:
        t = etree.SubElement(core, q("dc", "title"))
    t.text = title


# --- Word -----------------------------------------------------------------------------------------------------


def _w_lang_element(rpr: etree._Element) -> etree._Element:
    lang = rpr.find(q("w", "lang"))
    if lang is None:
        lang = etree.SubElement(rpr, q("w", "lang"))
    return lang


def word_set_language(pkg: Package, language: str) -> None:
    styles = pkg.xml("word/styles.xml")
    if styles is None:
        raise FixError(
            "unsupported",
            "This Word file has no styles part, so its language cannot be set here. Set it in Word: Review, Language.",
        )
    dd = styles.find(q("w", "docDefaults"))
    if dd is None:
        dd = etree.Element(q("w", "docDefaults"))
        styles.insert(0, dd)
    rpd = dd.find(q("w", "rPrDefault"))
    if rpd is None:
        rpd = etree.Element(q("w", "rPrDefault"))
        dd.insert(0, rpd)
    rpr = rpd.find(q("w", "rPr"))
    if rpr is None:
        rpr = etree.SubElement(rpd, q("w", "rPr"))
    lang = _w_lang_element(rpr)
    lang.set(q("w", "val"), language)
    # Word marks "no language" with x-none on the other scripts too; leave bidi/eastAsia alone unless they say that.
    for attr in ("eastAsia", "bidi"):
        if (lang.get(q("w", attr)) or "").lower() in ("x-none", "none"):
            lang.set(q("w", attr), language)
    # Any run-level "x-none" in the styles would still win for that style: clear them so the language is not contradicted.
    for el in styles.iter(q("w", "lang")):
        if el is not lang and (el.get(q("w", "val")) or "").lower() in ("x-none", "none"):
            el.set(q("w", "val"), language)


def _heading_style_id(styles: etree._Element, level: int) -> str:
    name = f"heading {level}"
    for st in styles.findall(q("w", "style")):
        nm = st.find(q("w", "name"))
        if nm is not None and (nm.get(q("w", "val")) or "").lower() == name:
            return st.get(q("w", "styleId")) or f"Heading{level}"
    sid = f"Heading{level}"
    taken = {s.get(q("w", "styleId")) for s in styles.findall(q("w", "style"))}
    while sid in taken:
        sid += "x"
    st = etree.SubElement(styles, q("w", "style"))
    st.set(q("w", "type"), "paragraph")
    st.set(q("w", "styleId"), sid)
    _sub(st, q("w", "name"), **{q("w", "val"): name})
    _sub(st, q("w", "basedOn"), **{q("w", "val"): "Normal"})
    _sub(st, q("w", "next"), **{q("w", "val"): "Normal"})
    _sub(st, q("w", "uiPriority"), **{q("w", "val"): "9"})
    _sub(st, q("w", "qFormat"))
    ppr = _sub(st, q("w", "pPr"))
    _sub(ppr, q("w", "keepNext"))
    _sub(ppr, q("w", "spacing"), **{q("w", "before"): "240", q("w", "after"): "60"})
    _sub(ppr, q("w", "outlineLvl"), **{q("w", "val"): str(level - 1)})
    rpr = _sub(st, q("w", "rPr"))
    _sub(rpr, q("w", "b"))
    _sub(rpr, q("w", "sz"), **{q("w", "val"): str(_HEADING_HALF_POINTS[level])})
    return sid


def word_apply(pkg: Package, plan: FixPlan) -> None:
    doc = pkg.xml("word/document.xml", required=True)
    if plan.language:
        word_set_language(pkg, plan.language)
    images = word_images(doc)
    for fid, alt in plan.alt.items():
        n = _num(fid, "img")
        if n is None or n > len(images):
            raise _STALE
        dp = images[n - 1]
        dp.set("descr", alt)
        for pic in dp.getparent().iter(f"{{{PIC_NS}}}cNvPr"):
            pic.set("descr", alt)
    if plan.heading_levels:
        styles = pkg.xml("word/styles.xml")
        if styles is None:
            raise FixError(
                "unsupported",
                "This Word file has no styles part, so headings cannot be changed here.",
            )
        heads = {n: p for n, p, _lvl in word_heading_paragraphs(doc, styles)}
        for hid, level in plan.heading_levels.items():
            n = _num(hid, "p")
            if n is None or n not in heads:
                raise _STALE
            p = heads[n]
            ppr = p.find(q("w", "pPr"))
            if ppr is None:
                ppr = etree.Element(q("w", "pPr"))
                p.insert(0, ppr)
            ps = ppr.find(q("w", "pStyle"))
            if ps is None:
                ps = etree.Element(q("w", "pStyle"))
                ppr.insert(0, ps)
            ps.set(q("w", "val"), _heading_style_id(styles, level))
            for ol in ppr.findall(q("w", "outlineLvl")):  # the style now decides the level
                ppr.remove(ol)
    if plan.table_headers:
        tables = word_tables(doc)
        for tid in plan.table_headers:
            n = _num(tid, "tbl")
            if n is None or n > len(tables):
                raise _STALE
            rows = tables[n - 1].findall(q("w", "tr"))
            if not rows:
                raise _STALE
            row = rows[0]
            trpr = row.find(q("w", "trPr"))
            if trpr is None:
                trpr = etree.Element(q("w", "trPr"))
                at = 1 if row.find(q("w", "tblPrEx")) is not None else 0
                row.insert(at, trpr)
            if trpr.find(q("w", "tblHeader")) is None:
                etree.SubElement(trpr, q("w", "tblHeader"))
            look = tables[n - 1].find(f"{q('w', 'tblPr')}/{q('w', 'tblLook')}")
            if look is not None:
                look.set(q("w", "firstRow"), "1")
    if plan.title:
        set_title(pkg, plan.title)


# --- PowerPoint -----------------------------------------------------------------------------------------------


def pptx_set_language(pkg: Package, language: str, slides) -> None:
    pres = pkg.xml("ppt/presentation.xml", required=True)
    dts = pres.find(q("p", "defaultTextStyle"))
    if dts is None:
        dts = etree.Element(q("p", "defaultTextStyle"))
        defppr = _sub(dts, q("a", "defPPr"))
        _sub(defppr, q("a", "defRPr"), lang=language)
        after = next(
            (c for c in pres if local(c) in ("modifyVerifier", "extLst")),
            None,
        )
        if after is None:
            pres.append(dts)
        else:
            after.addprevious(dts)
    else:
        for d in dts.iter(q("a", "defRPr")):
            if not d.get("lang") or d.get("lang").lower() in ("x-none", "none"):
                d.set("lang", language)
        if dts.find(f".//{q('a', 'defRPr')}") is None:
            defppr = dts.find(q("a", "defPPr"))
            if defppr is None:
                defppr = etree.Element(q("a", "defPPr"))
                dts.insert(0, defppr)
            _sub(defppr, q("a", "defRPr"), lang=language)
    for _n, _part, root in slides:
        for run in root.iter(q("a", "r")):
            rpr = run.find(q("a", "rPr"))
            if rpr is None:
                rpr = etree.Element(q("a", "rPr"))
                run.insert(0, rpr)
            if not rpr.get("lang") or rpr.get("lang").lower() in ("x-none", "none"):
                rpr.set("lang", language)
        for e in root.iter(q("a", "endParaRPr")):
            if not e.get("lang") or e.get("lang").lower() in ("x-none", "none"):
                e.set("lang", language)


def _max_shape_id(root: etree._Element) -> int:
    ids = [int(c.get("id")) for c in root.iter(q("p", "cNvPr")) if (c.get("id") or "").isdigit()]
    return max(ids, default=1)


def _add_slide_title(slide: etree._Element, text: str, language: str | None) -> None:
    tree = slide.find(f"{q('p', 'cSld')}/{q('p', 'spTree')}")
    if tree is None:
        raise _STALE
    shape, existing = slide_title_shape(tree)
    if existing:
        raise FixError("stale_plan", "A slide you titled already has a title now.")
    sp = etree.Element(q("p", "sp"))
    nv = _sub(sp, q("p", "nvSpPr"))
    _sub(
        nv,
        q("p", "cNvPr"),
        id=str(_max_shape_id(slide) + 1),
        name="Title (added for accessibility)",
    )
    cnv = _sub(nv, q("p", "cNvSpPr"))
    _sub(cnv, q("a", "spLocks"), noGrp="1")
    nvpr = _sub(nv, q("p", "nvPr"))
    _sub(nvpr, q("p", "ph"), type="title")
    sppr = _sub(sp, q("p", "spPr"))
    xfrm = _sub(sppr, q("a", "xfrm"))
    _sub(xfrm, q("a", "off"), x="0", y=str(-_SLIDE_TITLE_OFFSET_EMU))
    _sub(xfrm, q("a", "ext"), cx="9144000", cy=str(_SLIDE_TITLE_OFFSET_EMU // 2))
    body = _sub(sp, q("p", "txBody"))
    _sub(body, q("a", "bodyPr"))
    _sub(body, q("a", "lstStyle"))
    para = _sub(body, q("a", "p"))
    run = _sub(para, q("a", "r"))
    rpr = _sub(run, q("a", "rPr"))
    if language:
        rpr.set("lang", language)
    t = _sub(run, q("a", "t"))
    t.text = text
    if (
        shape is not None
    ):  # an empty title placeholder is already there: fill it instead of adding a second
        txb = shape.find(q("p", "txBody"))
        if txb is None:
            txb = _sub(shape, q("p", "txBody"))
            _sub(txb, q("a", "bodyPr"))
            _sub(txb, q("a", "lstStyle"))
        for old in txb.findall(q("a", "p")):
            txb.remove(old)
        txb.append(para)
        return
    # first in the reading order (right after the shape tree's own properties)
    pos = 0
    for i, c in enumerate(tree):
        if local(c) in ("nvGrpSpPr", "grpSpPr"):
            pos = i + 1
    tree.insert(pos, sp)


def pptx_apply(pkg: Package, plan: FixPlan) -> None:
    _pres, slides = slide_trees(pkg.zf)
    # slide_trees read fresh trees; use the package's tracked copies so that every edit is written back
    tracked = [(n, part, pkg.xml(part, required=True)) for n, part, _root in slides]
    by_number = {n: root for n, _p, root in tracked}
    if plan.language:
        pptx_set_language(pkg, plan.language, tracked)
    pics: list[etree._Element] = []
    tables: list[etree._Element] = []
    for _n, _p, root in tracked:
        pics += [el for el in slide_pictures(root)]
        tables += slide_tables(root)
    for fid, alt in plan.alt.items():
        n = _num(fid, "img")
        if n is None or n > len(pics):
            raise _STALE
        pics[n - 1].set("descr", alt)
    for tid in plan.table_headers:
        n = _num(tid, "tbl")
        if n is None or n > len(tables):
            raise _STALE
        tbl = tables[n - 1]
        pr = tbl.find(q("a", "tblPr"))
        if pr is None:
            pr = etree.Element(q("a", "tblPr"))
            tbl.insert(0, pr)
        pr.set("firstRow", "1")
    for sid, text in plan.slide_titles.items():
        n = _num(sid, "sl")
        if n is None or n not in by_number:
            raise _STALE
        _add_slide_title(by_number[n], text, plan.language)
    if plan.title:
        set_title(pkg, plan.title)


def _num(fid: str, prefix: str) -> int | None:
    m = re.fullmatch(rf"{prefix}:(\d{{1,6}})", fid)
    return int(m.group(1)) if m and int(m.group(1)) >= 1 else None


def apply_office_plan(data: bytes, kind: str, plan: FixPlan) -> bytes:
    if kind not in ("docx", "pptx"):
        raise FixError("unsupported_kind", "That kind of file cannot be fixed here.")
    from .pdf_audit import AuditError  # noqa: PLC0415

    try:
        pkg = Package(data)
        if kind == "docx":
            word_apply(pkg, plan)
        else:
            pptx_apply(pkg, plan)
        out = pkg.to_bytes()
        zipfile.ZipFile(io.BytesIO(out)).testzip()  # the result must open again
    except AuditError as e:
        raise FixError("corrupt", e.message) from None
    except (zipfile.BadZipFile, etree.XMLSyntaxError):
        raise FixError("corrupt", "That file could not be rewritten safely.") from None
    return out
