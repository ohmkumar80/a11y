"""Shared plumbing for the Word and PowerPoint checks (ADR 0025).

The files are untrusted ZIPs of XML. The upload pipeline has already refused archives that are too large, too deeply
compressed, or that declare XML entities; this module adds two more limits (one XML part is read at most this big, and every
parser forbids DTDs) and never writes anything to disk."""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass, field
from xml.etree.ElementTree import Element, ParseError  # noqa: S405  (parsing is done by defusedxml; this is only the type)

from a11y_core import doc_rules
from defusedxml import ElementTree as SafeET
from defusedxml.common import DefusedXmlException

from .pdf_audit import SEVERITY_ORDER, AuditError, AuditResult

MAX_PART_BYTES = 40 * 1024 * 1024
MAX_EXAMPLES = 5
MAX_PAGES_LISTED = 25
GENERIC_LINK = {
    "click here",
    "here",
    "link",
    "read more",
    "more",
    "this link",
    "click",
    "this",
    "see here",
    "link here",
}
_FILENAME_ALT = re.compile(r"^[^\s/\\]+\.(png|jpe?g|gif|bmp|tiff?|svg|emf|wmf|webp|heic)$", re.I)
_GENERIC_ALT = re.compile(
    r"^(picture|image|graphic|photo|figure|chart|diagram|screenshot|shape|icon|logo)( \d+)?$", re.I
)

NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "dc": "http://purl.org/dc/elements/1.1/",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
    "ep": "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties",
}


def q(prefix: str, name: str) -> str:
    return f"{{{NS[prefix]}}}{name}"


def local(el: Element) -> str:
    return el.tag.rsplit("}", 1)[-1]


def open_zip(data: bytes) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise AuditError(
            "corrupt", "That file is damaged and could not be opened.", customer_fault=True
        ) from None


def read_part(zf: zipfile.ZipFile, name: str, *, required: bool = False) -> Element | None:
    """One XML part, parsed safely, or None if the file does not have it."""
    try:
        info = zf.getinfo(name)
    except KeyError:
        if required:
            raise AuditError(
                "corrupt",
                "That file is missing a part Office needs, so it cannot be checked.",
                customer_fault=True,
            ) from None
        return None
    if info.file_size > MAX_PART_BYTES:
        raise AuditError("corrupt", "That file has a part too large to check.", customer_fault=True)
    try:
        with zf.open(info) as f:
            return SafeET.fromstring(f.read(MAX_PART_BYTES + 1), forbid_dtd=True)
    except (ParseError, DefusedXmlException, ValueError, zipfile.BadZipFile, RuntimeError):
        raise AuditError(
            "corrupt",
            "That file contains damaged content and cannot be checked.",
            customer_fault=True,
        ) from None


def relationships(zf: zipfile.ZipFile, part: str) -> dict[str, tuple[str, str]]:
    """{relationship id: (target, type)} for a part, e.g. word/_rels/document.xml.rels."""
    folder, _, base = part.rpartition("/")
    root = read_part(zf, f"{folder}/_rels/{base}.rels" if folder else f"_rels/{base}.rels")
    out: dict[str, tuple[str, str]] = {}
    if root is not None:
        for r in root.findall(q("rel", "Relationship")):
            out[r.get("Id", "")] = (r.get("Target", ""), r.get("Type", "").rsplit("/", 1)[-1])
    return out


def doc_title(zf: zipfile.ZipFile) -> str:
    core = read_part(zf, "docProps/core.xml")
    if core is None:
        return ""
    t = core.find(q("dc", "title"))
    return (t.text or "").strip() if t is not None else ""


def is_decorative(el: Element) -> bool:
    """True when the shape is marked decorative (Office's 'Mark as decorative' writes an extension element)."""
    for d in el.iter():
        if local(d) == "decorative" and d.get("val") in ("1", "true"):
            return True
    return False


def alt_problem(descr: str | None, title: str | None = None) -> str | None:
    """None when the alternative text is real; 'missing' or 'filename' (a file name or a generic label like 'Picture 3')."""
    text = " ".join((descr or "").split())
    if not text:
        text = " ".join((title or "").split())
    if not text:
        return "missing"
    if _FILENAME_ALT.match(text) or _GENERIC_ALT.match(text):
        return "filename"
    return None


def snippet(text: str, n: int = 50) -> str:
    t = " ".join(text.split())
    return t if len(t) <= n else t[: n - 1] + "…"


def link_problem(text: str) -> bool:
    t = " ".join(text.lower().split()).strip(" .:!")
    return t in GENERIC_LINK or t.startswith(("http://", "https://", "www."))


@dataclass
class Collector:
    """Collects what a check found, one entry per rule, then turns it into the same finding shape the PDF audit produces."""

    items: dict[str, dict] = field(default_factory=dict)

    def add(self, rule_id: str, where: str, *, page: int | None = None) -> None:
        e = self.items.setdefault(rule_id, {"count": 0, "pages": [], "examples": []})
        e["count"] += 1
        if page is not None and page not in e["pages"]:
            e["pages"].append(page)
        if len(e["examples"]) < MAX_EXAMPLES:
            e["examples"].append({"where": where, "message": ""})

    def findings(self) -> list[dict]:
        out = []
        for rid, e in self.items.items():
            t = doc_rules.lookup_ooxml(rid)
            pages = sorted(e["pages"])
            out.append(
                {
                    "rule_id": rid,
                    "source": "direct",
                    "severity": t.severity,
                    "title": t.title,
                    "explanation": t.why,
                    "how_to_fix": t.fix,
                    "wcag": list(t.wcag),
                    "needs_human": t.needs_human,
                    "count": e["count"],
                    "pages": pages[:MAX_PAGES_LISTED],
                    "pages_total": len(pages),
                    "examples": e["examples"],
                    "explained": True,
                }
            )
        out.sort(key=lambda f: (SEVERITY_ORDER.get(f["severity"], 9), -f["count"], f["rule_id"]))
        return out


def build_result(
    findings: list[dict], *, standard: str, rules_checked: int, facts: dict, caveat: str
) -> AuditResult:
    by_sev = {s: sum(1 for f in findings if f["severity"] == s) for s in doc_rules.SEVERITIES}
    summary = {
        "standard": standard,
        "verdict": "problems_found" if findings else "no_automated_problems",
        "findings": len(findings),
        "by_severity": by_sev,
        "needs_a_person": sum(1 for f in findings if f["needs_human"]),
        "rules_passed": max(0, rules_checked - len(findings)),
        "rules_failed": len(findings),
        "facts": facts,
        "caveat": caveat,
    }
    return AuditResult(findings, summary, "ooxml-checks@1")
