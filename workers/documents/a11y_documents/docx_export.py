"""Word (DOCX) output with real accessibility structure: Heading styles, repeating header rows, document
title and language, alternative text for any picture. `check_docx` gates every file."""

from __future__ import annotations

import base64
import io

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor

from .data import AuditReportData
from .project_data import ProjectReportData
from .vpat import VpatDoc


def new_document(title: str, *, lang: str = "en") -> Document:
    doc = Document()
    doc.core_properties.title = title
    doc.core_properties.language = lang
    doc.core_properties.author = "a11y"
    # Document language, so screen readers use the right voice (set on the default run properties).
    normal = doc.styles["Normal"]
    normal.font.name = "Arial"
    normal.font.size = Pt(10.5)
    rpr = normal.element.get_or_add_rPr()
    el = OxmlElement("w:lang")
    el.set(qn("w:val"), "en-GB" if lang == "en" else lang)
    rpr.append(el)
    for name in ("Heading 1", "Heading 2", "Heading 3"):
        doc.styles[name].font.color.rgb = RGBColor(
            0x0B, 0x3D, 0x7A
        )  # deep blue, 10.6:1 on white (same as the PDF headings)
    footer = doc.sections[0].footer.paragraphs[0]
    footer.text = "Powered by 9th Direction Technology Solutions Private Limited"
    for run in footer.runs:
        run.font.size = Pt(9)
        run.font.color.rgb = RGBColor(0x44, 0x44, 0x44)
    return doc


def add_table(
    doc: Document,
    header: list[str],
    rows: list[list[str]],
    *,
    caption: str | None = None,
    widths=None,
):
    """A data table whose first row is a header row that repeats on every page."""
    if caption:
        p = doc.add_paragraph()
        r = p.add_run(caption)
        r.bold = True
    t = doc.add_table(rows=1, cols=len(header))
    t.style = "Table Grid"
    for i, h in enumerate(header):
        cell = t.rows[0].cells[i]
        cell.text = ""
        run = cell.paragraphs[0].add_run(h)
        run.bold = True
    trpr = t.rows[0]._tr.get_or_add_trPr()
    trpr.append(OxmlElement("w:tblHeader"))
    for row in rows:
        cells = t.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = str(v)
    return t


SHOT_WIDTH = Mm(95)  # about half the text width: a picture of a problem is never page wide


def add_shot(doc: Document, e) -> None:
    """The cropped, outlined picture of a problem (see shots.py) with its text alternative, and a caption in words."""
    if not e.shot_b64:
        return
    doc.add_picture(io.BytesIO(base64.b64decode(e.shot_b64)), width=SHOT_WIDTH)
    doc.inline_shapes[-1]._inline.docPr.set("descr", e.shot_alt or f"Screenshot of {e.page}")
    doc.add_paragraph("The outlined area is the element with the problem.")


