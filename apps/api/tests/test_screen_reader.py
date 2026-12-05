"""Screen reader capture and the checks by code (ADR 0037, US-384 to US-386): unit tests on hand-made transcripts, and the real
thing against two fixture pages (one with deliberate problems, one well made)."""

import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from a11y_core.settings import get_settings
from a11y_web_audit.scanner import ScanOptions, scan_site
from a11y_web_audit.sr_checks import run_checks

PAGES = Path(__file__).resolve().parents[3] / "fixtures/pages"


def step(i, phrase, kind="start", **kw):
    return {"i": i, "phrase": phrase, "kind": kind, **kw}


R = lambda x, y, w, h: {"x": x, "y": y, "w": w, "h": h}  # noqa: E731


def types(res):
    return sorted(a["type"] for a in res.anomalies)


def test_unnamed_controls_and_images_are_found_with_their_success_criteria():
    steps = [
        step(0, "button", role="button", name="", xpath="/html[1]/body[1]/button[1]", tag="button"),
        step(1, "image", role="image", name="", xpath="/html[1]/body[1]/img[1]", tag="img"),
        step(2, "textbox", role="textbox", name="", xpath="/html[1]/body[1]/input[1]", tag="input"),
        step(3, "link, Home", role="link", name="Home", xpath="/html[1]/body[1]/a[1]", tag="a"),
    ]
    res = run_checks(steps, [])
    by = {a["tag"]: a for a in res.anomalies}
    assert types(res) == ["unnamed_control"] * 3
    assert by["button"]["sc"] == ["4.1.2"] and by["img"]["sc"] == ["1.1.1"]
    assert by["input"]["sc"] == ["1.3.1", "3.3.2", "4.1.2"]
    assert all(a["severity"] == "serious" for a in res.anomalies)


def test_generic_names_file_names_and_label_in_name():
    steps = [
        step(
            0,
            "link, click here",
            role="link",
            name="click here",
            label_text="click here",
            xpath="/a[1]",
            tag="a",
        ),
        step(
            1, "image, DSC_1234.jpg", role="image", name="DSC_1234.jpg", xpath="/img[1]", tag="img"
        ),
        step(
            2, "link, Basket", role="link", name="Basket", label_text="Cart", xpath="/a[2]", tag="a"
        ),
        step(
            3,
            "button, Search the shop",
            role="button",
            name="Search the shop",
            label_text="Search",
            xpath="/b[1]",
        ),
    ]
    res = run_checks(steps, [])
    assert types(res) == [
        "file_name_as_name",
        "generic_name",
        "name_mismatch",
    ]  # "Search" is inside "Search the shop"
    mismatch = next(a for a in res.anomalies if a["type"] == "name_mismatch")
    assert mismatch["sc"] == ["2.5.3"] and mismatch["shown"] == "Cart"


def test_visible_text_that_is_never_spoken_is_grouped_by_element_and_says_why():
    steps = [step(0, "paragraph", role="paragraph"), step(1, "Welcome to the shop", kind="text")]
    visible = [
        {"text": "Welcome to the shop", "xpath": "/p[1]", "tag": "p", "rect": R(0, 0, 100, 20)},
        {"text": "Free delivery on orders over fifty pounds", "xpath": "/p[2]", "tag": "p", "rect": R(0, 30, 100, 20), "aria_hidden": True},
        {"text": "£", "xpath": "/p[3]", "tag": "p", "rect": R(0, 60, 10, 10)},
    ]  # fmt: skip
    res = run_checks(steps, visible)
    assert types(res) == ["visible_not_spoken"]
    a = res.anomalies[0]
    assert (
        a["xpath"] == "/p[2]" and a["detail"]["reason"] == "hidden" and a["severity"] == "moderate"
    )
    assert "Free delivery" in a["shown"]


def test_a_reading_cut_short_does_not_flag_the_text_it_never_reached_but_keeps_the_other_checks():
    steps = [
        step(0, "button", kind="start", role="button", name="", xpath="/b[1]", tag="button"),
        step(1, "Welcome", kind="text"),
    ]
    footer = [
        {"text": f"Footer sentence number {i} on the page", "xpath": f"/f[{i}]", "tag": "p", "rect": R(0, 900 + i * 30, 100, 20)}
        for i in range(5)
    ]  # fmt: skip
    whole = run_checks(steps, footer)
    assert (
        types(whole).count("visible_not_spoken") == 5
    )  # a complete reading that skipped them: a real finding
    cut = run_checks(steps, footer, truncated=True)
    assert "visible_not_spoken" not in types(cut)  # a reading that stopped early never got there
    assert "unnamed_control" in types(cut)  # what was spoken is still checked


