# ruff: noqa: F811
"""The "Screen reader audit" section of the audit and project reports (ADR 0037, US-390), without a database: HTML, Word and CSV."""

import io
import uuid
from types import SimpleNamespace

import pytest
from a11y_core.db import tenant_session
from a11y_core.rules import get_registry
from a11y_documents.csv_export import PROJECT_COLUMNS, check_csv
from a11y_documents.docx_check import check_docx
from a11y_documents.docx_export import audit_docx, project_docx
from a11y_documents.pdf import check_template_html, render_pdf_ua
from a11y_documents.registry import TEMPLATES, render_html
from a11y_documents.samples import sample_audit_data, sample_project_report_data
from a11y_documents.sr_section import csv_rows, load_section
from a11y_documents.verapdf import runner_available, validate_pdf_ua
from sqlalchemy import text

from .conftest import sql
from .test_reports_core import text_of
from .test_scans_api import dev, high_ports, site  # noqa: F401  (fixtures)
from .test_screen_reader_api import audited

needs_verapdf = pytest.mark.skipif(not runner_available(), reason="veraPDF not available")
KINDS = [("audit_report", sample_audit_data), ("project_report", sample_project_report_data)]


def _docx_text(doc) -> str:
    return (
        "\n".join(p.text for p in doc.paragraphs)
        + "\n"
        + "\n".join(c.text for tb in doc.tables for r in tb.rows for c in r.cells)
    )


@pytest.mark.parametrize(("key", "make"), KINDS)
def test_the_section_is_accessible_labelled_as_a_simulation_and_in_the_right_place(key, make):
    html = render_html(key, make(screen_reader=True))
    assert check_template_html(html) == []
    t = text_of(html)
    assert "Screen reader audit" in t and "Automated screen reader simulation" in t
    assert "not a test with NVDA, JAWS, VoiceOver or TalkBack" in t
    later = "Pages scanned" if key == "audit_report" else "Appendix: one row for each page"
    assert t.index("Screen reader audit") < t.rindex(later)
    assert "Screen reader audit" not in text_of(render_html(key, make()))  # no readings: no section


@pytest.mark.parametrize(("key", "make"), KINDS)
def test_findings_and_items_to_review_are_kept_apart(key, make):
    d = make(screen_reader=True)
    s = d.screen_reader
    t = text_of(render_html(key, d))
    assert s.findings_total == len(s.findings) == 2 and s.review_total == len(s.review) == 2
    n = " ".join(s.narrative)
    assert "2 problems were found" in n and "A further 2 items need a person to decide" in n
    assert "1 page was read only in part" in n
    for f in s.findings:
        assert f.title in t and f.basis in t
    for r in s.review:
        assert r.title in t and r.why in t
    assert "data:image/jpeg;base64," in render_html(key, d)  # the picture of the first finding
    # a dismissed item is not in the report at all
    assert "dismissed" not in t.lower() or "not counted" in t.lower()


@pytest.mark.parametrize(("key", "make"), KINDS)
def test_hostile_page_content_is_escaped(key, make):
    html = render_html(key, make(screen_reader=True, hostile=True))
    assert "<script>alert(3)</script>" not in html
    assert "&lt;script&gt;" in html and "Évil" in html


def test_the_template_hash_covers_the_included_section():
    # The version id of a report changes when the shared partial changes, so a stored report names the template that rendered it.
    for key in ("audit_report", "project_report"):
        assert TEMPLATES[key].version_id.startswith(f"{key}@v1+")


@pytest.mark.parametrize("make", [sample_audit_data, sample_project_report_data])
def test_the_word_file_has_the_section_and_passes_its_gate(make):
    d = make(screen_reader=True, hostile=True)
    doc = (audit_docx if make is sample_audit_data else project_docx)(d)
    b = io.BytesIO()
    doc.save(b)
    assert check_docx(b.getvalue()) == []
    t = _docx_text(doc)
    assert "Screen reader audit" in t and "Automated screen reader simulation" in t
    assert d.screen_reader.findings[0].title in t and d.screen_reader.review[0].title in t
    assert "Évil" in t
    heads = [p.text for p in doc.paragraphs if p.style.name.startswith("Heading")]
    assert "Screen reader audit" in heads
    plain = (audit_docx if make is sample_audit_data else project_docx)(make())
    assert "Screen reader audit" not in _docx_text(plain)


def _row(**kw):
    base = dict(
        type="unnamed_control", severity="serious", sc=["4.1.2"], xpath="/html[1]/body[1]/button[1]",
        message="A button is spoken with no name.", spoken=["heading, Shop", "button"], ai_status="checked",
        ai_verdict="confirmed", ai_confidence=0.9, ai_unavailable_reason=None, review_status="none",
        url="https://www.example.com/",
    )  # fmt: skip
    base.update(kw)
    return SimpleNamespace(**base)


