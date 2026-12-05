"""The "Screen reader audit" section of the reports (ADR 0037, US-390): what a virtual screen reader said on the audited pages, and the
problems found in it, mapped to the success criteria they bear on.

Deterministic, like the rest of the report: the text is built from stored results and numbers, nothing here is written by a model. The
section says, wherever it appears, that it is an automated simulation and not a test with a real screen reader. Only what counts as a
*finding* (the AI was confident, or a person confirmed it) is reported as a problem; everything else is listed apart as "to review" and
is never counted as a finding."""

from __future__ import annotations

import base64
import json
import re
from collections import defaultdict

from a11y_core.rules import get_registry
from a11y_core.sr_verify import CONFIDENCE_MIN, outcome
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

LABEL = "Automated screen reader simulation"
MAX_FINDINGS = 60
MAX_REVIEW = 30
MAX_PAGES_LISTED = 10
MAX_SR_SHOTS = 6
TITLES = {
    "unnamed_control": "A control or image is spoken with no name",
    "generic_name": "A link or button has a name that says little on its own",
    "file_name_as_name": "An image is named after its file",
    "name_mismatch": "The spoken name does not contain the label that is shown",
    "visible_not_spoken": "Text that is shown on the page is not spoken",
    "order_mismatch": "The spoken order differs from the visual order",
}
WHY_NOT_CHECKED = {
    "blocked_by_data_policy": "the organisation's data policy does not allow AI on page content",
    "not_configured": "no AI model is set up",
    "no_eligible_model": "no AI model that can see pictures is available",
    "budget_exceeded": "the AI budget for the month was used up",
    "own_models_only": "the organisation's own AI models could not be used for this",
    "signed_in_page": "pages behind a sign-in are not sent to an AI model unless the project allows pictures of them",
    "limit": "the audit reached its limit of AI questions",
    "bad_answer": "the AI's answer could not be used",
    "error": "the AI service failed",
    "time_limit": "the time allowed for the AI check ran out",
}


class CriterionRef(BaseModel):
    id: str
    name: str
    level: str
    clause: str


def _crit(reg, standard_id: str, sc: str) -> CriterionRef:
    c = reg.criteria[sc]
    return CriterionRef(id=sc, name=c.name, level=c.level, clause=reg.clause(standard_id, sc))


class SrFinding(BaseModel):
    title: str
    detail: str
    severity: str
    criteria: list[CriterionRef]
    pages: int
    page_urls: list[str]
    pages_more: int
    spoken: list[str]
    suggestion: str
    basis: str
    shot_b64: str | None = None
    shot_alt: str | None = None


class SrReview(BaseModel):
    title: str
    detail: str
    pages: int
    why: str


class SrCriterion(BaseModel):
    clause: str
    name: str
    problems: int


class ScreenReaderSection(BaseModel):
    label: str = LABEL
    reader: str
    pages_audited: int
    pages_read: int
    pages_cut_short: int
    pages_failed: int
    findings_total: int
    review_total: int
    dismissed_total: int
    ai_checked: int
    findings: list[SrFinding]
    findings_more: int
    review: list[SrReview]
    review_more: int
    criteria: list[SrCriterion]
    narrative: list[str]


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _basis(r) -> str:
    if r.review_status == "confirmed":
        return "Confirmed by a person who reviewed it"
    return f"Confirmed by the AI check (confidence {round(float(r.ai_confidence) * 100)}%)"


def _why(r) -> str:
    if r.ai_status == "checked":
        if r.ai_verdict == "unsure":
            return "The AI check could not tell whether this is a problem"
        return f"The AI check was not confident enough (below {round(CONFIDENCE_MIN * 100)}%)"
    return "Not checked by the AI: " + WHY_NOT_CHECKED.get(
        r.ai_unavailable_reason or "", "the AI check was not available"
    )


def build_narrative(s: ScreenReaderSection, audited: int) -> list[str]:
    out = [
        f"{_plural(s.pages_read, 'page was', 'pages were')} read with a virtual screen reader, out of {_plural(audited, 'page', 'pages')} audited. "
        "This is an automated simulation of what a screen reader says. It is not a test with NVDA, JAWS, VoiceOver or TalkBack, "
        "and it does not replace one."
    ]
    if s.pages_cut_short or s.pages_failed:
        bits = []
        if s.pages_cut_short:
            bits.append(
                f"{_plural(s.pages_cut_short, 'page was', 'pages were')} read only in part because of the size limit"
            )
        if s.pages_failed:
            bits.append(f"{_plural(s.pages_failed, 'page', 'pages')} could not be read")
        out.append("; ".join(bits).capitalize() + ".")
    if s.findings_total:
        out.append(
            f"{_plural(s.findings_total, 'problem was', 'problems were')} found in what the screen reader said, each confirmed by an AI check or by a person."
        )
    else:
        out.append("No problem in what the screen reader said was confirmed.")
    if s.review_total:
        out.append(
            f"A further {_plural(s.review_total, 'item needs', 'items need')} a person to decide. They are listed separately and are not counted as problems."
        )
    return out


