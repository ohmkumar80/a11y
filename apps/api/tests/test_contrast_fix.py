# ruff: noqa: F811
"""Colour-contrast fixes worked out from what the scanner measured on the page (no model, no guessing)."""

import random
import uuid

import pytest
from a11y_web_audit.fixes import contrast as c
from a11y_web_audit.fixes.ladder import REASONS, suggest
from a11y_web_audit.normalise import normalise
from a11y_web_audit.tasks import run_fix

from .conftest import make_org, sql  # noqa: F401
from .test_billing import auth  # noqa: F401
from .test_code_fix_api import _reset_policy, finding, scanned  # noqa: F401
from .test_scans_api import _cfg_reset, dev, high_ports, site  # noqa: F401


def paint(fg, bg, size=16, weight=400, solid=True, text="Hello"):
    return {"fg": fg, "bg": bg, "bg_solid": solid, "size_px": size, "weight": weight, "text": text}


# --- the arithmetic -----------------------------------------------------------------------------------------------------


def test_the_contrast_formula_matches_the_published_values():
    assert round(c.ratio((0, 0, 0), (255, 255, 255)), 2) == 21.0
    assert round(c.ratio((255, 255, 255), (255, 255, 255)), 2) == 1.0
    assert round(c.ratio((119, 119, 119), (255, 255, 255)), 2) == 4.48  # #777 just fails
    assert round(c.ratio((118, 118, 118), (255, 255, 255)), 2) == 4.54  # #767676 just passes


def test_what_counts_as_large_text():
    assert c.required_ratio(16, 400) == 4.5
    assert c.required_ratio(24, 400) == 3.0
    assert c.required_ratio(18.66, 700) == 3.0 and c.required_ratio(18.66, 400) == 4.5
    assert c.required_ratio(14, 700) == 4.5


def test_the_fix_for_the_pale_grey_on_white_is_the_nearest_grey_that_passes():
    f = c.work_out(paint("#bbbbbb", "#ffffff"), "body > p")
    assert f.new_colour == "#757575" and f.new_ratio >= 4.5
    assert "color: #757575" in f.css and f.css.startswith("body > p {")
    assert "#bbbbbb" in f.explanation and "#ffffff" in f.explanation
    assert any("background to" in n for n in f.notes)  # the other way round is offered too
    assert all(ok for _, ok, _ in f.checks)


def test_a_suggested_colour_always_passes_whatever_the_colours_are():
    rng = random.Random(7)  # noqa: S311  (seeded test inputs, not security)
    for _ in range(400):
        fg = tuple(rng.randrange(256) for _ in range(3))
        bg = tuple(rng.randrange(256) for _ in range(3))
        need = rng.choice([3.0, 4.5])
        new = c.nearest_passing(fg, bg, need)
        assert new is not None, (fg, bg, need)
        assert c.ratio(new, bg) >= need, (fg, bg, need, new)


def test_the_hue_is_kept_and_only_the_lightness_changes():
    new = c.parse_hex(c.work_out(paint("#d9a0a0", "#ffffff"), "p").new_colour)
    import colorsys

    h0 = colorsys.rgb_to_hls(*(v / 255 for v in c.parse_hex("#d9a0a0")))[0]
    h1 = colorsys.rgb_to_hls(*(v / 255 for v in new))[0]
    assert abs(h0 - h1) < 0.02  # still a pink, only darker


@pytest.mark.parametrize(
    "p,reason",
    [
        (
            paint("#bbbbbb", "#ffffff", solid=False),
            "background_not_solid",
        ),  # on a picture or gradient
        (paint("#555555", "#ffffff"), "measured_ok"),  # it already passes on what we measured
        (paint("#8a8a8a", "#ffffff", size=30), "measured_ok"),  # large text only needs 3 to 1
        (paint("red", "#ffffff"), "not_reproducible"),  # not a colour we can read
    ],
)
def test_when_a_colour_fix_cannot_be_worked_out_the_reason_is_specific(p, reason):
    with pytest.raises(c.NoContrastFix) as e:
        c.work_out(p, "p")
    assert e.value.reason == reason and (reason in REASONS or reason == "not_reproducible")


def test_older_findings_still_work_when_the_engines_message_carries_the_colours():
    msg = "Element has insufficient color contrast of 1.9 (foreground color: #bbbbbb, background color: #ffffff, font size: 12.0pt (16px), font weight: normal). Expected contrast ratio of 4.5:1"
    p = c.from_message(msg)
    assert p and p["fg"] == "#bbbbbb" and p["size_px"] == 16.0
    assert (
        c.from_message("Text contrast of 3.07 with its background is less than the WCAG AA minimum")
        is None
    )


# --- the scanner records it, and drops what is not on screen ------------------------------------------------------------


def raw(engine, rule, el, kind="violation"):
    return {
        "engine": engine,
        "rule_id": rule,
        "kind": kind,
        "impact": "serious",
        "sc": ["1.4.3"],
        "message": "m",
        "element": el,
    }


def el(tag="span", rect=None, p=None):
    return {
        "xpath": f"/html[1]/body[1]/{tag}[1]",
        "css": f"body > {tag}",
        "tag": tag,
        "type": None,
        "html": f"<{tag}>",
        "rect": rect or {"x": 1, "y": 1, "w": 50, "h": 20},
        "paint": p,
    }


