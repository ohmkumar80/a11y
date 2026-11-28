"""Accessibility checks for a PowerPoint (.pptx) file, made by reading its XML (ADR 0025). Nothing is rendered or executed.

Slides are checked in presentation order. 'Pages' in a finding are slide numbers."""

from __future__ import annotations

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
    relationships,
    snippet,
)
from .pdf_audit import AuditError, AuditResult

RULES_CHECKED = 12
MAX_SLIDES = 2000
TITLE_TYPES = {"title", "ctrTitle"}
MEDIA = {"videoFile", "audioFile", "wavAudioFile", "quickTimeFile"}
CAVEAT = (
    "Automated checks find only part of what makes a presentation accessible. They cannot judge whether alternative text is "
    "meaningful, whether the slides are in a sensible order or whether colours have enough contrast, so a person still needs to "
    "review the file. PowerPoint's own Accessibility Checker (Review tab) is a good second look."
)


def _t(el) -> str:
    return "".join(t.text or "" for t in el.iter(q("a", "t")))


def _slide_parts(zf, pres) -> list[str]:
    rels = relationships(zf, "ppt/presentation.xml")
    out = []
    for sld in pres.iter(q("p", "sldId")):
        target = rels.get(sld.get(q("r", "id"), ""), ("", ""))[0]
        if target:
            out.append(target.lstrip("/") if target.startswith("/ppt/") else f"ppt/{target}")
    if len(out) > MAX_SLIDES:
        raise AuditError(
            "too_many_pages", "That presentation has too many slides to check.", customer_fault=True
        )
    return out


def audit_pptx(data: bytes, cfg: OfficeChecks | None = None) -> AuditResult:
    cfg = cfg or OfficeChecks()
    zf = open_zip(data)
    pres = read_part(zf, "ppt/presentation.xml", required=True)
    parts = _slide_parts(zf, pres)
    col = Collector()
    titles: dict[str, list[int]] = {}
    no_title: list[int] = []
    images = tables = charts = media = hidden = 0
    language: str | None = None
    for d in pres.iter(q("a", "defRPr")):
        if d.get("lang"):
            language = language or d.get("lang")

    for n, part in enumerate(parts, 1):
        root = read_part(zf, part)
        if root is None:
            continue
        if root.get("show") == "0":
            hidden += 1
        tree = root.find(f"{q('p', 'cSld')}/{q('p', 'spTree')}")
        if tree is None:
            continue
        # --- title, and whether it is read first (the order of shapes in the file is the reading order) -----------------------------------------
        title_text, title_index, order = (
            "",
            None,
            [c for c in tree if local(c) in ("sp", "pic", "graphicFrame", "grpSp")],
        )
        for i, c in enumerate(order):
            ph = (
                c.find(f"{q('p', 'nvSpPr')}/{q('p', 'nvPr')}/{q('p', 'ph')}")
                if local(c) == "sp"
                else None
            )
            if ph is not None and ph.get("type") in TITLE_TYPES:
                title_text, title_index = _t(c).strip(), i
                break
        if not title_text:
            no_title.append(n)
            col.add("pptx:slide-no-title", f"Slide {n}", page=n)
        else:
            titles.setdefault(" ".join(title_text.lower().split()), []).append(n)
            if title_index and title_index > 0:
                col.add(
                    "pptx:title-not-first",
                    f"Slide {n}: “{snippet(title_text)}” is shape {title_index + 1} of {len(order)}",
                    page=n,
                )

        # --- everything on the slide, including inside groups ------------------------------------------------------------------------------------
        for pic in root.iter(q("p", "pic")):
            images += 1
            c = pic.find(f"{q('p', 'nvPicPr')}/{q('p', 'cNvPr')}")
            if c is not None and not is_decorative(c):
                problem = alt_problem(c.get("descr"), c.get("title"))
                if problem == "missing":
                    col.add(
                        "pptx:image-no-alt", f"Slide {n}: {c.get('name') or 'a picture'}", page=n
                    )
                elif problem == "filename":
                    col.add(
                        "pptx:image-filename-alt",
                        f"Slide {n}: “{snippet(c.get('descr') or c.get('title') or '')}”",
                        page=n,
                    )
            nv = pic.find(f"{q('p', 'nvPicPr')}/{q('p', 'nvPr')}")
            if nv is not None and any(local(x) in MEDIA for x in nv.iter()):
                media += 1
                col.add("pptx:media", f"Slide {n}: audio or video", page=n)
        for gf in root.iter(q("p", "graphicFrame")):
            data_el = gf.find(f"{q('a', 'graphic')}/{q('a', 'graphicData')}")
            uri = (data_el.get("uri") if data_el is not None else "") or ""
            c = gf.find(f"{q('p', 'nvGraphicFramePr')}/{q('p', 'cNvPr')}")
            tbl = data_el.find(q("a", "tbl")) if data_el is not None else None
            if tbl is not None:
                tables += 1
                pr = tbl.find(q("a", "tblPr"))
                rows = tbl.findall(q("a", "tr"))
                if len(rows) >= 2 and (pr is None or pr.get("firstRow") not in ("1", "true")):
                    col.add(
                        "pptx:table-no-header",
                        f"Slide {n}: a table starting “{snippet(_t(rows[0]))}”",
                        page=n,
                    )
            elif (
                uri.endswith(("/chart", "/diagram", "chartex"))
                or "chart" in uri
                or "diagram" in uri
            ):
                charts += 1
                if (
                    c is not None
                    and not is_decorative(c)
                    and alt_problem(c.get("descr"), c.get("title"))
                ):
                    col.add("pptx:chart-no-alt", f"Slide {n}: {c.get('name') or 'a chart'}", page=n)
        for run in root.iter(q("a", "r")):
            text = _t(run)
            if not text.strip():
                continue
            rpr = run.find(q("a", "rPr"))
            if rpr is None:
                continue
            if rpr.get("lang") and language is None:
                language = rpr.get("lang")
            size = rpr.get("sz")
            if size and size.isdigit() and int(size) < cfg.min_font_size_pt * 100:
                col.add(
                    "pptx:small-text",
                    f"Slide {n}: “{snippet(text)}” is {int(size) / 100:g} pt",
                    page=n,
                )
            if rpr.find(q("a", "hlinkClick")) is not None and link_problem(text):
                col.add("pptx:link-text", f"Slide {n}: “{snippet(text)}”", page=n)
        for pr in root.iter(q("a", "endParaRPr")):
            if pr.get("lang") and language is None:
                language = pr.get("lang")

    for name, slides in titles.items():
        if len(slides) > 1:
            col.add(
                "pptx:duplicate-titles",
                f"“{snippet(name)}” on slides {', '.join(map(str, slides[:8]))}",
                page=slides[1],
            )
    if language is None and parts:
        col.add("pptx:no-language", "No language is set for any text")
    title = doc_title(zf)
    if not title:
        col.add("pptx:no-title", "No title in the file's properties")

    facts = {
        "pages": max(1, len(parts)),
        "slides": len(parts),
        "slides_without_title": len(no_title),
        "hidden_slides": hidden,
        "title": bool(title),
        "language": language,
        "images": images,
        "tables": tables,
        "charts": charts,
        "media": media,
    }
    return build_result(
        col.findings(),
        standard="PowerPoint accessibility checks",
        rules_checked=RULES_CHECKED,
        facts=facts,
        caveat=CAVEAT,
    )