def add_screen_reader(doc: Document, s) -> None:
    """The "Screen reader audit" section (ADR 0037), the same content as the PDF: what it is, the numbers, the problems, and the items for a person."""
    doc.add_heading("Screen reader audit", level=2)
    p = doc.add_paragraph()
    p.add_run(f"{s.label}. ").bold = True
    p.add_run(
        f"A virtual screen reader ({s.reader}) read each page from top to bottom, and its output was checked by program and then by an AI that looks at a picture of the element. "
        "It follows the accessibility tree and the specifications. It is not a test with NVDA, JAWS, VoiceOver or TalkBack, which behave differently, "
        "and a person must still check with a real screen reader."
    )
    for line in s.narrative:
        doc.add_paragraph(line)
    add_table(
        doc,
        ["Measure", "Count"],
        [
            ["Pages audited", str(s.pages_audited)],
            ["Pages read with the screen reader", str(s.pages_read)],
            ["Pages read only in part (size limit)", str(s.pages_cut_short)],
            ["Pages that could not be read", str(s.pages_failed)],
            ["Problems found (confirmed)", str(s.findings_total)],
            ["Items for a person to decide (not counted as problems)", str(s.review_total)],
            ["Items the checks raised that were found not to be a problem", str(s.dismissed_total)],
        ],
        caption="Screen reader results at a glance",
    )
    if s.criteria:
        doc.add_heading("Criteria with a screen reader problem", level=3)
        add_table(
            doc,
            ["Criterion", "Problems"],
            [[f"{c.clause} {c.name}", str(c.problems)] for c in s.criteria],
            caption="Each criterion and how many distinct screen reader problems bear on it",
        )
    doc.add_heading("Screen reader problems", level=3)
    if not s.findings:
        doc.add_paragraph("No screen reader problem was confirmed.")
    for n, f in enumerate(s.findings, 1):
        doc.add_heading(f"{n}. {f.title}", level=4)
        rows = [
            ["What was found", f.detail],
            ["Severity", f.severity.capitalize()],
            [
                "Criteria",
                "; ".join(f"{k.clause} {k.name} (level {k.level})" for k in f.criteria)
                or "Not mapped to a criterion in this standard",
            ],
            ["How it was confirmed", f.basis],
            ["Pages affected", str(f.pages)],
        ]
        if f.spoken:
            rows.append(["What the screen reader said", "\n".join(f.spoken)])
        if f.suggestion:
            rows.append(
                [
                    "Suggested fix",
                    f"{f.suggestion} (a suggestion from the AI check: confirm it before using it)",
                ]
            )
        add_table(doc, ["Item", "Detail"], rows, caption=f"Details of screen reader problem {n}")
        for u in f.page_urls:
            doc.add_paragraph(u, style="List Bullet")
        if f.pages_more:
            doc.add_paragraph(
                f"and {f.pages_more} more (all of them are in the CSV export)", style="List Bullet"
            )
        if f.shot_b64:
            doc.add_picture(io.BytesIO(base64.b64decode(f.shot_b64)), width=SHOT_WIDTH)
            doc.inline_shapes[-1]._inline.docPr.set(
                "descr", f.shot_alt or "The element on the page"
            )
            doc.add_paragraph("The element, as it looked on the page.")
    if s.findings_more:
        doc.add_paragraph(f"{s.findings_more} more screen reader problems are in the CSV export.")
    if s.review:
        doc.add_heading("Items for a person to decide", level=3)
        doc.add_paragraph(
            "These were raised by the checks but are not counted as problems, because the AI could not settle them or was not used."
        )
        add_table(
            doc,
            ["Item", "What was found", "Pages", "Why a person must decide"],
            [[r.title, r.detail, str(r.pages), r.why] for r in s.review],
            caption="Screen reader items that need a person to decide",
        )
        if s.review_more:
            doc.add_paragraph(f"{s.review_more} more items are in the CSV export.")