async def load_section(
    db: AsyncSession, page_ids: list, standard_id: str, *, pages_audited: int
) -> ScreenReaderSection | None:
    """None when none of these pages has a reading (the audit ran without it): the report then has no such section."""
    if not page_ids:
        return None
    cov = (
        await db.execute(
            text(
                "SELECT status, truncated, reader_name, reader_version, count(*) n FROM page_readings "
                "WHERE page_id = ANY(CAST(:r AS uuid[])) GROUP BY status, truncated, reader_name, reader_version"
            ),
            {"r": page_ids},
        )
    ).all()
    if not cov:
        return None
    reg = get_registry()
    in_scope = {c.id for c in reg.criteria_for(standard_id)}
    rows = (
        await db.execute(
            text(
                "SELECT a.id, a.type, a.severity, a.sc, a.xpath, a.message, a.spoken, a.shown, a.ai_status, a.ai_verdict, a.ai_confidence, "
                "a.ai_suggestion, a.ai_unavailable_reason, a.review_status, pg.url "
                "FROM reading_anomalies a JOIN scan_pages pg ON pg.id = a.page_id WHERE a.page_id = ANY(CAST(:r AS uuid[])) "
                "ORDER BY CASE a.severity WHEN 'critical' THEN 0 WHEN 'serious' THEN 1 WHEN 'moderate' THEN 2 ELSE 3 END, pg.url, a.step_index"
            ),
            {"r": page_ids},
        )
    ).all()

    groups: dict[tuple, list] = defaultdict(list)
    dismissed = 0
    ai_checked = 0
    for r in rows:
        if r.ai_status == "checked":
            ai_checked += 1
        o = outcome(r.ai_status, r.ai_verdict, r.ai_confidence, r.review_status)
        if o == "dismissed":
            dismissed += 1
            continue
        # The same suspect on several pages is one entry; the spoken context and shown text keep unrelated elements apart.
        groups[
            (
                o,
                r.type,
                r.xpath,
                r.message,
                json.dumps(list(r.spoken or []), ensure_ascii=False),
                r.shown or "",
            )
        ].append(r)

    budget = MAX_SR_SHOTS
    findings: list[SrFinding] = []
    review: list[SrReview] = []
    crit_counts: dict[str, int] = defaultdict(int)
    n_findings = n_review = 0
    for (o, kind, _xpath, message, _spoken, _shown), rs in groups.items():
        rep = rs[0]
        urls = sorted({r.url for r in rs})
        if o == "finding":
            n_findings += 1
            scs = [c for c in rep.sc if c in reg.criteria and c in in_scope]
            for c in scs:
                crit_counts[c] += 1
            if len(findings) >= MAX_FINDINGS:
                continue
            shot = None
            if budget > 0:
                shot = (
                    await db.execute(
                        text("SELECT crop FROM reading_anomalies WHERE id = :i"), {"i": rep.id}
                    )
                ).scalar()
                budget -= 1 if shot else 0
            findings.append(
                SrFinding(
                    title=TITLES[kind],
                    detail=message,
                    severity=rep.severity,
                    criteria=[_crit(reg, standard_id, c) for c in scs],
                    pages=len(urls),
                    page_urls=urls[:MAX_PAGES_LISTED],
                    pages_more=max(0, len(urls) - MAX_PAGES_LISTED),
                    spoken=[re.sub(r"\s+", " ", p) for p in (rep.spoken or [])][:5],
                    suggestion=(rep.ai_suggestion or "").strip(),
                    basis=_basis(rep),
                    shot_b64=base64.b64encode(bytes(shot)).decode() if shot else None,
                    shot_alt=f"The element on the page. {message}" if shot else None,
                )
            )
        else:
            n_review += 1
            if len(review) < MAX_REVIEW:
                review.append(
                    SrReview(title=TITLES[kind], detail=message, pages=len(urls), why=_why(rep))
                )

    reader = next(
        (f"{c.reader_name} {c.reader_version}" for c in cov if c.reader_name),
        "virtual screen reader",
    )
    s = ScreenReaderSection(
        reader=reader,
        pages_audited=pages_audited,
        pages_read=sum(c.n for c in cov if c.status == "OK"),
        pages_cut_short=sum(c.n for c in cov if c.status == "OK" and c.truncated),
        pages_failed=sum(c.n for c in cov if c.status == "FAILED"),
        findings_total=n_findings,
        review_total=n_review,
        dismissed_total=dismissed,
        ai_checked=ai_checked,
        findings=findings,
        findings_more=max(0, n_findings - len(findings)),
        review=review,
        review_more=max(0, n_review - len(review)),
        criteria=[
            SrCriterion(clause=reg.clause(standard_id, c), name=reg.criteria[c].name, problems=n)
            for c, n in sorted(
                crit_counts.items(), key=lambda kv: [int(p) for p in kv[0].split(".")]
            )
        ],
        narrative=[],
    )
    s.narrative = build_narrative(s, pages_audited)
    return s


def csv_rows(section_rows, reg, standard_id: str):
    """Rows for the CSV exports (same columns as the other findings): every finding and every item to review, one row per anomaly."""
    in_scope = {
        c.id for c in reg.criteria_for(standard_id)
    }  # the same criteria the report section lists
    for r in section_rows:
        o = outcome(r.ai_status, r.ai_verdict, r.ai_confidence, r.review_status)
        if o == "dismissed":
            continue
        scs = [c for c in r.sc if c in reg.criteria and c in in_scope]
        # The confidence column is a number, like the other rows: the AI's confidence when it was asked, otherwise empty.
        # How the row came to count as it does is said in words in the message.
        conf = (
            round(float(r.ai_confidence), 2)
            if r.ai_status == "checked" and r.ai_confidence is not None
            else ""
        )
        basis = _basis(r) if o == "finding" else _why(r)
        yield (
            [
                r.severity,
                "screen reader finding" if o == "finding" else "screen reader item to review",
                TITLES[r.type],
                f"screen-reader:{r.type}",
                "; ".join(scs),
                "; ".join(reg.clause(standard_id, c) for c in scs),
                conf,
                0,
                0,
                r.url,
                "",
                r.xpath,
                f"{r.message} {basis}. Spoken: {' | '.join(r.spoken or [])}",
                "",
                standard_id,
            ],
            r,
        )
