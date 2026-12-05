"""Readable titles for findings.

A finding is titled from our own rule library when its engine rule is mapped there. When it is not, the title used to be the engine's
own identifier (``fail_label_not_unique``, ``WCAG2AA.Principle3.Guideline3_2.3_2_2.H32.2``), which became a heading in reports that a
screen reader reads out letter by letter. ``plain_title`` turns such a case into words; ``report_title`` also repairs findings that
were stored before the fix, so an old audit prints well too."""

from __future__ import annotations

import re

ENGINES = ("axe", "ibm", "htmlcs")
MAX_LEN = 100
_SNAKE_PREFIX = re.compile(r"^(fail|potential|manual|pass|recommendation)_", re.I)


def looks_raw(title: str | None) -> bool:
    """True for an engine identifier rather than a sentence: one unbroken token, or an HTML_CodeSniffer message code."""
    t = (title or "").strip()
    return not t or " " not in t or t.startswith("WCAG2")


def _first_sentence(message: str | None) -> str:
    m = " ".join((message or "").split())
    if not m:
        return ""
    end = re.search(r"[.!?](\s|$)", m)
    return (m[: end.start()] if end else m).strip()


def _words(identifier: str) -> str:
    t = _SNAKE_PREFIX.sub("", identifier.strip()).replace("_", " ").replace("-", " ")
    return (t[:1].upper() + t[1:]).strip()


def plain_title(engine: str, rule_id: str, help_text: str | None, message: str | None) -> str:
    """A readable title for a finding with no entry in the rule library."""
    if not looks_raw(help_text):
        return (help_text or "").strip()
    sentence = _first_sentence(message)
    if 12 <= len(sentence) <= MAX_LEN:
        return sentence[:1].upper() + sentence[1:]
    if engine == "htmlcs":
        return f"HTML_CodeSniffer check {rule_id}" if rule_id else "HTML_CodeSniffer check"
    return _words(help_text or rule_id) or _words(rule_id)


def report_title(reg, canonical_rule_id: str, title: str | None, message: str | None) -> str:
    """The title to print for a stored finding: the library title when the rule has since been mapped, a readable one when the stored
    title is an engine identifier, otherwise the stored title as it is."""
    engine, _, rule = (canonical_rule_id or "").partition(":")
    if engine in ENGINES and rule:
        cr = reg.canonical_for(engine, rule)
        if cr:
            return cr.title
        if looks_raw(title):
            return plain_title(engine, rule, title, message)
    return title or ""