def audit_docx(d: AuditReportData) -> Document:
    doc = new_document(f"Accessibility audit report: {d.site_host}")
    doc.add_heading("Accessibility audit report", level=1)
    doc.add_paragraph(d.site)
    add_table(
        doc,
        ["Item", "Value"],
        [
            ["Prepared for", d.organization],
            ["Scanned on", d.scanned_on],
            ["Report created", d.generated_on],
            ["Checked against", d.standard.label],
            ["Pages scanned", str(d.pages_scanned)],
        ],
        caption="About this report",
    )

    doc.add_heading("Read this first", level=2)
    p = doc.add_paragraph()
    p.add_run(
        "This report is the result of automated tests. It is not a statement of conformance. "
    ).bold = True
    p.add_run(
        f"Automated tests can check only part of the criteria in {d.standard.label}. A page with no automated failures can still be inaccessible, "
        "and every criterion that needs a person must be evaluated by an accessibility specialist."
    )
    doc.add_paragraph(
        f"{d.standard.label}: {d.standard.legal_label}."
        + (f" {d.standard.citation}" if d.standard.citation else "")
    )
    if d.standard.mapping_review == "draft":
        doc.add_paragraph(
            "The mapping of this standard to individual criteria has not yet been signed off by an accessibility expert."
        )

    doc.add_heading("Summary", level=2)
    for line in d.narrative:
        doc.add_paragraph(line)
    add_table(
        doc,
        ["Result", "Count"],
        [
            [f"{s.capitalize()} failures", str(d.severity_counts.get(s, 0))]
            for s in ("critical", "serious", "moderate", "minor")
        ]
        + [
            ["Items that need a person to review", str(d.needs_review)],
            ["Best-practice suggestions", str(d.best_practices)],
        ],
        caption="Results at a glance",
    )

    doc.add_heading(f"Criteria in {d.standard.label}", level=2)
    doc.add_paragraph(
        f"Automated checks exist for {d.criteria.tested} of {d.criteria.total} criteria."
    )
    join = lambda cs: ", ".join(c.clause for c in cs) or "None"  # noqa: E731
    add_table(
        doc,
        ["Result", "Number", "Criteria"],
        [
            ["Automated failure found", str(len(d.criteria.failed)), join(d.criteria.failed)],
            [
                "Only items to review",
                str(len(d.criteria.needs_review)),
                join(d.criteria.needs_review),
            ],
            [
                "Automated tests found no issue (still needs a person)",
                str(len(d.criteria.no_issues_found)),
                join(d.criteria.no_issues_found),
            ],
            [
                "Cannot be tested by automation: needs a person",
                str(len(d.criteria.not_tested)),
                join(d.criteria.not_tested),
            ],
        ],
        caption="Criteria by result",
    )

    doc.add_heading("Problems found", level=2)
    if not d.clusters:
        doc.add_paragraph("The automated tests found no failures in this standard.")
    if d.clusters_total > len(d.clusters):
        doc.add_paragraph(
            f"This report shows the {len(d.clusters)} most severe of {d.clusters_total} problems; the CSV export lists everything."
        )
    for i, c in enumerate(d.clusters, 1):
        doc.add_heading(f"{i}. {c.title}", level=3)
        add_table(
            doc,
            ["Item", "Detail"],
            [
                ["Severity", c.severity.capitalize()],
                [
                    "Criteria",
                    "; ".join(f"{k.clause} {k.name} (level {k.level})" for k in c.criteria)
                    or "Not mapped to a criterion",
                ],
                [
                    "How often",
                    f"{c.occurrences} {'occurrence' if c.occurrences == 1 else 'occurrences'} on {c.pages} {'page' if c.pages == 1 else 'pages'}",
                ],
                ["Confidence", f"{c.confidence} ({c.agreement} agree)"],
            ],
            caption=f"Details of problem {i}",
        )
        doc.add_paragraph().add_run("Examples").bold = True
        for e in c.examples:
            doc.add_paragraph(f"On {e.page}" + (f": {e.message}" if e.message else ""))
            add_shot(doc, e)
            r = doc.add_paragraph().add_run(e.html)
            r.font.name = "Courier New"
            r.font.size = Pt(8.5)

    if d.screen_reader:
        add_screen_reader(doc, d.screen_reader)

    doc.add_heading("Pages scanned", level=2)
    add_table(
        doc, ["Address", "Result"], [[p.url, p.result] for p in d.pages], caption="Pages scanned"
    )
    doc.add_heading("How this report was made", level=2)
    doc.add_paragraph(
        "Each page was opened in a real browser. Three open-source engines then tested the same page: "
        + ", ".join(f"{k} {v}" for k, v in d.engine_versions.items())
        + f". Where several engines reported the same problem on the same element it is listed once. Rule mappings version {d.rules_version}. "
        "This report was generated from the stored scan results without any AI-written text."
    )
    return doc


def vpat_docx(d: VpatDoc) -> Document:
    name = d.product.get("name") or d.site
    doc = new_document(f"Accessibility Conformance Report ({d.edition_label}): {name}")
    doc.add_heading("Accessibility Conformance Report", level=1)
    doc.add_paragraph(
        f"Based on VPAT 2.5, {d.edition_label}."
        + (" DRAFT: not reviewed or signed off." if d.status == "DRAFT" else "")
    )
    doc.add_heading("About this report", level=2)
    add_table(
        doc,
        ["Item", "Detail"],
        [
            ["Name of product", name],
            ["Version", d.product.get("version") or "Not stated"],
            ["Description", d.product.get("description") or "Not stated"],
            ["Web address evaluated", d.site],
            ["Report date", d.report_date],
            ["Prepared for", d.organization],
            ["Contact", d.product.get("contact") or "Not stated"],
            ["Notes", d.product.get("notes") or "None"],
            ["Standard", f"{d.standard_label}. {d.legal_label}."],
        ],
        caption="Product and report details",
    )
    doc.add_heading("Status of this document", level=2)
    if d.signoff:
        doc.add_paragraph(
            f"The conformance levels and remarks in this document were reviewed and confirmed by {d.signoff.name} ({d.signoff.role}) on {d.signoff.signed_at[:10]}."
        )
        doc.add_paragraph(f"Statement made at sign-off: {d.signoff.statement}")
    else:
        doc.add_paragraph(
            "This is a draft. It has not been reviewed or signed off by a person and must not be shared as a conformance claim."
        )
    if d.not_evaluated:
        doc.add_paragraph(
            f'This report is incomplete: {d.not_evaluated} of {d.total} criteria are still "Not Evaluated".'
        )
    if d.mapping_review == "draft":
        doc.add_paragraph(
            "The mapping of this standard to individual criteria has not yet been signed off by an accessibility expert."
        )
    doc.add_paragraph(
        f"This document contains the WCAG success criteria for web content only. The chapters of {d.edition_label} that apply to software, hardware and documentation are not included."
    )
    doc.add_heading("Evaluation methods used", level=2)
    doc.add_paragraph(
        "Automated tests: each page was opened in a real browser and tested with "
        + ", ".join(f"{k} {v}" for k, v in d.engine_versions.items())
        + f" (rule mappings version {d.rules_version}). Automated tests cannot establish that a criterion is supported. Where a level other than "
        '"Not Evaluated" has no automated evidence behind it, it was set by the person named above.'
    )
    doc.add_heading("Terms used in the conformance level information", level=2)
    add_table(doc, ["Term", "Meaning"], [[t, m] for t, m in d.terms], caption="Conformance levels")
    for t in d.tables:
        doc.add_heading(t["title"], level=2)
        add_table(
            doc,
            ["Criteria", "Conformance level", "Remarks and explanations"],
            [
                [f"{r.clause} {r.name} (Level {r.level})", r.conformance, r.remarks]
                for r in t["rows"]
            ],
            caption=t["title"],
        )
    return doc


