"""The screen reader log a tester can download (ADR 0037, US-384): what the virtual screen reader said on each audited page, step by
step, with the problems found in it and how each one was settled.

Plain text for reading and sharing, JSON for tools. Both say, at the top, that this is an automated simulation and not a test with a
real screen reader. Everything from the page (the spoken phrases, names, xpaths) is untrusted text: control characters are removed,
and nothing here is markup. The pictures are not included; they are served one by one next to each anomaly."""

from __future__ import annotations

import json
import re

from .sr_verify import TITLES, WHY_NOT_CHECKED, outcome

MAX_PAGES = 100  # pages in one download; the header says when there were more
LABEL = "automated screen reader simulation"
NOTE = (
    "This log was made by a virtual screen reader. It simulates what a screen reader says, from the page's accessibility "
    "information. It is not a test with NVDA, JAWS, VoiceOver or TalkBack, and it does not replace one."
)
OUTCOME_LABEL = {"finding": "PROBLEM", "needs_review": "TO REVIEW", "dismissed": "DISMISSED"}
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def clean(s: object, n: int = 600) -> str:
    return _CONTROL.sub(" ", "" if s is None else str(s))[:n]


def decision(a) -> str:
    """How an anomaly came to count as it does, in words."""
    if a.review_status == "confirmed":
        return "A person confirmed it" + (
            f': "{clean(a.review_note, 300)}"' if a.review_note else ""
        )
    if a.review_status == "dismissed":
        return "A person dismissed it" + (
            f': "{clean(a.review_note, 300)}"' if a.review_note else ""
        )
    if a.ai_status == "checked":
        pct = round(float(a.ai_confidence) * 100) if a.ai_confidence is not None else 0
        word = {"confirmed": "a problem", "not_a_problem": "not a problem", "unsure": "unsure"}.get(
            a.ai_verdict or "", "unsure"
        )
        return f"The AI check says {word} ({pct}% sure)" + (
            f": {clean(a.ai_reason, 400)}" if a.ai_reason else ""
        )
    why = WHY_NOT_CHECKED.get(a.ai_unavailable_reason or "", "")
    return "Not checked by the AI" + (f": {why}" if why else "")


def anomaly_dict(a) -> dict:
    o = outcome(a.ai_status, a.ai_verdict, a.ai_confidence, a.review_status)
    return {
        "outcome": o,
        "type": a.type,
        "title": TITLES.get(a.type, a.type),
        "severity": a.severity,
        "success_criteria": list(a.sc or []),
        "step": a.step_index,
        "message": clean(a.message),
        "xpath": clean(a.xpath, 400),
        "spoken_around_it": [clean(x, 300) for x in (a.spoken or [])],
        "shown": clean(a.shown, 300) or None,
        "decision": decision(a),
        "ai": {
            "status": a.ai_status,
            "verdict": a.ai_verdict,
            "confidence": float(a.ai_confidence) if a.ai_confidence is not None else None,
            "reason": clean(a.ai_reason, 600) or None,
            "suggestion": clean(a.ai_suggestion, 400) or None,
            "unavailable_reason": a.ai_unavailable_reason,
        },
        "review": {"status": a.review_status, "note": clean(a.review_note, 1000) or None},
    }


def page_dict(p: dict, *, tree: bool = False) -> dict:
    out = {
        "url": p["url"],
        "status": p["status"],
        "error_code": p.get("error_code"),
        "reader": p.get("reader"),
        "steps_total": p.get("step_count"),
        "cut_short": bool(p.get("truncated")),
        "cut_short_reason": p.get("reason"),
        "steps": [
            {"n": s.get("i", 0) + 1, "kind": s.get("kind"), "phrase": clean(s.get("phrase"), 300)}
            for s in (p.get("steps") or [])
        ],
        "problems": [anomaly_dict(a) for a in p.get("anomalies", [])],
    }
    if tree:
        out["accessibility_tree"] = p.get("tree")
    return out


def to_json(scan: dict, pages: list[dict], *, more_pages: int = 0, tree: bool = False) -> str:
    doc = {
        "label": LABEL,
        "tier": 1,
        "note": NOTE,
        "audit": {
            "id": scan["id"],
            "address": clean(scan["url"], 500),
            "started": scan["created_at"],
        },
        "pages_not_included": more_pages,
        "pages": [page_dict(p, tree=tree) for p in pages],
    }
    return json.dumps(doc, ensure_ascii=False, indent=1)


def to_text(scan: dict, pages: list[dict], *, more_pages: int = 0) -> str:
    out = [
        "SCREEN READER LOG (automated screen reader simulation)",
        NOTE,
        "",
        f"Audit: {scan['id']}",
        f"Address: {clean(scan['url'], 500)}",
        f"Started: {scan['created_at']}",
        f"Pages in this log: {len(pages)}"
        + (f" (and {more_pages} more that are not included)" if more_pages else ""),
        "",
        "How to read it: each numbered line is one thing the screen reader said, in reading order. Lines that start with",
        "'end of' show the reader leaving a list or a region. Below the transcript are the problems found in it.",
    ]
    for p in pages:
        out += ["", "=" * 78, f"PAGE: {clean(p['url'], 500)}", "=" * 78]
        if p["status"] != "OK":
            out.append(
                f"No reading was made of this page ({clean(p.get('error_code') or p['status'], 60)})."
            )
            continue
        total = p.get("step_count") or len(p.get("steps") or [])
        cut = (
            f"; stopped early ({clean(p.get('reason'), 40)}), so the rest of the page was not read"
            if p.get("truncated")
            else ""
        )
        out += [
            f"Reader: {clean(p.get('reader'), 80)}. {total} steps{cut}.",
            "",
            "What was spoken:",
        ]
        for s in p.get("steps") or []:
            out.append(f"{s.get('i', 0) + 1:>5}  {clean(s.get('phrase'), 300)}")
        anomalies = p.get("anomalies", [])
        out += [
            "",
            f"Problems found ({len(anomalies)}):"
            if anomalies
            else "No problems were found in this reading.",
        ]
        for a in anomalies:
            d = anomaly_dict(a)
            where = f" at step {d['step'] + 1}" if d["step"] is not None else ""
            crit = ", ".join(f"WCAG {c}" for c in d["success_criteria"])
            out.append(
                f"- [{OUTCOME_LABEL[d['outcome']]}] {d['severity']}: {d['title']}{where} ({crit})"
            )
            out.append(f"    {d['message']}")
            if d["spoken_around_it"]:
                out.append(f"    Spoken around it: {' | '.join(d['spoken_around_it'])}")
            if d["shown"]:
                out.append(f"    Shown on the page: {d['shown']}")
            out.append(f"    {d['decision']}")
            if d["ai"]["suggestion"]:
                out.append(f"    Suggested: {d['ai']['suggestion']}")
            out.append(f"    Element: {d['xpath']}")
    out.append("")
    return "\n".join(out)
