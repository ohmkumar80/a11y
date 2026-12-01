"""Accessibility checks for a Word (.docx) file, made by reading its XML (ADR 0025). Nothing is rendered or executed.

These are the checks Microsoft Word's own Accessibility Checker also makes, plus a few more (file-name alt text, hand-made
lists, blank-line spacing). They find patterns; they cannot judge whether the words are good, so anything that needs a person
says so."""

from __future__ import annotations

import math
import re

from a11y_core.config.definitions import OfficeChecks

from .ooxml import (
    Collector,
    alt_problem,
    build_result,
    doc_title,
    is_decorative,
    link_problem,
    local,
    open_zip,
    q,
    read_part,
    snippet,
)
from .pdf_audit import AuditResult

RULES_CHECKED = 12
_MANUAL_LIST = re.compile(r"^\s*([•·▪●○◦■□\-–—*]|\d{1,3}[.)])\s+\S")
_HEADING_NAME = re.compile(r"^heading (\d)$", re.I)
CAVEAT = (
    "Automated checks find only part of what makes a Word document accessible. They cannot judge whether alternative text is "
    "meaningful, whether the text is written plainly, or whether colours have enough contrast, so a person still needs to review "
    "the file. Word's own Accessibility Checker (Review tab) is a good second look."
)


def _heading_levels(styles) -> dict[str, int]:
    """{style id: heading level 1-9}, following 'based on' so a style built on Heading 2 counts as one."""
    if styles is None:
        return {}
    info: dict[str, tuple[str, str | None, int | None]] = {}
    for st in styles.findall(q("w", "style")):
        sid = st.get(q("w", "styleId"), "")
        name_el = st.find(q("w", "name"))
        name = name_el.get(q("w", "val"), "") if name_el is not None else ""
        based = st.find(q("w", "basedOn"))
        lvl_el = st.find(f"{q('w', 'pPr')}/{q('w', 'outlineLvl')}")
        info[sid] = (
            name,
            based.get(q("w", "val")) if based is not None else None,
            int(lvl_el.get(q("w", "val"), "9")) + 1 if lvl_el is not None else None,
        )
    out: dict[str, int] = {}
    for sid in info:
        cur, hops = sid, 0
        while cur in info and hops < 6:
            name, based, outline = info[cur]
            m = _HEADING_NAME.match(name)
            level = int(m.group(1)) if m else outline
            if level and 1 <= level <= 9:
                out[sid] = level
                break
            cur, hops = based or "", hops + 1
    return out


def _text(el) -> str:
    return "".join(t.text or "" for t in el.iter(q("w", "t")))


