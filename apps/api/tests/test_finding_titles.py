"""Finding titles and picture descriptions in reports: words a person can read, never an engine's identifier."""

import re

from a11y_core.finding_titles import looks_raw, plain_title, report_title
from a11y_core.rules import get_registry
from a11y_documents import shots
from a11y_web_audit.normalise import normalise

REG = get_registry()
HTMLCS_CODE = "WCAG2AA.Principle3.Guideline3_2.3_2_2.H32.2"


def element():
    return {
        "xpath": "/html[1]/body[1]/form[1]",
        "css": "form",
        "tag": "form",
        "html": "<form>",
        "rect": None,
    }


def raw(engine, rule_id, help_text, message):
    return {
        "engine": engine,
        "rule_id": rule_id,
        "kind": "violation",
        "impact": "serious",
        "sc": ["3.2.2"],
        "message": message,
        "help": help_text,
        "element": element(),
        "best_practice": False,
    }


def test_the_two_rules_that_printed_as_identifiers_are_now_in_the_library():
    assert REG.canonical_for("htmlcs", "H32.2").title == "A form needs a submit button"
    assert REG.canonical_for("ibm", "form_submit_button_exists").id == "form-submit-button"
    assert REG.canonical_for("ibm", "form_label_unique").id == "form-label-unique"
    # one defect from two engines is one finding
    out = normalise(
        [
            raw("htmlcs", "H32.2", HTMLCS_CODE, "This form does not contain a submit button."),
            raw(
                "ibm",
                "form_submit_button_exists",
                "fail_no_submit",
                "The form has no submit button",
            ),
        ],
        REG,
        ran_ok={"axe", "ibm", "htmlcs"},
    )
    assert [f.title for f in out] == ["A form needs a submit button"]


def test_an_unmapped_engine_rule_gets_a_sentence_not_its_identifier():
    msg = "Page has no landmark for the main content. Add a main element."
    t = plain_title("ibm", "some_unknown_rule", "fail_some_unknown", msg)
    assert t == "Page has no landmark for the main content" and not looks_raw(t)
    # no usable message: the identifier's words, without the engine's prefix
    assert plain_title("ibm", "x", "fail_label_not_unique", "") == "Label not unique"
    assert plain_title("htmlcs", "H99.9", HTMLCS_CODE, "") == "HTML_CodeSniffer check H99.9"
    # an axe-style help sentence is kept as it is
    assert (
        plain_title("axe", "r", "Elements must have sufficient color contrast", "x")
        == "Elements must have sufficient color contrast"
    )


def test_a_stored_title_that_is_an_identifier_is_repaired_at_report_time():
    assert report_title(REG, "htmlcs:H32.2", HTMLCS_CODE, "") == "A form needs a submit button"
    assert (
        report_title(REG, "ibm:form_label_unique", "fail_label_not_unique", "")
        == "Form fields that look alike need labels that tell them apart"
    )
    assert (
        report_title(
            REG, "ibm:not_mapped_yet", "fail_not_mapped", "Something readable is wrong here."
        )
        == "Something readable is wrong here"
    )
    # a library rule and an ordinary title are left alone
    assert (
        report_title(REG, "image-alt", "Images need a text alternative", "")
        == "Images need a text alternative"
    )


def test_no_title_the_library_can_produce_is_an_identifier():
    for cr in REG.canonical.values():
        assert not looks_raw(cr.title), cr.id
        assert not re.search(r"[a-z]_[a-z]", cr.title), cr.id


def test_the_picture_description_says_what_is_outlined_and_what_is_wrong():
    a = shots.alt(
        "https://orjur.com/",
        "Form fields need a label",
        "Form element must have a label. Fix any of the following.",
    )
    assert a.startswith("Screenshot of https://orjur.com/, cropped around the outlined element.")
    assert "Problem: Form fields need a label." in a and "Form element must have a label." in a
    assert len(a) <= shots.MAX_ALT


def test_two_different_problems_on_one_page_get_different_descriptions():
    one = shots.alt("https://orjur.com/", "Form fields need a label", "")
    two = shots.alt(
        "https://orjur.com/",
        "Text needs sufficient contrast with its background",
        "Contrast is 2.1:1",
    )
    assert one != two and "contrast" in two.lower()


def test_a_long_message_is_cut_at_a_word_and_the_description_stays_short():
    long = "Element has insufficient color contrast of " + "very " * 80 + "low"
    a = shots.alt(
        "https://orjur.com/accessibility",
        "Text needs sufficient contrast with its background",
        long,
    )
    assert len(a) <= shots.MAX_ALT and "  " not in a and not a.endswith(" ")


def test_without_a_title_the_description_still_names_the_page():
    assert (
        shots.alt("https://orjur.com/")
        == "Screenshot of https://orjur.com/, cropped around the outlined element."
    )