def test_visible_text_is_matched_against_whole_spoken_words_only():
    steps = [step(0, "paragraph", role="paragraph"), step(1, "Google 2025 results", kind="text")]
    visible = [
        {"text": "Go", "xpath": "/p[1]", "tag": "p", "rect": R(0, 0, 20, 20)},
        {"text": "5", "xpath": "/p[2]", "tag": "p", "rect": R(0, 30, 10, 20)},
        {"text": "Google 2025", "xpath": "/p[3]", "tag": "p", "rect": R(0, 60, 80, 20)},
    ]
    res = run_checks(steps, visible)
    assert sorted(a["xpath"] for a in res.anomalies) == [
        "/p[1]",
        "/p[2]",
    ]  # not hidden inside longer words


def test_text_that_is_part_of_a_control_name_counts_as_spoken():
    steps = [
        step(
            0,
            "button, Add to basket",
            role="button",
            name="Add to basket",
            xpath="/b[1]",
            tag="button",
        )
    ]
    visible = [
        {"text": "Add to basket", "xpath": "/b[1]", "tag": "button", "rect": R(0, 0, 80, 20)}
    ]
    assert run_checks(steps, visible).anomalies == []


def test_spoken_order_that_differs_from_the_visual_order():
    # B is spoken second but is shown wholly above A (same column), and C is spoken third but sits to the left of B on the same line.
    steps = [
        step(
            0,
            "Shown second",
            kind="text",
            shown=True,
            rect=R(10, 100, 200, 20),
            xpath="/p[1]",
            tag="p",
        ),
        step(
            1,
            "Shown first",
            kind="text",
            shown=True,
            rect=R(10, 50, 200, 20),
            xpath="/p[2]",
            tag="p",
        ),
        step(
            2,
            "Left of it",
            kind="text",
            shown=True,
            rect=R(10, 50, 100, 20),
            xpath="/p[3]",
            tag="p",
        ),
    ]
    steps[2]["rect"] = R(300, 50, 100, 20)  # to the right of B: reading left to right, that is fine
    assert types(run_checks(steps, [])) == ["order_mismatch"]
    steps[2]["rect"] = R(10, 50, 100, 20)
    steps[1]["rect"] = R(
        150, 50, 100, 20
    )  # B right of C and C spoken after: C is on B's start side, on the same line
    res = run_checks(steps, [])
    assert [a["detail"]["where"] for a in res.anomalies if a["type"] == "order_mismatch"] == [
        "above",
        "to the left of",
    ]
    assert res.anomalies[0]["sc"] == ["1.3.2", "2.4.3"]


def test_a_fixed_position_widget_is_left_out_of_the_order_check_but_not_the_name_checks():
    # A chat launcher is last in the page and drawn at the top, because it is fixed to the window. Where it is drawn says nothing about its place
    # in the reading order. A copy that is not fixed is still an order problem, and a fixed widget with no name is still a missing name.
    steps = [
        step(0, "Body text", kind="text", shown=True, rect=R(10, 300, 400, 20), xpath="/p[1]"),
        step(
            1,
            "button, Chat with us",
            kind="start",
            role="button",
            name="Chat with us",
            shown=True,
            rect=R(1100, 8, 120, 30),
            xpath="/div[1]/button[1]",
            tag="button",
        ),
    ]
    steps[1]["rect"] = R(10, 8, 120, 30)  # over the text column, so "above" would apply
    assert types(run_checks(steps, [])) == ["order_mismatch"]
    steps[1]["floating"] = True
    assert run_checks(steps, []).anomalies == []
    steps[1]["name"] = ""
    steps[1]["phrase"] = "button"
    assert types(run_checks(steps, [])) == ["unnamed_control"]


def test_two_columns_read_one_after_the_other_are_not_an_order_problem():
    steps = [
        step(0, "Column one, top", kind="text", shown=True, rect=R(10, 10, 200, 20), xpath="/a[1]"),
        step(
            1,
            "Column one, bottom",
            kind="text",
            shown=True,
            rect=R(10, 300, 200, 20),
            xpath="/a[2]",
        ),
        step(
            2, "Column two, top", kind="text", shown=True, rect=R(400, 10, 200, 20), xpath="/b[1]"
        ),
        step(
            3,
            "Column two, bottom",
            kind="text",
            shown=True,
            rect=R(400, 300, 200, 20),
            xpath="/b[2]",
        ),
    ]
    assert run_checks(steps, []).anomalies == []


def test_right_to_left_pages_mirror_the_line_rule():
    steps = [
        step(0, "first", kind="text", shown=True, rect=R(300, 10, 100, 20), xpath="/a[1]"),
        step(1, "second", kind="text", shown=True, rect=R(100, 10, 100, 20), xpath="/a[2]"),
    ]
    assert types(run_checks(steps, [])) == [
        "order_mismatch"
    ]  # left to right: the second is on the start side
    assert (
        run_checks(steps, [], rtl=True).anomalies == []
    )  # right to left: the second is further along