def audit_docx(data: bytes, cfg: OfficeChecks | None = None) -> AuditResult:
    cfg = cfg or OfficeChecks()
    zf = open_zip(data)
    doc = read_part(zf, "word/document.xml", required=True)
    styles = read_part(zf, "word/styles.xml")
    levels = _heading_levels(styles)
    body = doc.find(q("w", "body"))
    col = Collector()

    # --- the whole document, in order: headings, links, pictures, floating content -------------------------------------
    headings: list[tuple[int, str]] = []
    words = 0
    images = 0
    last_text = ""
    for p in doc.iter(q("w", "p")):
        text = _text(p)
        words += len(text.split())
        ppr = p.find(q("w", "pPr"))
        level = None
        if ppr is not None:
            ps = ppr.find(q("w", "pStyle"))
            if ps is not None:
                level = levels.get(ps.get(q("w", "val"), ""))
            ol = ppr.find(q("w", "outlineLvl"))
            if (
                level is None
                and ol is not None
                and ol.get(q("w", "val"), "9").isdigit()
                and int(ol.get(q("w", "val"))) < 9
            ):
                level = int(ol.get(q("w", "val"))) + 1
        if level and text.strip():
            headings.append((level, snippet(text)))
        for h in p.iter(q("w", "hyperlink")):
            ht = _text(h)
            if ht.strip() and link_problem(ht):
                col.add("docx:link-text", f"“{snippet(ht)}”")
        for dp in p.iter(q("wp", "docPr")):
            images += 1
            if is_decorative(dp):
                continue
            problem = alt_problem(dp.get("descr"), dp.get("title"))
            where = f"Image {images}" + (
                f" (near “{snippet(text or last_text)}”)" if (text or last_text) else ""
            )
            if problem == "missing":
                col.add("docx:image-no-alt", where)
            elif problem == "filename":
                col.add(
                    "docx:image-filename-alt",
                    f"{where}: “{snippet(dp.get('descr') or dp.get('title') or '')}”",
                )
        for _ in p.iter(q("wp", "anchor")):
            col.add(
                "docx:floating-content",
                f"A floating picture or shape (near “{snippet(text or last_text)}”)",
            )
        for tb in p.iter(q("w", "txbxContent")):
            col.add("docx:floating-content", f"A text box: “{snippet(_text(tb))}”")
        if text.strip():
            last_text = text

    # --- hand-made lists and blank-line spacing: only paragraphs directly in the body, in order -------------------------
    manual_run: list[str] = []
    blank_run = 0
    for child in list(body) if body is not None else []:
        if local(child) != "p":
            manual_run, blank_run = (
                _end_list(col, manual_run, cfg),
                _end_blank(col, blank_run, cfg, last=""),
            )
            continue
        text = _text(child)
        has_content = (
            bool(text.strip())
            or any(True for _ in child.iter(q("w", "drawing")))
            or any(br.get(q("w", "type")) for br in child.iter(q("w", "br")))
        )
        numbered = child.find(f"{q('w', 'pPr')}/{q('w', 'numPr')}") is not None
        if not text.strip() and not has_content:
            blank_run += 1
        else:
            blank_run = _end_blank(col, blank_run, cfg, last=text)
        if not numbered and _MANUAL_LIST.match(text):
            manual_run.append(snippet(text))
        else:
            manual_run = _end_list(col, manual_run, cfg)
    _end_list(col, manual_run, cfg)
    _end_blank(col, blank_run, cfg, last="")

    # --- headings ----------------------------------------------------------------------------------------------------------------------------
    if not headings and words >= cfg.long_document_words:
        col.add("docx:no-headings", f"{words} words and no heading styles")
    prev = 0
    for lvl, txt in headings:
        if prev and lvl > prev + 1:
            col.add("docx:heading-skip", f"“{txt}”: Heading {lvl} comes after Heading {prev}")
        prev = lvl

    # --- tables ---------------------------------------------------------------------------------------------------------------------------------
    tables = list(doc.iter(q("w", "tbl")))
    for i, tbl in enumerate(tables, 1):
        rows = tbl.findall(q("w", "tr"))
        if len(rows) >= 2 and rows[0].find(f"{q('w', 'trPr')}/{q('w', 'tblHeader')}") is None:
            col.add("docx:table-no-header", f"Table {i}, starting “{snippet(_text(rows[0]))}”")
        merged = (
            any(
                (g.get(q("w", "val"), "1").isdigit() and int(g.get(q("w", "val"), "1")) > 1)
                for g in tbl.iter(q("w", "gridSpan"))
            )
            or any(True for _ in tbl.iter(q("w", "vMerge")))
            or any(True for _ in tbl.iter(q("w", "hMerge")))
        )
        nested = any(True for t in tbl.iter(q("w", "tbl")) if t is not tbl)
        if merged or nested:
            col.add(
                "docx:table-merged",
                f"Table {i}" + (" (a table inside a table)" if nested else " (merged cells)"),
            )

    # --- the document's own properties ---------------------------------------------------------------------------------------------
    title = doc_title(zf)
    if not title:
        col.add("docx:no-title", "No title in the file's properties")
    language = _language(styles, doc)
    if language is None:
        col.add("docx:no-language", "No language is set for the text")

    app = read_part(zf, "docProps/app.xml")
    declared = 0
    if app is not None:
        el = app.find(q("ep", "Pages"))
        declared = int(el.text) if el is not None and (el.text or "").strip().isdigit() else 0
    estimate = max(1, declared, math.ceil(words / cfg.words_per_page))
    facts = {
        "pages": estimate,
        "pages_are_estimated": True,
        "title": bool(title),
        "language": language,
        "headings": len(headings),
        "images": images,
        "tables": len(tables),
        "words": words,
    }
    return build_result(
        col.findings(),
        standard="Word accessibility checks",
        rules_checked=RULES_CHECKED,
        facts=facts,
        caveat=CAVEAT,
    )


def _end_list(col: Collector, run: list[str], cfg: OfficeChecks) -> list[str]:
    if len(run) >= cfg.fake_list_min_lines:
        col.add("docx:fake-list", f"{len(run)} lines starting “{run[0]}”")
    return []


def _end_blank(col: Collector, n: int, cfg: OfficeChecks, *, last: str) -> int:
    if n >= cfg.empty_paragraph_run:
        col.add("docx:empty-paragraphs", f"{n} blank lines in a row")
    return 0


def _language(styles, doc) -> str | None:
    """The document's language, from its default style or from the text itself. 'x-none' means 'not set'."""
    candidates = []
    if styles is not None:
        for lang in styles.iter(q("w", "lang")):
            candidates.append(lang.get(q("w", "val")) or "")
            break
    candidates += [lang.get(q("w", "val")) or "" for lang in doc.iter(q("w", "lang"))][:50]
    for c in candidates:
        if c and c.lower() not in ("x-none", "none", "zxx"):
            return c
    return None


def estimate_pages(data: bytes, words_per_page: int = 400) -> tuple[int, int]:
    """(pages, pages Word itself recorded). The estimate comes from the words in the text, because the count Word stores in the
    file is only as fresh as its last save and is missing from files made by other tools. Used to size the quota, never to refuse."""
    zf = open_zip(data)
    doc = read_part(zf, "word/document.xml", required=True)
    words = sum(len(_text(p).split()) for p in doc.iter(q("w", "p")))
    app = read_part(zf, "docProps/app.xml")
    declared = 0
    if app is not None:
        el = app.find(q("ep", "Pages"))
        declared = int(el.text) if el is not None and (el.text or "").strip().isdigit() else 0
    return max(1, declared, math.ceil(words / words_per_page)), declared