def test_csv_rows_have_the_project_columns_and_skip_what_is_dismissed():
    reg = get_registry()
    rows = [
        _row(),
        _row(xpath="/a", ai_verdict="unsure", ai_confidence=0.4),
        _row(xpath="/b", ai_verdict="not_a_problem", ai_confidence=0.95),
        _row(xpath="/c", ai_verdict="not_a_problem", ai_confidence=0.95, review_status="confirmed"),
        _row(xpath="/d", ai_status="unavailable", ai_verdict=None, ai_confidence=None,
             ai_unavailable_reason="blocked_by_data_policy"),
    ]  # fmt: skip
    out = list(csv_rows(rows, reg, "WCAG_2_2_AA"))
    kinds = [r15[1] for r15, _ in out]
    assert kinds == [
        "screen reader finding",
        "screen reader item to review",
        "screen reader finding",
        "screen reader item to review",
    ]
    assert all(len(r15) == 15 for r15, _ in out)
    assert "data policy" in out[3][0][12]  # the reason is said in the message
    # The confidence column holds a number (the AI's confidence) or nothing, like the other rows.
    assert [r15[6] for r15, _ in out] == [0.9, 0.4, 0.95, ""]
    assert "Confirmed by a person" in out[2][0][12]
    # Only the criteria of the chosen standard are listed.
    wcag_a = list(csv_rows([_row(sc=["4.1.2", "1.4.3"])], reg, "WCAG_2_2_A"))[0][0]
    assert wcag_a[4] == "4.1.2"
    # An exported file made of these rows keeps the schema.
    import csv

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(PROJECT_COLUMNS)
    for r15, _ in out:
        w.writerow([*r15, "2026-12-01", "no"][: len(PROJECT_COLUMNS)])
    assert check_csv(("﻿" + buf.getvalue()).encode(), PROJECT_COLUMNS) == []


@needs_verapdf
@pytest.mark.parametrize(("key", "make"), KINDS)
def test_the_pdf_passes_pdf_ua_with_the_section(key, make):
    for kw in ({}, {"hostile": True}):
        res = validate_pdf_ua(render_pdf_ua(render_html(key, make(screen_reader=True, **kw))))
        assert res.compliant, res.summary()


# --- with a database: real readings of a real audited page -----------------------------------------------------


@pytest.fixture(autouse=True)
async def _no_real_ai_here(monkeypatch):
    from a11y_web_audit import tasks

    async def nothing(*a, **k):
        return None

    monkeypatch.setattr(tasks, "_check_readings", nothing)


async def test_the_report_counts_only_findings_and_lists_items_to_review_apart(client, site, dev):
    org, _user, _sid, pid, _h = await audited(client, site, "sr-bad.html")

    async def section():
        async with tenant_session(org) as db:
            return await load_section(db, [uuid.UUID(pid)], "WCAG_2_2_AA", pages_audited=1)

    async def count(where: str) -> int:
        async with tenant_session(org) as db:
            q = f"SELECT count(*) FROM reading_anomalies WHERE {where}"  # noqa: S608 - a literal from this test
            return (await db.execute(text(q))).scalar()

    # Nothing has asked the AI yet: every anomaly is an item to review and none is a finding.
    s = await section()
    assert s.findings_total == 0 and s.findings == [] and s.pages_read == 1
    assert s.review_total >= 7
    assert "problems were found" not in " ".join(s.narrative)
    assert "need a person to decide" in " ".join(s.narrative)

    # The AI confirms the unnamed controls and rules out the generic names; a person confirms one missing text.
    unnamed = await count("type='unnamed_control'")
    generic = await count("type='generic_name'")
    assert unnamed >= 2 and generic >= 1
    await sql(
        f"UPDATE reading_anomalies SET ai_status='checked', ai_verdict='confirmed', ai_confidence=0.9, ai_model='stub' WHERE type='unnamed_control' AND page_id='{pid}'"  # noqa: S608 - ids from this test
    )
    await sql(
        f"UPDATE reading_anomalies SET ai_status='checked', ai_verdict='not_a_problem', ai_confidence=0.9, ai_model='stub' WHERE type='generic_name' AND page_id='{pid}'"  # noqa: S608 - ids from this test
    )
    await sql(
        "UPDATE reading_anomalies SET review_status='confirmed' WHERE id = (SELECT id FROM reading_anomalies "
        f"WHERE type='visible_not_spoken' AND page_id='{pid}' ORDER BY step_index NULLS LAST LIMIT 1)"
    )
    s2 = await section()
    assert s2.findings_total == len(s2.findings) == unnamed + 1
    assert s2.dismissed_total == generic
    assert sum(1 for f in s2.findings if f.basis == "Confirmed by a person who reviewed it") == 1
    assert all(f.basis.startswith("Confirmed by") for f in s2.findings)
    assert not any(
        "named" in r.detail and "says little" in r.detail for r in s2.review
    )  # dismissed: gone
    assert (
        s2.review_total == len(s2.review)
        and s2.review_total == s.review_total - unnamed - generic - 1
    )
    assert {c.clause for c in s2.criteria} >= {"WCAG 4.1.2", "WCAG 1.3.1"}
    assert s2.findings_total == sum(1 for _ in s2.findings)

    # The same numbers reach the printed report.
    d = sample_audit_data()
    d.screen_reader = s2
    t = text_of(render_html("audit_report", d))
    assert f"{s2.findings_total} problems were found" in t

    # An audit with no readings has no section at all.
    async with tenant_session(org) as db:
        assert await load_section(db, [], "WCAG_2_2_AA", pages_audited=0) is None
        assert await load_section(db, [uuid.uuid4()], "WCAG_2_2_AA", pages_audited=1) is None
