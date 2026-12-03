"""The cropped, outlined screenshot of a problem that goes into reports: same crop rules as the Fix Workbench, never page-wide."""

import base64
import io

import pytest
from a11y_documents import shots
from a11y_documents.data import Example
from a11y_documents.docx_check import check_docx
from a11y_documents.docx_export import audit_docx
from a11y_documents.pdf import render_pdf_ua
from a11y_documents.registry import render_html
from a11y_documents.samples import sample_audit_data
from a11y_documents.verapdf import runner_available, validate_pdf_ua
from PIL import Image

RED = (176, 0, 32)


def page(w=1280, h=1000, colour=(240, 240, 240)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), colour).save(buf, "JPEG", quality=90)
    return buf.getvalue()


def decode(s: shots.Shot) -> Image.Image:
    return Image.open(io.BytesIO(base64.b64decode(s.b64))).convert("RGB")


def test_a_small_element_gets_a_zoomed_crop_not_the_whole_page():
    s = shots.crop(page(), {"x": 600, "y": 400, "w": 100, "h": 40})
    assert s and (s.w, s.h) == (480, 270)  # the minimum crop, like the workbench
    assert decode(s).size == (480, 270)


def test_the_outline_surrounds_the_element_and_leaves_its_inside_alone():
    s = shots.crop(page(), {"x": 600, "y": 400, "w": 100, "h": 40})
    img = decode(s)
    # The crop is centred on the element: it starts at (600 - 190, 400 - 115) = (410, 285).
    ex, ey = 600 - 410, 400 - 285
    px = img.getpixel
    assert (
        px((ex - 4, ey + 20)) != (240, 240, 240) and abs(px((ex - 4, ey + 20))[0] - RED[0]) < 40
    )  # red ring
    assert (
        px((ex + 50, ey + 20)) == (240, 240, 240)
        or max(abs(a - 240) for a in px((ex + 50, ey + 20))) < 6
    )  # inside untouched


def test_a_big_element_is_cropped_to_itself_plus_padding_and_clamped_to_the_page():
    s = shots.crop(page(), {"x": 0, "y": 0, "w": 1000, "h": 800})
    assert s and s.w <= shots.MAX_W
    assert s.w / s.h > 1  # still the shape of the element, not a thin strip


def test_hidden_and_below_the_saved_part_have_no_picture():
    assert shots.crop(page(), None) is None
    assert shots.crop(page(), {"x": 10, "y": 10, "w": 0, "h": 0}) is None  # not rendered
    assert shots.crop(page(), {"x": 2000, "y": 10, "w": 50, "h": 50}) is None  # off to the right
    assert (
        shots.crop(page(h=1000), {"x": 10, "y": 1500, "w": 50, "h": 50}) is None
    )  # below what was saved
    assert shots.crop(b"not an image", {"x": 1, "y": 1, "w": 5, "h": 5}) is None


def test_an_output_is_never_wider_than_the_limit():
    s = shots.crop(page(w=3000, h=2000), {"x": 100, "y": 100, "w": 2500, "h": 1500})
    assert s and s.w <= shots.MAX_W and decode(s).size == (s.w, s.h)


def _with_shot():
    d = sample_audit_data()
    s = shots.crop(page(), {"x": 600, "y": 400, "w": 100, "h": 40})
    ex = d.clusters[0].examples[0]
    d.clusters[0].examples[0] = Example(
        **{
            **ex.model_dump(),
            "shot_b64": s.b64,
            "shot_w": s.w,
            "shot_h": s.h,
            "shot_alt": shots.alt(ex.page),
        }
    )
    return d


def test_the_pdf_shows_the_picture_with_its_alternative_text_and_stays_pdf_ua():
    html = render_html("audit_report", _with_shot())
    assert "data:image/jpeg;base64," in html and 'alt="Screenshot of ' in html
    assert "The outlined area is the element with the problem." in html
    assert render_pdf_ua(html).startswith(
        b"%PDF"
    )  # the PDF/UA gate in tests (see test_reports_core) covers veraPDF


def test_the_picture_is_not_page_wide_in_the_pdf_or_word():
    html = render_html("audit_report", _with_shot())
    assert "max-width: 95mm" in html or "width: 95mm" in html
    doc = audit_docx(_with_shot())
    shape = doc.inline_shapes[0]
    assert shape.width.mm <= 100 and shape._inline.docPr.get("descr", "").startswith(
        "Screenshot of "
    )
    buf = io.BytesIO()
    doc.save(buf)
    assert check_docx(buf.getvalue()) == []


@pytest.mark.skipif(not runner_available(), reason="veraPDF not available")
def test_a_pdf_with_pictures_passes_pdf_ua():
    r = validate_pdf_ua(render_pdf_ua(render_html("audit_report", _with_shot())))
    assert r.compliant, r.summary()