def test_each_type_is_capped_and_ids_are_stable():
    steps = [
        step(i, "button", role="button", name="", xpath=f"/b[{i}]", tag="button") for i in range(60)
    ]
    res = run_checks(steps, [])
    assert len(res.anomalies) == 40 and res.counts["unnamed_control"] == 60 and res.capped
    assert [a["id"] for a in run_checks(steps, []).anomalies] == [a["id"] for a in res.anomalies]


# --- the real thing: Chromium, the virtual screen reader and the fixture pages ---------------------------------------


@pytest.fixture(scope="module")
def site():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(_Quiet, directory=str(PAGES)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


@pytest.fixture(autouse=True)
def allow_private(monkeypatch):
    monkeypatch.setattr(get_settings(), "scan_dev_allow_hosts", "127.0.0.1")


OPTS = ScanOptions(
    page_timeout_s=20,
    settle_ms=100,
    politeness_delay_ms=0,
    reveal_max_ms=0,
    screen_reader=True,
    screenshot=True,
    ports=(80, 443, 8080, 8443) + tuple(range(1024, 65536)),
)


async def read(site, name):
    r = (await scan_site(f"{site}/{name}", max_pages=1, opts=OPTS))[0]
    assert r.status == "OK" and r.reading and r.reading["ok"], r.reading
    return r.reading


async def test_a_page_with_problems_gets_a_transcript_a_tree_and_the_expected_anomalies(site):
    rd = await read(site, "sr-bad.html")
    assert rd["tier"] == 1 and rd["label"] == "automated screen reader simulation"
    assert rd["reader"]["name"] == "virtual-screen-reader" and rd["reader"]["version"]
    phrases = [s["phrase"] for s in rd["steps"]]
    assert (
        phrases[0] == "main"
        and phrases[-1] == "end of document"
        and "heading, Shop, level 1" in phrases
    )
    assert not rd["truncated"] and rd["ms"] < 20000
    assert rd["tree"] and 'heading "Shop"' in rd["tree"]  # the browser's own tree is saved with it
    got = {(a["type"], a["tag"]) for a in rd["anomalies"]}
    assert ("unnamed_control", "button") in got and ("unnamed_control", "img") in got
    assert (
        ("file_name_as_name", "img") in got
        and ("generic_name", "a") in got
        and ("name_mismatch", "a") in got
    )
    assert ("visible_not_spoken", "p") in got
    assert (
        sum(1 for a in rd["anomalies"] if a["type"] == "order_mismatch") == 2
    )  # the reversed row and the reordered column
    unnamed = next(
        a for a in rd["anomalies"] if a["type"] == "unnamed_control" and a["tag"] == "button"
    )
    assert unnamed["xpath"] == "/html[1]/body[1]/main[1]/button[1]" and unnamed["rect"]["w"] > 0
    assert (
        unnamed["aria"] and "button" in unnamed["aria"]
    )  # the browser's view of that element rides along


async def test_a_well_made_page_has_no_anomalies(site):
    rd = await read(site, "sr-good.html")
    assert rd["anomalies"] == [], rd["anomalies"]
    phrases = [s["phrase"] for s in rd["steps"]]
    assert (
        "button, Search the shop" in phrases
        and "image, Blue kettle with a wooden handle" in phrases
    )


async def test_a_chat_launcher_fixed_to_the_window_is_not_an_order_problem(site):
    rd = await read(site, "sr-floating.html")
    by_phrase = {s["phrase"]: s for s in rd["steps"]}
    # Both fixed boxes are spoken (they are in the transcript) and are marked as floating; the page's own text is not.
    assert by_phrase["button, Chat with us"]["floating"] is True
    assert by_phrase["link, Cookie settings"]["floating"] is True
    assert not any(s.get("floating") for s in rd["steps"] if s["phrase"].startswith("heading"))
    assert rd["anomalies"] == [], rd["anomalies"]


async def test_the_reading_is_off_unless_asked_for(site):
    r = (
        await scan_site(
            f"{site}/sr-good.html",
            max_pages=1,
            opts=ScanOptions(**{**OPTS.__dict__, "screen_reader": False}),
        )
    )[0]
    assert r.status == "OK" and r.reading is None


async def test_a_page_that_is_cut_short_says_so(site, monkeypatch):
    from a11y_web_audit import screen_reader

    real = screen_reader.capture_reading

    async def short(page, **kw):
        return await real(page, max_steps=5)

    monkeypatch.setattr(screen_reader, "capture_reading", short)
    rd = await read(site, "sr-good.html")
    assert rd["truncated"] and rd["reason"] == "max_steps" and len(rd["steps"]) == 5
