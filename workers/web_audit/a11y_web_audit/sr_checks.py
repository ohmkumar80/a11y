"""Checks by code on a virtual screen reader transcript (ADR 0037, US-386). No browser and no AI in this module.

Input: the steps the virtual screen reader spoke and the visible text of the page, as ``sr_runner.js`` returns them.
Output: anomalies, each one a suspect for the AI check that follows (US-387), never a verdict. Every anomaly names the WCAG
success criteria it bears on, so a person or the AI can see why it was raised.

What it looks for:
* ``unnamed_control``       a button, link, field or image that is spoken with no name (4.1.2, 2.4.4, 1.1.1)
* ``generic_name``          a link or button whose name says nothing alone ("click here", "more") (2.4.4)
* ``file_name_as_name``     an image whose name looks like a file name (1.1.1)
* ``name_mismatch``         a control whose spoken name does not contain the words shown on it (2.5.3)
* ``visible_not_spoken``    text a sighted person reads that the screen reader never speaks (1.3.1)
* ``order_mismatch``        content spoken after something that is shown below or beside it, so the spoken order differs
                            from the visual order (1.3.2, 2.4.3)
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

ANOMALY_TYPES = (
    "unnamed_control",
    "generic_name",
    "file_name_as_name",
    "name_mismatch",
    "visible_not_spoken",
    "order_mismatch",
)

SC = {
    "unnamed_control": {
        "link": ["2.4.4", "4.1.2"],
        "image": ["1.1.1"],
        "field": ["1.3.1", "3.3.2", "4.1.2"],
        "button": ["4.1.2"],
    },
    "generic_name": ["2.4.4"],
    "file_name_as_name": ["1.1.1"],
    "name_mismatch": ["2.5.3"],
    "visible_not_spoken": ["1.3.1"],
    "order_mismatch": ["1.3.2", "2.4.3"],
}

FIELD_ROLES = {
    "textbox",
    "searchbox",
    "checkbox",
    "radio",
    "combobox",
    "listbox",
    "slider",
    "spinbutton",
    "switch",
}
NAMED_ROLES = FIELD_ROLES | {
    "button",
    "link",
    "tab",
    "menuitem",
    "menuitemcheckbox",
    "menuitemradio",
    "option",
    "treeitem",
}
CONTROL_ROLES_FOR_ORDER = NAMED_ROLES | {"image", "heading"}
GENERIC_NAMES = {
    "click here",
    "here",
    "click",
    "more",
    "read more",
    "learn more",
    "more info",
    "more information",
    "details",
    "link",
    "this",
    "this link",
    "button",
    "image",
    "icon",
    "graphic",
    "go",
    "submit query",
    "continue reading",
}
FILE_NAME = re.compile(
    r"^(?:img|image|dsc|photo|pic|screenshot|untitled)[-_ ]?\d*$|\.(?:png|jpe?g|gif|webp|svg|bmp)$",
    re.I,
)
ORDER_TOLERANCE = 4  # pixels
MAX_PER_TYPE = 40
SEVERITY = {
    "unnamed_control": "serious",
    "generic_name": "minor",
    "file_name_as_name": "moderate",
    "name_mismatch": "moderate",
    "visible_not_spoken": "moderate",
    "order_mismatch": "moderate",
}


def _norm(s: str | None) -> str:
    return re.sub(r"[^\w]+", " ", (s or "").casefold()).strip()


def _anomaly(
    kind: str,
    step: dict | None,
    message: str,
    *,
    xpath: str | None = None,
    rect: dict | None = None,
    spoken: list[str] | None = None,
    shown: str | None = None,
    sc: list[str] | None = None,
    step_index: int | None = None,
    extra: dict | None = None,
) -> dict:
    xp = xpath or (step or {}).get("xpath") or ""
    sig = f"{kind}|{xp}|{(step or {}).get('phrase', '')}|{shown or ''}"
    return {
        "id": hashlib.sha1(sig.encode()).hexdigest()[:12],  # noqa: S324 - an identifier, not security
        "type": kind,
        "severity": SEVERITY[kind],
        "sc": sc if sc is not None else SC[kind],
        "xpath": xp,
        "tag": (step or {}).get("tag"),
        "rect": rect if rect is not None else (step or {}).get("rect"),
        "step_index": step_index if step_index is not None else (step or {}).get("i"),
        "message": message,
        "spoken": spoken or ([(step or {})["phrase"]] if step else []),
        "shown": shown,
        "detail": extra or {},
    }


def _around(steps: list[dict], idx: int, n: int = 2) -> list[str]:
    lo, hi = max(0, idx - n), min(len(steps), idx + n + 1)
    return [s["phrase"] for s in steps[lo:hi]]


def check_names(steps: list[dict]) -> list[dict]:
    out: list[dict] = []
    for pos, s in enumerate(steps):
        role = s.get("role")
        if s.get("kind") != "start" or not role or "name" not in s:
            continue
        name = s.get("name", "")
        if not name and role in NAMED_ROLES | {"image"}:
            group = (
                "image"
                if role == "image"
                else "field"
                if role in FIELD_ROLES
                else "link"
                if role == "link"
                else "button"
            )
            out.append(
                _anomaly(
                    "unnamed_control",
                    s,
                    f"A {role} is spoken with no name.",
                    sc=SC["unnamed_control"][group],
                    spoken=_around(steps, pos),
                    step_index=s["i"],
                    extra={"role": role},
                )
            )
            continue
        n = _norm(name)
        if role in ("link", "button") and n in GENERIC_NAMES:
            out.append(
                _anomaly(
                    "generic_name",
                    s,
                    f'The {role} is named "{name}", which says little on its own.',
                    spoken=_around(steps, pos),
                    extra={"role": role, "name": name},
                )
            )
        if role == "image" and name and FILE_NAME.search(name.strip()):
            out.append(
                _anomaly(
                    "file_name_as_name",
                    s,
                    f'The image is named "{name}", which looks like a file name.',
                    spoken=_around(steps, pos),
                    extra={"role": role, "name": name},
                )
            )
        label = s.get("label_text") or ""
        if (
            label
            and name
            and role in ("button", "link", "tab", "menuitem", "option")
            and _norm(label)
            and _norm(label) not in _norm(name)
        ):
            # The words a person sees on the control are not in its spoken name, so a voice-control user saying them gets nothing.
            out.append(
                _anomaly(
                    "name_mismatch",
                    s,
                    f'The {role} shows "{label}" but is spoken as "{name}".',
                    spoken=_around(steps, pos),
                    shown=label,
                    extra={"role": role, "name": name},
                )
            )
    return out


def check_visible_not_spoken(steps: list[dict], visible: list[dict]) -> list[dict]:
    spoken = " " + " ".join(_norm(s["phrase"]) for s in steps if s.get("kind") != "end") + " "
    names = " ".join(_norm(s.get("name")) for s in steps if s.get("name"))
    haystack = spoken + " " + names + " "
    grouped: dict[str, dict] = {}
    for v in visible:
        text = _norm(v["text"])
        if not text:
            continue
        probe = " ".join(
            text.split()[:8]
        )  # the start of a long text is enough; a phrase is spoken whole
        if (
            f" {probe} " in haystack
        ):  # whole words only: "5" is not found inside "2025", nor "Go" inside "Google"
            continue
        g = grouped.setdefault(
            v["xpath"], {"texts": [], "rect": v.get("rect"), "tag": v.get("tag"), "hidden": False}
        )
        g["texts"].append(v["text"])
        g["hidden"] = g["hidden"] or v.get("aria_hidden") or v.get("inert")
    out = []
    for xp, g in grouped.items():
        shown = " ".join(g["texts"])[:200]
        why = (
            "it is hidden from screen readers (aria-hidden or inert)"
            if g["hidden"]
            else "it is not in what the screen reader spoke"
        )
        a = _anomaly(
            "visible_not_spoken",
            None,
            f'The text "{shown}" is shown on the page but {why}.',
            xpath=xp,
            rect=g["rect"],
            shown=shown,
            extra={"reason": "hidden" if g["hidden"] else "not_spoken"},
        )
        a["tag"] = g["tag"]
        a["severity"] = "moderate" if len(shown) >= 15 else "minor"
        out.append(a)
    return out


def check_order(steps: list[dict], rtl: bool = False) -> list[dict]:
    """Content that is spoken after something displayed below it or beside it is read in an order different from the visual
    one. We compare each spoken item with the item spoken just before it: the next one may not sit wholly *above* it in the
    same column, nor, on the same line, wholly on the *reading-start* side of it. A jump to the top of the next column is
    fine (that item is to the side, not above), and so is a jump to a different line. Content in a fixed-position box (a chat launcher,
    a cookie bar) stays put when the page scrolls, so where it is drawn says nothing about its place in the order: it is left out."""
    items = [
        s
        for s in steps
        if s.get("shown")
        and not s.get("floating")
        and s.get("rect")
        and s["kind"] in ("text", "start")
        and 0 < s["rect"]["h"] < 2500
        and (s["kind"] == "text" or s.get("role") in CONTROL_ROLES_FOR_ORDER)
    ]
    out: list[dict] = []
    for a, b in zip(items, items[1:], strict=False):
        ra, rb = a["rect"], b["rect"]
        a_bottom, a_right = ra["y"] + ra["h"], ra["x"] + ra["w"]
        b_bottom, b_right = rb["y"] + rb["h"], rb["x"] + rb["w"]
        overlap_x = min(a_right, b_right) - max(ra["x"], rb["x"]) > ORDER_TOLERANCE
        overlap_y = min(a_bottom, b_bottom) - max(ra["y"], rb["y"]) > ORDER_TOLERANCE
        above = b_bottom <= ra["y"] + ORDER_TOLERANCE and overlap_x
        before_side = (
            (b_right <= ra["x"] + ORDER_TOLERANCE)
            if not rtl
            else (rb["x"] >= a_right - ORDER_TOLERANCE)
        )
        beside = overlap_y and before_side
        if above or beside:
            where = "above" if above else ("to the right of" if rtl else "to the left of")
            out.append(
                _anomaly(
                    "order_mismatch",
                    b,
                    f'"{b["phrase"][:80]}" is spoken after "{a["phrase"][:80]}" but is shown {where} it.',
                    spoken=[a["phrase"], b["phrase"]],
                    extra={"earlier_step": a["i"], "earlier_rect": a["rect"], "where": where},
                )
            )
    return out


@dataclass
class CheckResult:
    anomalies: list[dict]
    counts: dict[str, int]
    capped: bool


def run_checks(
    steps: list[dict], visible: list[dict], *, rtl: bool = False, truncated: bool = False
) -> CheckResult:
    """``truncated``: the reader stopped at a step or time limit, so it never reached the rest of the page. Then "shown but not spoken"
    cannot be told from "not reached yet", and is not checked at all rather than flagging everything after the cut-off. The checks on
    what was spoken (names, order) are still true of that part and stay."""
    found = [
        *check_names(steps),
        *([] if truncated else check_visible_not_spoken(steps, visible)),
        *check_order(steps, rtl),
    ]
    per: dict[str, int] = {}
    kept: list[dict] = []
    seen: set[str] = set()
    capped = False
    for a in found:
        if a["id"] in seen:
            continue
        seen.add(a["id"])
        per[a["type"]] = per.get(a["type"], 0) + 1
        if per[a["type"]] > MAX_PER_TYPE:
            capped = True
            continue
        kept.append(a)
    kept.sort(key=lambda a: (a.get("step_index") is None, a.get("step_index") or 0))
    return CheckResult(kept, per, capped)