def project_docx(d: ProjectReportData) -> Document:
    """The consolidated project report in Word: the same sections and the same words as the PDF (ADR 0033)."""
    doc = new_document(f"{d.title}: {d.project_name}")
    if d.logo_b64:
        doc.add_picture(io.BytesIO(base64.b64decode(d.logo_b64)), height=Mm(22))
        doc.inline_shapes[-1]._inline.docPr.set(
            "descr", d.logo_alt or f"Logo of {d.organization}"
        )  # alternative text for the picture
    doc.add_heading(d.title, level=1)
    doc.add_paragraph(f"{d.project_name}" + (f": {d.site}" if d.site else ""))
    doc.add_paragraph().add_run(d.status_label).bold = True
    add_table(
        doc,
        ["Item", "Value"],
        [["Prepared for", d.organization], ["Project", d.project_name]]
        + [[k, v] for k, v in d.product.items()]
        + [
            ["Audited between", f"{d.date_from} and {d.date_to}"],
            ["Report created", d.generated_on],
            ["Checked against", d.standard.label],
            ["Scope", d.scope_label],
            [
                "Pages in this report",
                f"{d.pages_audited} of {d.pages_found} listed for the project",
            ],
        ],
        caption="About this report",
    )

    doc.add_heading("Read this first", level=2)
    p = doc.add_paragraph()
    p.add_run(
        "This report is the result of automated tests. It is not a statement of conformance. "
    ).bold = True
    p.add_run(
        f"Automated tests can check only part of the criteria in {d.standard.label}. A page with no automated failures can still be inaccessible, "
        "and every criterion that needs a person must be evaluated by an accessibility specialist."
    )
    doc.add_paragraph(
        f"{d.standard.label}: {d.standard.legal_label}."
        + (f" {d.standard.citation}" if d.standard.citation else "")
    )
    if d.standard.mapping_review == "draft":
        doc.add_paragraph(
            "The mapping of this standard to individual criteria has not yet been signed off by an accessibility expert."
        )

    doc.add_heading("Summary", level=2)
    for line in d.narrative:
        doc.add_paragraph(line)
    add_table(
        doc,
        ["Result", "Count"],
        [
            [f"{s.capitalize()} failures", str(d.severity_counts.get(s, 0))]
            for s in ("critical", "serious", "moderate", "minor")
        ]
        + [
            ["Items that need a person to review", str(d.needs_review)],
            ["Best-practice suggestions", str(d.best_practices)],
        ],
        caption="Results at a glance",
    )
    doc.add_heading("The five most important problems", level=3)
    if d.top_issues:
        add_table(
            doc,
            ["Problem", "Severity", "Pages affected"],
            [[i.title, i.severity.capitalize(), str(i.pages)] for i in d.top_issues],
            caption="The most severe problems, and then those that affect the most pages",
        )
    else:
        doc.add_paragraph("The automated tests found no failures in this standard.")
    doc.add_heading("Change since the last audit", level=3)
    for line in d.change.lines:
        doc.add_paragraph(line)

    doc.add_heading("Scope and method", level=2)
    p = doc.add_paragraph()
    p.add_run(f"{d.scope_label}. ").bold = True
    p.add_run(d.scope_detail)
    doc.add_paragraph(
        f"This report covers {d.pages_audited} {'page' if d.pages_audited == 1 else 'pages'} from {d.audits} {'audit' if d.audits == 1 else 'audits'}; "
        f"the project lists {d.pages_found} {'page' if d.pages_found == 1 else 'pages'}. The pages that were not audited are not covered by anything in this document."
    )
    if d.stale_pages:
        doc.add_paragraph(
            f"{d.stale_pages} {'result is' if d.stale_pages == 1 else 'results are'} stale: more than {d.days} days older than this report. They are marked in the appendix."
        )
    doc.add_paragraph(
        "Each page was opened in a real browser. Three open-source engines then tested the same page: "
        + ", ".join(f"{k} {v}" for k, v in d.engine_versions.items())
        + f". Where several engines reported the same problem on the same element it is listed once. Rule mappings version {d.rules_version}."
    )
    p = doc.add_paragraph()
    p.add_run("What automation cannot test. ").bold = True
    p.add_run(
        f"{len(d.criteria.not_tested)} of the {d.criteria.total} criteria in {d.standard.label} {'has' if len(d.criteria.not_tested) == 1 else 'have'} no automated check at all, and the others are only partly covered. "
        "This report is a starting point for an evaluation by a person, not a conformance claim."
    )
    doc.add_paragraph(
        "This report was generated from the stored audit results without any AI-written text."
    )

    doc.add_heading(f"Criteria in {d.standard.label}", level=2)
    doc.add_paragraph(
        f"Automated checks exist for {d.criteria.tested} of {d.criteria.total} criteria. {len(d.criteria.failed)} had at least one automated failure on the audited pages."
    )
    add_table(
        doc,
        ["Criterion", "Level", "Result", "Pages with a failure"],
        [[f"{c.clause} {c.name}", c.level, c.result, str(c.pages)] for c in d.criteria_lines],
        caption="Each criterion and what the automated tests found",
    )

    doc.add_heading("Problems by root cause", level=2)
    if not d.issues:
        doc.add_paragraph("The automated tests found no failures in this standard.")
    doc.add_paragraph(
        "Each problem is listed once, with every page it affects."
        + (
            f" This report shows the {len(d.issues)} most severe of {d.issues_total}; the CSV export lists everything."
            if d.issues_total > len(d.issues)
            else ""
        )
    )
    for n, c in enumerate(d.issues, 1):
        doc.add_heading(f"{n}. {c.title}", level=3)
        add_table(
            doc,
            ["Item", "Detail"],
            [
                ["Severity", c.severity.capitalize()],
                [
                    "Criteria",
                    "; ".join(f"{k.clause} {k.name} (level {k.level})" for k in c.criteria)
                    or "Not mapped to a criterion",
                ],
                [
                    "How often",
                    f"{c.occurrences} {'occurrence' if c.occurrences == 1 else 'occurrences'}; affects {c.pages} {'page' if c.pages == 1 else 'pages'}",
                ],
                ["Confidence", f"{c.confidence} ({c.agreement} agree)"],
            ],
            caption=f"Details of problem {n}",
        )
        doc.add_paragraph().add_run("Pages affected").bold = True
        for u in c.page_urls:
            doc.add_paragraph(u, style="List Bullet")
        if c.pages_more:
            doc.add_paragraph(
                f"and {c.pages_more} more (all of them are in the CSV export)", style="List Bullet"
            )
        if c.fix:
            doc.add_paragraph().add_run(
                "How to fix it"
                + (
                    " (draft guidance, not yet reviewed by an accessibility specialist)"
                    if c.fix_is_draft
                    else ""
                )
            ).bold = True
            for step in c.fix:
                doc.add_paragraph(step, style="List Number")
        if c.example:
            doc.add_paragraph().add_run("Example").bold = True
            doc.add_paragraph(
                f"On {c.example.page}" + (f": {c.example.message}" if c.example.message else "")
            )
            add_shot(doc, c.example)
            r = doc.add_paragraph().add_run(c.example.html)
            r.font.name = "Courier New"
            r.font.size = Pt(8.5)

    if d.screen_reader:
        add_screen_reader(doc, d.screen_reader)

    doc.add_heading("Appendix: one row for each page", level=2)
    add_table(
        doc,
        ["Page", "Audited on", "Critical", "Serious", "Moderate", "Minor", "To review"],
        [
            [
                p.url + (f" ({p.title})" if p.title else ""),
                p.audited_on + (" (stale result)" if p.stale else ""),
                str(p.critical),
                str(p.serious),
                str(p.moderate),
                str(p.minor),
                str(p.to_review),
            ]
            for p in d.appendix
        ],
        caption="Pages in this report, the date each was audited, and what was found on it",
    )
    return doc
