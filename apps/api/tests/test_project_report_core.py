"""The consolidated project report (ADR 0033) without a database: template, golden text, escaping, and the veraPDF, Word and CSV gates."""

import io
import re
import zipfile
from pathlib import Path

import pytest
from a11y_documents.csv_export import PROJECT_COLUMNS, check_csv
from a11y_documents.docx_check import check_docx
from a11y_documents.docx_export import project_docx
from a11y_documents.pdf import check_template_html, render_pdf_ua
from a11y_documents.registry import TEMPLATES, render_html
from a11y_documents.samples import sample_project_report_data
from a11y_documents.verapdf import runner_available, validate_pdf_ua

from .test_reports_core import text_of

GOLDEN = Path(__file__).parent / "golden"
needs_verapdf = pytest.mark.skipif(not runner_available(), reason="veraPDF not available")


def test_the_report_renders_accessible_html_and_matches_the_golden_text():
    html = render_html("project_report", sample_project_report_data())
    assert check_template_html(html) == []
    golden = GOLDEN / "project_report.txt"
    got = text_of(html)
    if not golden.exists():
        golden.write_text(got + "\n")
    assert got + "\n" == golden.read_text(), (
        "the project report text changed: if intended, delete tests/golden/project_report.txt and re-run"
    )


def test_the_stale_scope_report_matches_its_golden_text_too():
    html = render_html("project_report", sample_project_report_data(audit=False))
    golden = GOLDEN / "project_report_latest.txt"
    got = text_of(html)
    if not golden.exists():
        golden.write_text(got + "\n")
    assert got + "\n" == golden.read_text(), (
        "delete tests/golden/project_report_latest.txt and re-run if the change is intended"
    )


def test_it_has_every_section_in_order_and_says_what_it_must():
    t = text_of(render_html("project_report", sample_project_report_data()))
    order = ["Read this first", "Summary", "The five most important problems", "Change since the last audit", "Scope and method",
             "Criteria in WCAG 2.2 Level AA", "Problems by root cause", "Appendix: one row for each page"]  # fmt: skip
    pos = [t.index(h) for h in order]
    assert pos == sorted(pos)
    assert "Automated audit, draft" in t
    assert "not a statement of conformance" in t and "without any AI-written text" in t
    assert "What automation cannot test" in t and "12 November 2026 and 26 November 2026" in t
    assert "compliant" not in t.lower().replace("not compliant", "")
    # An issue appears once, with the pages it affects, however many elements it covers.
    assert (
        t.count("Images need a text alternative") == 3
    )  # top five table, the heading, and the "most pages" sentence
    assert "affects 2 pages" in t and "https://www.example.com/about" in t


def test_stale_results_are_flagged_in_the_summary_and_the_appendix():
    t = text_of(render_html("project_report", sample_project_report_data(audit=False)))
    assert "1 result is more than 7 days old" in t and "Stale result" in t
    assert "Change since an earlier audit is shown only for a report on one audit" in t
    assert "Stale result" not in text_of(
        render_html("project_report", sample_project_report_data())
    )


def test_untrusted_page_content_is_escaped_not_executed():
    html = render_html("project_report", sample_project_report_data(hostile=True))
    assert "<script>alert(2)</script>" not in html and 'onerror="alert(1)"' not in html
    assert "&lt;script&gt;" in html and "Évil" in html and "&lt;b&gt;Corp&lt;/b&gt;" in html


def test_narrative_figures_are_in_the_tables():
    d = sample_project_report_data()
    n = " ".join(d.narrative)
    assert f"{d.failures} failures" in n and f"{d.issues_total} distinct problems" in n
    assert sum(d.severity_counts.values()) == d.failures
    assert d.pages_audited == len(d.appendix)
    t = text_of(render_html("project_report", d))
    for s, c in d.severity_counts.items():
        assert re.search(rf"{s.capitalize()} failures\s*{c}", t.replace("\n", " "))


def test_template_version_is_recorded():
    v = TEMPLATES["project_report"].version_id
    assert v.startswith("project_report@v1+") and len(v.split("+")[1]) == 8


@needs_verapdf
@pytest.mark.parametrize("kw", [{}, {"audit": False}, {"logo": True}, {"hostile": True}])
def test_the_pdf_passes_pdf_ua(kw):
    pdf = render_pdf_ua(render_html("project_report", sample_project_report_data(**kw)))
    res = validate_pdf_ua(pdf)
    assert res.compliant, res.summary()


@needs_verapdf
def test_a_report_with_no_failures_and_no_issues_also_passes():
    d = sample_project_report_data()
    d.issues, d.top_issues, d.issues_total = [], [], 0
    d.failures, d.severity_counts = 0, {"critical": 0, "serious": 0, "moderate": 0, "minor": 0}
    assert "no failures" in text_of(render_html("project_report", d))
    assert validate_pdf_ua(render_pdf_ua(render_html("project_report", d))).compliant


def test_the_logo_has_alternative_text_in_the_html():
    html = render_html("project_report", sample_project_report_data(logo=True))
    assert 'alt="Logo of Example Ltd"' in html and "data:image/png;base64," in html
    assert "<img" not in render_html("project_report", sample_project_report_data())


@pytest.mark.parametrize("kw", [{}, {"audit": False}, {"logo": True}])
def test_the_word_file_passes_its_gate(kw):
    doc = project_docx(sample_project_report_data(**kw))
    b = io.BytesIO()
    doc.save(b)
    assert check_docx(b.getvalue()) == []
    x = zipfile.ZipFile(io.BytesIO(b.getvalue())).read("word/document.xml").decode()
    assert ('descr="Logo of Example Ltd"' in x) == bool(kw.get("logo"))


def test_the_word_file_says_the_same_things():
    doc = project_docx(sample_project_report_data(audit=False))
    t = (
        "\n".join(p.text for p in doc.paragraphs)
        + "\n"
        + "\n".join(c.text for tb in doc.tables for r in tb.rows for c in r.cells)
    )
    for needle in ("Automated audit, draft", "not a statement of conformance", "stale", "Images need a text alternative", "What automation cannot test",
                   "Appendix: one row for each page", "Pages affected", "(stale result)"):  # fmt: skip
        assert needle in t, needle
    heads = [p.text for p in doc.paragraphs if p.style.name.startswith("Heading")]
    assert (
        heads[0] == "Accessibility audit report"
        and "Scope and method" in heads
        and "Problems by root cause" in heads
    )


def test_project_csv_schema_check_catches_drift():
    header = ",".join(PROJECT_COLUMNS)
    good = ("﻿" + header + "\r\n" + ",".join(["x"] * len(PROJECT_COLUMNS)) + "\r\n").encode()
    assert check_csv(good, PROJECT_COLUMNS) == []
    assert check_csv(good) != []  # the single-scan schema does not accept the project columns
    assert check_csv(good.replace(b"stale_result", b"stale"), PROJECT_COLUMNS)