def test_a_contrast_finding_keeps_what_was_measured_and_other_findings_do_not():
    from a11y_core.rules import get_registry

    f = normalise(
        [raw("axe", "color-contrast", el(p=paint("#bbbbbb", "#ffffff")))],
        get_registry(),
        ran_ok={"axe"},
    )
    assert [x.canonical_rule_id for x in f] == ["color-contrast"] and f[0].evidence["paint"][
        "fg"
    ] == "#bbbbbb"
    g = normalise(
        [raw("axe", "image-alt", el("img", p=paint("#000000", "#ffffff")))],
        get_registry(),
        ran_ok={"axe"},
    )
    assert g and g[0].evidence == {}


def test_a_contrast_finding_on_something_that_is_not_shown_is_dropped():
    from a11y_core.rules import get_registry

    hidden = el("option", rect={"x": 0, "y": 0, "w": 0, "h": 0})
    shown = el("span")
    got = normalise(
        [
            raw("ibm", "text_contrast_sufficient", hidden),
            raw("htmlcs", "G18.Fail", hidden),
            raw("axe", "color-contrast", shown),
        ],
        get_registry(),
        ran_ok={"axe", "ibm", "htmlcs"},
    )
    contrast = [x for x in got if x.canonical_rule_id == "color-contrast"]
    assert [x.tag for x in contrast] == ["span"]  # the option inside a datalist is not a finding


# --- the ladder -----------------------------------------------------------------------------------------------------------


async def test_the_ladder_uses_the_measurements_and_never_calls_a_model():
    out = await suggest(
        None,  # no browser needed: nothing is re-scanned
        rule="color-contrast",
        title="Text needs sufficient contrast",
        criteria=["1.4.3"],
        message="m",
        original_html='<p style="color:#bbb">',
        complete=None,
        evidence={"paint": paint("#bbbbbb", "#ffffff")},
        css="body > p",
    )
    assert out.status == "READY" and out.rung == "measured" and out.attempts == 0
    assert "#757575" in out.fixed_html and all(x["passed"] for x in out.checks)


async def test_an_element_with_no_size_is_called_a_false_alarm_not_unreproducible():
    out = await suggest(
        None,
        rule="color-contrast",
        title="t",
        criteria=[],
        message="Text contrast of 3.07 with its background",
        original_html='<option value="Solicitor"></option>',
        complete=None,
        rect={"x": 0, "y": 0, "w": 0, "h": 0},
    )
    assert out.status == "NEEDS_REVIEW" and out.reason == "not_rendered"
    assert "false alarm" in REASONS["not_rendered"]


# --- the whole way: a real scan, then the fix ------------------------------------------------------------------------------


async def test_a_scanned_page_records_its_colours_and_the_fix_uses_them(client, site, dev):
    org, user, sid, h = await scanned(client, site)
    fid = await finding(client, h, sid, "color-contrast")
    ev = (await sql("SELECT evidence FROM scan_findings WHERE id=$1", uuid.UUID(fid)))[0][
        "evidence"
    ]
    import json

    paint_ = json.loads(ev)["paint"] if isinstance(ev, str) else ev["paint"]
    assert paint_["fg"] == "#bbbbbb" and paint_["bg"] == "#ffffff" and paint_["bg_solid"] is True
    fix = (await client.post(f"/scans/{sid}/findings/{fid}/fix", headers=h, json={})).json()
    assert await run_fix(org, uuid.UUID(fix["id"])) == "READY"
    got = (await client.get(f"/fixes/{fix['id']}", headers=h)).json()
    assert got["status"] == "READY" and got["rung"] == "measured" and got["model_id"] is None
    assert "color: #757575" in got["fixed_html"] and "#bbbbbb" in got["explanation"]
    assert not got["credit_used"]  # no AI credit is spent on arithmetic


async def test_two_elements_with_the_same_tag_but_different_colours_do_not_share_a_fix(
    client, site, dev
):
    org, user, sid, h = await scanned(client, site)
    fid = await finding(client, h, sid, "color-contrast")
    first = (await client.post(f"/scans/{sid}/findings/{fid}/fix", headers=h, json={})).json()
    await run_fix(org, uuid.UUID(first["id"]))
    # Pretend another finding has the identical tag: a cached copy would be wrong for it, so contrast is never reused.
    row = (await sql("SELECT input_hash FROM fix_suggestions WHERE id=$1", uuid.UUID(first["id"])))[
        0
    ]
    assert row["input_hash"]
    other = await sql(
        "SELECT id FROM scan_findings WHERE scan_id=$1 AND canonical_rule_id='color-contrast' AND id<>$2 LIMIT 1",
        sid,
        uuid.UUID(fid),
    )
    if other:
        again = (
            await client.post(f"/scans/{sid}/findings/{other[0]['id']}/fix", headers=h, json={})
        ).json()
        assert again["status"] == "PENDING" and not again["from_cache"]


async def test_a_tag_cut_short_by_the_scanner_still_gets_its_colour_fix():
    """The scanner keeps only the first 300 characters of a tag, so one with a long inline style arrives cut in the middle.
    A colour fix needs the measurements, not the tag, so it must not stop at 'we could not read this tag'."""
    out = await suggest(
        None,
        rule="color-contrast",
        title="t",
        criteria=[],
        message="m",
        original_html='<a href="/register" style="background: linear-gradient(135deg, rgb(212, 175, 55), rgb(184, 134, 11)); color: rgb(0, 0, 0); padding: 16px 44p',
        complete=None,
        evidence={"paint": paint("#94a3b8", "#f8fafc", size=11.5, weight=600)},
        css="html > body > a:nth-of-type(1)",
    )
    assert out.status == "READY" and out.rung == "measured"
    assert "color:" in out.fixed_html
