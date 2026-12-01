# ruff: noqa: F811
"""Word and PowerPoint audits (ADR 0025): each check on real generated files, settings, hostile input, and the whole flow."""

import io
import re
import struct
import uuid
import zipfile
import zlib
from pathlib import Path

import pytest
from a11y_core import doc_rules
from a11y_core.config import Scope
from a11y_core.config.definitions import OfficeChecks
from a11y_core.rules import get_registry
from a11y_documents import audit_task
from a11y_documents.docx_audit import audit_docx, estimate_pages
from a11y_documents.pdf_audit import AuditError
from a11y_documents.pptx_audit import audit_pptx
from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from docx.shared import Inches
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches as PI
from pptx.util import Pt

from .conftest import make_org, sql
from .test_billing import auth, used
from .test_documents import _clean_settings, put_setting, row, scan, store, uploaded  # noqa: F401

PAGES = "document_pages_monthly"
DECORATIVE = (
    '<a:extLst xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:ext uri="{C183D7F6-B498-43B3-948B-1728B52AA6E4}">'
    '<adec:decorative xmlns:adec="http://schemas.microsoft.com/office/drawing/2017/decorative" val="1"/></a:ext></a:extLst>'
)


def png() -> bytes:
    raw = b"".join(b"\x00" + bytes((200, 30, 30)) * 40 for _ in range(20))

    def ch(t: bytes, d: bytes) -> bytes:
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + ch(b"IHDR", struct.pack(">IIBBBBB", 40, 20, 8, 2, 0, 0, 0))
        + ch(b"IDAT", zlib.compress(raw))
        + ch(b"IEND", b"")
    )


def patch_zip(data: bytes, edits: dict[str, callable]) -> bytes:
    """A copy of an Office file with some of its XML parts rewritten (to introduce or remove one specific defect)."""
    out = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(data)) as zin,
        zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout,
    ):
        for item in zin.infolist():
            b = zin.read(item.filename)
            if item.filename in edits:
                b = edits[item.filename](b.decode()).encode()
            zout.writestr(item, b)
    return out.getvalue()


def save(doc) -> bytes:
    b = io.BytesIO()
    doc.save(b)
    return b.getvalue()


def ids(result) -> set[str]:
    return {f["rule_id"] for f in result.findings}


# --- Word: a good document, then one defect at a time ----------------------------------------------------------------------


def good_docx(words: int = 40) -> Document:
    d = Document()
    d.core_properties.title = "Quarterly report"
    d.add_heading("Report", 1)
    d.add_paragraph("Some opening text. " * (words // 3))
    d.add_heading("Results", 2)
    d.add_picture(io.BytesIO(png()), width=Inches(1))
    d.inline_shapes[0]._inline.docPr.set("descr", "A red bar showing revenue for the quarter")
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = "Quarter", "Revenue"
    trpr = t.rows[0]._tr.get_or_add_trPr()
    trpr.append(parse_xml(f"<w:tblHeader {nsdecls('w')}/>"))
    return d


def test_a_well_made_document_has_no_findings():
    r = audit_docx(save(good_docx()))
    assert r.findings == [], [f["title"] for f in r.findings]
    assert (
        r.summary["verdict"] == "no_automated_problems"
        and r.summary["facts"]["language"] == "en-US"
    )
    assert "person still needs to review" in r.summary["caveat"]


def test_each_word_defect_is_found_with_a_plain_fix():
    d = (
        Document()
    )  # no title, headings skip a level, a picture with no description, a table with no header row
    d.add_heading("Report", 1)
    d.add_heading("Skipped", 3)
    d.add_picture(io.BytesIO(png()), width=Inches(1))
    t = d.add_table(rows=3, cols=2)
    t.cell(0, 0).text = "Quarter"
    r = audit_docx(save(d))
    assert ids(r) == {
        "docx:no-title",
        "docx:heading-skip",
        "docx:image-no-alt",
        "docx:table-no-header",
    }
    by = {f["rule_id"]: f for f in r.findings}
    assert (
        by["docx:image-no-alt"]["severity"] == "serious" and by["docx:image-no-alt"]["needs_human"]
    )
    assert "View Alt Text" in by["docx:image-no-alt"]["how_to_fix"] and by["docx:image-no-alt"][
        "wcag"
    ] == ["1.1.1"]
    assert "Image 1" in by["docx:image-no-alt"]["examples"][0]["where"]
    assert "Heading 3 comes after Heading 1" in by["docx:heading-skip"]["examples"][0]["where"]
    assert "Header Row" in by["docx:table-no-header"]["how_to_fix"]
    sev = [f["severity"] for f in r.findings]
    assert sev == sorted(sev, key=doc_rules.SEVERITIES.index)  # worst first


@pytest.mark.parametrize(
    ("alt", "rule"),
    [
        ("photo1.jpg", "docx:image-filename-alt"),
        ("Picture 3", "docx:image-filename-alt"),
        ("", "docx:image-no-alt"),
    ],
)
def test_alt_text_that_is_only_a_file_name_or_a_generic_label_counts_as_missing(alt, rule):
    d = good_docx()
    d.inline_shapes[0]._inline.docPr.set("descr", alt)
    assert ids(audit_docx(save(d))) == {rule}


def test_a_picture_marked_decorative_needs_no_description():
    d = good_docx()
    dp = d.inline_shapes[0]._inline.docPr
    dp.set("descr", "")
    dp.append(parse_xml(DECORATIVE))
    assert audit_docx(save(d)).findings == []


def test_a_table_with_the_header_row_ticked_passes_and_merged_cells_are_flagged():
    d = good_docx()
    d.tables[0].cell(0, 0).merge(d.tables[0].cell(0, 1))
    r = audit_docx(save(d))
    assert ids(r) == {"docx:table-merged"} and r.findings[0]["needs_human"]


def test_headings_are_found_by_style_even_when_the_style_is_built_on_a_heading():
    d = Document()
    d.core_properties.title = "T"
    s = d.styles.add_style("My section", 1)
    s.base_style = d.styles["Heading 2"]
    d.add_paragraph("Intro", style="My section")
    d.add_paragraph("word " * 400)
    r = audit_docx(save(d))
    assert "docx:no-headings" not in ids(r) and r.summary["facts"]["headings"] == 1


def test_a_long_document_with_no_headings_is_flagged_and_the_threshold_is_a_setting():
    d = Document()
    d.core_properties.title = "T"
    d.add_paragraph("word " * 400)
    data = save(d)
    assert ids(audit_docx(data)) == {"docx:no-headings"}
    assert audit_docx(data, OfficeChecks(long_document_words=1000)).findings == []


def test_hand_made_lists_are_found_and_real_lists_are_not():
    d = good_docx()
    for t in ("• first", "• second", "• third"):
        d.add_paragraph(t)
    assert ids(audit_docx(save(d))) == {"docx:fake-list"}
    two = good_docx()
    for t in ("- one", "- two"):
        two.add_paragraph(t)
    assert audit_docx(save(two)).findings == []  # two lines is not a list by default...
    assert ids(audit_docx(save(two), OfficeChecks(fake_list_min_lines=2))) == {
        "docx:fake-list"
    }  # ...unless the owner says so
    real = good_docx()
    for t in ("• one", "• two", "• three"):
        p = real.add_paragraph(t)
        p._p.get_or_add_pPr().append(
            parse_xml(f'<w:numPr {nsdecls("w")}><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>')
        )
    assert audit_docx(save(real)).findings == []  # already formatted as a list


def test_blank_lines_used_for_spacing_are_a_minor_finding():
    d = good_docx()
    for _ in range(4):
        d.add_paragraph("")
    d.add_paragraph("after")
    r = audit_docx(save(d))
    assert ids(r) == {"docx:empty-paragraphs"} and r.findings[0]["severity"] == "minor"
    assert audit_docx(save(d), OfficeChecks(empty_paragraph_run=5)).findings == []


def test_links_that_say_click_here_or_show_an_address_are_found():
    d = good_docx()
    p = d.add_paragraph()
    for text in ("click here", "https://example.com/a", "the annual report"):
        p._p.append(
            parse_xml(
                f'<w:hyperlink {nsdecls("w")} w:anchor="x"><w:r><w:t>{text}</w:t></w:r></w:hyperlink>'
            )
        )
    r = audit_docx(save(d))
    f = r.findings[0]
    assert (
        ids(r) == {"docx:link-text"}
        and f["count"] == 2
        and "annual report" not in str(f["examples"])
    )


def test_text_boxes_and_floating_pictures_are_flagged_for_a_person():
    d = good_docx()
    p = d.add_paragraph("Before")
    p._p.append(
        parse_xml(
            f"<w:r {nsdecls('w')}><w:pict><w:txbxContent><w:p><w:r><w:t>Boxed words</w:t></w:r></w:p></w:txbxContent></w:pict></w:r>"
        )
    )
    r = audit_docx(save(d))
    assert (
        ids(r) == {"docx:floating-content"}
        and r.findings[0]["needs_human"]
        and "Boxed words" in r.findings[0]["examples"][0]["where"]
    )


def test_a_missing_or_x_none_language_is_reported():
    data = save(good_docx())
    stripped = patch_zip(data, {"word/styles.xml": lambda x: re.sub(r"<w:lang [^>]*/>", "", x)})
    assert ids(audit_docx(stripped)) == {"docx:no-language"}
    xnone = patch_zip(
        data,
        {
            "word/styles.xml": lambda x: re.sub(
                r'<w:lang w:val="[^"]*"', '<w:lang w:val="x-none"', x
            )
        },
    )
    assert ids(audit_docx(xnone)) == {"docx:no-language"}
    assert audit_docx(data).findings == []


def test_pages_are_estimated_from_the_words_because_the_stored_count_is_unreliable():
    d = good_docx(words=1200)
    data = save(d)
    pages, declared = estimate_pages(data, 400)
    assert declared == 1 and 3 <= pages <= 4  # the template says 1 page; the text says about 3
    assert estimate_pages(data, 100)[0] > pages  # the words-per-page setting drives it
    assert audit_docx(data).summary["facts"]["pages_are_estimated"] is True


# --- PowerPoint -----------------------------------------------------------------------------------------------------------------------


def good_pptx() -> Presentation:
    p = Presentation()
    p.core_properties.title = "Quarterly deck"
    for i, title in enumerate(("Welcome", "Results")):
        s = p.slides.add_slide(p.slide_layouts[5])
        s.shapes.title.text = title
        tb = s.shapes.add_textbox(PI(1), PI(2), PI(5), PI(1))
        tb.text_frame.text = f"Slide {i + 1} body text"
        tb.text_frame.paragraphs[0].runs[0].font.size = Pt(20)
    pic = p.slides[1].shapes.add_picture(io.BytesIO(png()), PI(1), PI(3))
    pic._element.nvPicPr.cNvPr.set("descr", "A red bar showing revenue for the quarter")
    return p


def spb(p) -> bytes:
    b = io.BytesIO()
    p.save(b)
    return b.getvalue()


def test_a_well_made_presentation_has_no_findings():
    r = audit_pptx(spb(good_pptx()))
    assert r.findings == [], [f["title"] for f in r.findings]
    f = r.summary["facts"]
    assert f["slides"] == 2 and f["slides_without_title"] == 0 and f["language"]


def test_untitled_slides_and_file_name_alt_text_are_found_with_slide_numbers():
    p = Presentation()
    s = p.slides.add_slide(p.slide_layouts[5])
    s.shapes.title.text = "Hello"
    s2 = p.slides.add_slide(p.slide_layouts[6])  # blank layout: no title
    s2.shapes.add_picture(
        io.BytesIO(png()), PI(1), PI(1)
    )  # PowerPoint-style: alt text is the file name
    r = audit_pptx(spb(p))
    by = {f["rule_id"]: f for f in r.findings}
    assert {"pptx:slide-no-title", "pptx:image-filename-alt", "pptx:no-title"} <= set(by)
    assert (
        by["pptx:slide-no-title"]["pages"] == [2]
        and by["pptx:slide-no-title"]["severity"] == "serious"
    )
    assert by["pptx:image-filename-alt"]["pages"] == [2]
    assert (
        "Outline View" in by["pptx:slide-no-title"]["how_to_fix"]
        and r.summary["facts"]["slides_without_title"] == 1
    )


def test_a_picture_with_no_description_at_all_and_a_decorative_one():
    p = good_pptx()
    pic = p.slides[1].shapes.add_picture(io.BytesIO(png()), PI(4), PI(3))
    pic._element.nvPicPr.cNvPr.attrib.pop("descr", None)
    assert ids(audit_pptx(spb(p))) == {"pptx:image-no-alt"}
    pic._element.nvPicPr.cNvPr.append(parse_xml(DECORATIVE))
    assert audit_pptx(spb(p)).findings == []


def test_duplicate_titles_and_the_title_not_being_read_first():
    p = good_pptx()
    p.slides[1].shapes.title.text = "Welcome"  # the same as slide 1
    tree = p.slides[0].shapes._spTree
    title = p.slides[0].shapes.title._element
    tree.remove(title)
    tree.append(title)  # the last shape in the file is read last
    r = audit_pptx(spb(p))
    assert ids(r) == {"pptx:duplicate-titles", "pptx:title-not-first"}
    by = {f["rule_id"]: f for f in r.findings}
    assert (
        by["pptx:title-not-first"]["pages"] == [1]
        and "Selection Pane" in by["pptx:title-not-first"]["how_to_fix"]
    )


def test_tables_need_a_header_row_and_charts_need_a_description():
    p = good_pptx()
    s = p.slides[1]
    t = s.shapes.add_table(3, 2, PI(1), PI(4), PI(4), PI(1)).table
    t.first_row = False
    cd = CategoryChartData()
    cd.categories, _ = ["Q1", "Q2"], cd.add_series("Revenue", (1, 2))
    s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, PI(1), PI(5), PI(4), PI(2), cd)
    r = audit_pptx(spb(p))
    assert (
        ids(r) == {"pptx:table-no-header", "pptx:chart-no-alt"}
        and r.summary["facts"]["charts"] == 1
        and r.summary["facts"]["tables"] == 1
    )


def test_very_small_text_is_found_and_the_size_is_a_setting():
    p = good_pptx()
    run = p.slides[0].shapes[1].text_frame.paragraphs[0].runs[0]
    run.font.size = Pt(8)
    data = spb(p)
    r = audit_pptx(data)
    assert ids(r) == {"pptx:small-text"} and "8 pt" in r.findings[0]["examples"][0]["where"]
    assert audit_pptx(data, OfficeChecks(min_font_size_pt=6)).findings == []


def test_links_that_say_here_and_audio_or_video_are_found():
    p = good_pptx()
    run = p.slides[0].shapes[1].text_frame.paragraphs[0].runs[0]
    run.text = "here"
    run.hyperlink.address = "https://example.com/"
    data = spb(p)
    assert ids(audit_pptx(data)) == {"pptx:link-text"}
    video = (
        '<p:nvPr><a:videoFile xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" r:link="rId9" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"/></p:nvPr>'
    )
    # the marker goes in the picture's own properties, where PowerPoint puts it
    with_video = patch_zip(
        spb(good_pptx()),
        {
            "ppt/slides/slide2.xml": lambda x: re.sub(
                r"(<p:nvPicPr>.*?)<p:nvPr/>", lambda m: m.group(1) + video, x, count=1, flags=re.S
            )
        },
    )
    assert "pptx:media" in ids(audit_pptx(with_video))


def test_a_presentation_with_no_language_anywhere_is_reported():
    data = spb(good_pptx())
    edits = {
        n: (lambda x: re.sub(r' lang="[^"]*"', "", x))
        for n in ("ppt/presentation.xml", "ppt/slides/slide1.xml", "ppt/slides/slide2.xml")
    }
    r = audit_pptx(patch_zip(data, edits))
    assert "pptx:no-language" in ids(r)


def test_slides_are_numbered_in_presentation_order_not_file_order():
    p = good_pptx()
    p.slides.add_slide(p.slide_layouts[6])  # slide3.xml: untitled
    ids_el = p.slides._sldIdLst
    last = ids_el[-1]
    ids_el.remove(last)
    ids_el.insert(0, last)  # the untitled slide is now first
    r = audit_pptx(spb(p))
    assert {f["rule_id"]: f for f in r.findings}["pptx:slide-no-title"]["pages"] == [1]


# --- the catalog, and hostile input ------------------------------------------------------------------------------------------------


def test_every_check_has_plain_text_a_real_wcag_criterion_and_nothing_is_orphaned():
    known = set(get_registry().criteria)
    for rid in doc_rules.ooxml_rule_ids():
        t = doc_rules.lookup_ooxml(rid)
        assert (
            t.severity in doc_rules.SEVERITIES
            and len(t.title) > 10
            and len(t.why) > 40
            and len(t.fix) > 20
        ), rid
        assert set(t.wcag) <= known, (rid, set(t.wcag) - known)
    src = "".join(
        (Path(__file__).parents[3] / "workers/documents/a11y_documents" / f).read_text()
        for f in ("docx_audit.py", "pptx_audit.py")
    )
    used_in_code = set(re.findall(r'"((?:docx|pptx):[a-z-]+)"', src))
    assert used_in_code == set(
        doc_rules.ooxml_rule_ids()
    )  # every check we make is explained, and every explanation is used


def test_damaged_or_malicious_files_are_the_customers_fault_and_never_crash():
    good = save(good_docx())
    for bad in (
        b"not a zip at all",
        patch_zip(good, {"word/document.xml": lambda x: "<w:document><broken"}),
        patch_zip(
            good,
            {
                "word/document.xml": lambda x: (
                    '<?xml version="1.0"?><!DOCTYPE a [<!ENTITY x "y">]><a>&x;</a>'
                )
            },
        ),
    ):
        with pytest.raises(AuditError) as e:
            audit_docx(bad)
        assert e.value.code == "corrupt" and e.value.customer_fault
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
    with pytest.raises(AuditError) as e:
        audit_docx(out.getvalue())  # a zip with no document in it
    assert e.value.code == "corrupt"
    with pytest.raises(AuditError):
        audit_pptx(good)  # a Word file handed to the PowerPoint checks


# --- the whole flow through the API -----------------------------------------------------------------------------------------------


async def audit_via_api(client, org, user, name, data):
    did = await uploaded(client, org, user, name, data)
    assert await scan(org, did) == "CLEAN"
    h = auth(org, user)
    a = await client.post(f"/documents/{did}/audits", headers=h)
    assert a.status_code == 202, a.text
    assert await audit_task.run_audit(org, uuid.UUID(a.json()["id"])) == "SUCCEEDED"
    return (
        did,
        (await client.get(f"/documents/{did}/audits/{a.json()['id']}", headers=h)).json(),
        a.json(),
    )


async def test_a_word_file_is_uploaded_scanned_audited_and_charged_by_its_estimated_pages(client):
    org, user, _ = await make_org(plan="GROWTH")
    d = good_docx(words=1200)
    d.inline_shapes[0]._inline.docPr.set("descr", "")  # one defect, so there is something to read
    did, got, audit = await audit_via_api(client, org, user, "report.docx", save(d))
    doc = await row(did)
    assert (
        doc["kind"] == "docx" and 3 <= doc["page_count"] <= 4
    )  # estimated from the text at upload
    assert audit["pages"] == doc["page_count"] and await used(org, PAGES) == doc["page_count"]
    assert audit["standard"] == "DOCX_A11Y" and got["standard"] == "DOCX_A11Y"
    assert (
        got["status"] == "SUCCEEDED" and got["summary"]["standard"] == "Word accessibility checks"
    )
    f = {x["rule_id"]: x for x in got["findings"]}
    assert (
        set(f) == {"docx:image-no-alt"}
        and f["docx:image-no-alt"]["how_to_fix"]
        and got["summary"]["facts"]["images"] == 1
    )


async def test_a_powerpoint_file_reports_slide_numbers_and_is_charged_by_slides(client):
    org, user, _ = await make_org(plan="GROWTH")
    p = good_pptx()
    p.slides.add_slide(p.slide_layouts[6])
    did, got, audit = await audit_via_api(client, org, user, "deck.pptx", spb(p))
    doc = await row(did)
    assert audit["standard"] == "PPTX_A11Y"
    assert doc["page_count"] == 3 and audit["pages"] == 3 and await used(org, PAGES) == 3
    assert {x["rule_id"]: x for x in got["findings"]}["pptx:slide-no-title"]["pages"] == [3]
    assert (
        got["summary"]["standard"] == "PowerPoint accessibility checks"
        and got["summary"]["facts"]["slides"] == 3
    )


async def test_the_thresholds_are_admin_settings_per_organisation(client):
    org, user, _ = await make_org(plan="GROWTH")
    other, ouser, _ = await make_org(plan="GROWTH")
    p = good_pptx()
    p.slides[0].shapes[1].text_frame.paragraphs[0].runs[0].font.size = Pt(8)
    data = spb(p)
    _, first, _ = await audit_via_api(client, org, user, "a.pptx", data)
    assert "pptx:small-text" in {x["rule_id"] for x in first["findings"]}
    await put_setting("documents.office_checks", Scope.ORG, str(org), min_font_size_pt=6)
    _, relaxed, _ = await audit_via_api(client, org, user, "b.pptx", data)
    assert relaxed["findings"] == []
    _, strict, _ = await audit_via_api(
        client, other, ouser, "c.pptx", data
    )  # another organisation is unaffected
    assert "pptx:small-text" in {x["rule_id"] for x in strict["findings"]}


async def test_word_files_can_be_fixed_but_a_persons_review_stays_pdf_only(client):
    org, user, _ = await make_org(plan="GROWTH")
    did, _, _ = await audit_via_api(client, org, user, "a.docx", save(good_docx()))
    h = auth(org, user)
    r = await client.get(f"/documents/{did}/fix", headers=h)
    assert r.status_code == 200 and r.json()["structure"]["kind"] == "docx"  # ADR 0026
    r = await client.post(f"/documents/{did}/reviews", headers=h, json={"consent": True})
    assert r.status_code == 422 and r.json()["code"] == "unsupported_kind"


async def test_an_epub_still_cannot_be_audited(client):
    org, user, _ = await make_org(plan="GROWTH")
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", "<c/>")
    did = await uploaded(client, org, user, "b.epub", out.getvalue())
    assert await scan(org, did) == "CLEAN"
    r = await client.post(f"/documents/{did}/audits", headers=auth(org, user))
    assert (
        r.status_code == 422
        and r.json()["code"] == "unsupported_kind"
        and "EPUB" in r.json()["detail"]
    )
    assert sql
