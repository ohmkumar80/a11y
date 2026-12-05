"""Sample data for template tests, golden renders and the admin template preview."""

from __future__ import annotations

from .data import (
    AuditReportData,
    ClusterRow,
    CriteriaBuckets,
    CriterionRef,
    Example,
    PageRow,
    StandardInfo,
    build_narrative,
)
from .project_data import (
    AppendixRow,
    ChangeSince,
    CriterionLine,
    IssueRow,
    ProjectReportData,
)
from .project_data import (
    build_narrative as build_project_narrative,
)
from .sr_section import (
    CriterionRef as SrCriterionRef,
)
from .sr_section import (
    ScreenReaderSection,
    SrCriterion,
    SrFinding,
    SrReview,
)
from .sr_section import (
    build_narrative as build_sr_narrative,
)


def _c(i: str, n: str, lvl: str) -> CriterionRef:
    return CriterionRef(id=i, name=n, level=lvl, clause=f"WCAG {i}")


def sample_audit_data(*, hostile: bool = False, screen_reader: bool = False) -> AuditReportData:
    evil = (
        '<img src=x onerror="alert(1)"><script>alert(2)</script>'
        if hostile
        else '<img src="logo.png">'
    )
    d = AuditReportData(
        organization="Example Ltd" if not hostile else "Évil <b>Corp</b> & Sons",
        site="https://www.example.com/",
        site_host="www.example.com",
        generated_on="27 November 2026",
        scanned_on="26 November 2026",
        standard=StandardInfo(
            id="WCAG_2_2_AA",
            label="WCAG 2.2 Level AA",
            legal_status="reference",
            legal_label="A reference standard",
            citation=None,
            notes=None,
            mapping_review="draft",
        ),
        engine_versions={"axe": "4.14.1", "ibm": "4.0.35", "htmlcs": "2.5.1"},
        rules_version="2026-11-27.1",
        mode="crawl",
        pages_scanned=3,
        severity_counts={"critical": 4, "serious": 2, "moderate": 1, "minor": 0},
        failures=7,
        needs_review=5,
        best_practices=3,
        criteria=CriteriaBuckets(
            failed=[_c("1.1.1", "Non-text Content", "A"), _c("4.1.2", "Name, Role, Value", "A")],
            needs_review=[_c("1.4.3", "Contrast (Minimum)", "AA")],
            no_issues_found=[_c("3.1.1", "Language of Page", "A")],
            not_tested=[_c("1.2.5", "Audio Description (Prerecorded)", "AA")],
            tested=30,
            total=55,
        ),
        clusters=[
            ClusterRow(
                rule="image-alt",
                title="Images need a text alternative",
                criteria=[_c("1.1.1", "Non-text Content", "A")],
                severity="critical",
                kind="violation",
                occurrences=4,
                pages=2,
                confidence="High",
                agreement="3 of 3 engines",
                examples=[
                    Example(
                        page="https://www.example.com/",
                        css="main > img",
                        html=evil,
                        message="Element does not have an alt attribute",
                    ),
                    Example(
                        page="https://www.example.com/about",
                        css="footer img",
                        html='<img src="x.png">',
                        message="",
                    ),
                ],
            ),
            ClusterRow(
                rule="button-name",
                title="Buttons need discernible text",
                criteria=[_c("4.1.2", "Name, Role, Value", "A")],
                severity="serious",
                kind="violation",
                occurrences=2,
                pages=1,
                confidence="Medium",
                agreement="1 of 1 engines",
                examples=[
                    Example(
                        page="https://www.example.com/",
                        css="form > button",
                        html="<button></button>",
                        message="தமிழ் செய்தி: பொத்தானுக்கு பெயர் இல்லை",
                    )
                ],
            ),
            ClusterRow(
                rule="color-contrast",
                title="=cmd|' /C calc'!A0 Text needs sufficient contrast"
                if hostile
                else "Text needs sufficient contrast",
                criteria=[_c("1.4.3", "Contrast (Minimum)", "AA")],
                severity="moderate",
                kind="violation",
                occurrences=1,
                pages=1,
                confidence="High",
                agreement="3 of 3 engines",
                examples=[
                    Example(
                        page="https://www.example.com/",
                        css="p.lead",
                        html='<p class="lead">Light text</p>',
                        message="",
                    )
                ],
            ),
        ],
        clusters_total=3,
        pages=[
            PageRow(url="https://www.example.com/", result="Scanned"),
            PageRow(url="https://www.example.com/about", result="Scanned"),
            PageRow(
                url="https://www.example.com/private",
                result="Skipped: the site's robots.txt asks scanners not to visit this page.",
            ),
        ],
        narrative=[],
    )
    d.narrative = build_narrative(d)
    if screen_reader:
        d.screen_reader = sample_screen_reader_section(hostile=hostile)
    return d


def sample_screen_reader_section(*, hostile: bool = False) -> ScreenReaderSection:
    """A fixed screen reader section: two problems (one with a picture), two items to review, one thing dismissed."""
    evil = "<script>alert(3)</script> Évil & <b>co</b>" if hostile else "Search"
    pic = (
        "/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAAMCAgMCAgMDAwMEAwMEBQgFBQQEBQoHBwYIDAoMDAsKCwsNDhIQDQ4RDgsLEBYQERMUFRUVDA8XGBYUGBIUFRT/"
        "wAALCAABAAEBAREA/8QAFAABAAAAAAAAAAAAAAAAAAAACf/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AKp//2Q=="
    )
    s = ScreenReaderSection(
        reader="virtual-screen-reader 0.33.0",
        pages_audited=3,
        pages_read=2,
        pages_cut_short=1,
        pages_failed=0,
        findings_total=2,
        review_total=2,
        dismissed_total=1,
        ai_checked=4,
        findings=[
            SrFinding(
                title="A control or image is spoken with no name",
                detail="A button is spoken with no name.",
                severity="serious",
                criteria=[
                    SrCriterionRef(
                        id="4.1.2", name="Name, Role, Value", level="A", clause="WCAG 4.1.2"
                    )
                ],
                pages=2,
                page_urls=["https://www.example.com/", "https://www.example.com/about"],
                pages_more=0,
                spoken=["heading, Shop, level 1", "button"],
                suggestion=evil,
                basis="Confirmed by the AI check (confidence 92%)",
                shot_b64=pic,
                shot_alt="The element on the page. A button is spoken with no name.",
            ),
            SrFinding(
                title="The spoken order differs from the visual order",
                detail='"Second" is spoken after "First" but is shown above it.',
                severity="moderate",
                criteria=[
                    SrCriterionRef(
                        id="1.3.2", name="Meaningful Sequence", level="A", clause="WCAG 1.3.2"
                    ),
                    SrCriterionRef(id="2.4.3", name="Focus Order", level="A", clause="WCAG 2.4.3"),
                ],
                pages=1,
                page_urls=["https://www.example.com/about"],
                pages_more=0,
                spoken=["First", "Second"],
                suggestion="",
                basis="Confirmed by a person who reviewed it",
            ),
        ],
        findings_more=0,
        review=[
            SrReview(
                title="A link or button has a name that says little on its own",
                detail='The link is named "click here", which says little on its own.',
                pages=1,
                why="The AI check could not tell whether this is a problem",
            ),
            SrReview(
                title="Text that is shown on the page is not spoken",
                detail="The text is shown on the page but it is hidden from screen readers.",
                pages=2,
                why="Not checked by the AI: the organisation's data policy does not allow AI on page content",
            ),
        ],
        review_more=0,
        criteria=[
            SrCriterion(clause="WCAG 1.3.2", name="Meaningful Sequence", problems=1),
            SrCriterion(clause="WCAG 2.4.3", name="Focus Order", problems=1),
            SrCriterion(clause="WCAG 4.1.2", name="Name, Role, Value", problems=1),
        ],
        narrative=[],
    )
    s.narrative = build_sr_narrative(s, s.pages_audited)
    return s


def sample_project_report_data(
    *, hostile: bool = False, logo: bool = False, audit: bool = True, screen_reader: bool = False
) -> ProjectReportData:
    """A fixed project report: two audited pages out of three listed, one stale. Used by golden tests, the canary and the template preview."""
    evil = (
        '<img src=x onerror="alert(1)"><script>alert(2)</script>'
        if hostile
        else '<img src="logo.png">'
    )
    org = "Évil <b>Corp</b> & Sons" if hostile else "Example Ltd"
    crit = [_c("1.1.1", "Non-text Content", "A"), _c("4.1.2", "Name, Role, Value", "A")]
    issues = [
        IssueRow(
            rule="image-alt", title="Images need a text alternative", criteria=[crit[0]], severity="critical", occurrences=7, pages=2,
            page_urls=["https://www.example.com/", "https://www.example.com/about"], pages_more=0, confidence="High", agreement="3 of 3 engines",
            fix=["Decide whether the image carries information.", "Write what it conveys in a short phrase."], fix_is_draft=True,
            example=Example(page="https://www.example.com/", css="img.logo", html=evil, message="Element does not have an alt attribute"),
        ),
        IssueRow(
            rule="button-name", title="Buttons need a name", criteria=[crit[1]], severity="serious", occurrences=2, pages=1,
            page_urls=["https://www.example.com/about"], pages_more=0, confidence="Medium", agreement="2 of 3 engines", fix=[], fix_is_draft=False,
            example=Example(page="https://www.example.com/about", css="button.close", html="<button></button>", message=""),
        ),
    ]  # fmt: skip
    d = ProjectReportData(
        organization=org,
        project_name="Main site",
        title="Accessibility audit report",
        site="https://www.example.com",
        site_host="www.example.com",
        product={"Product": "Example Web", "Version": "2.1", "Contact": "a11y@example.com"},
        logo_b64="iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
        if logo
        else None,
        logo_mime="image/png" if logo else None,
        logo_alt=f"Logo of {org}" if logo else "",
        generated_on="3 December 2026",
        date_from="12 November 2026",
        date_to="26 November 2026",
        scope_mode="audit" if audit else "latest",
        scope_label="One audit" if audit else "The latest result for each page",
        scope_detail="Every page that was audited in one audit, which finished on 26 November 2026."
        if audit
        else "The latest result for each page, taken from 2 audits. A result older than 7 days is marked as stale.",
        days=None if audit else 7,
        standard=StandardInfo(
            id="WCAG_2_2_AA",
            label="WCAG 2.2 Level AA",
            legal_status="reference",
            legal_label="A reference standard",
            citation=None,
            notes=None,
            mapping_review="draft",
        ),  # fmt: skip
        audits=1 if audit else 2,
        pages_audited=2,
        pages_found=3,
        stale_pages=0 if audit else 1,
        engine_versions={"axe": "4.14.1", "htmlcs": "2.5.1", "ibm": "4.0.35"},
        rules_version="2026-11-27.1",
        severity_counts={"critical": 7, "serious": 2, "moderate": 0, "minor": 0},
        failures=9,
        needs_review=4,
        best_practices=1,
        issues_total=2,
        issues=issues,
        top_issues=issues,
        criteria=CriteriaBuckets(
            failed=crit,
            needs_review=[_c("1.4.3", "Contrast (Minimum)", "AA")],
            no_issues_found=[_c("3.1.1", "Language of Page", "A")],
            not_tested=[_c("1.2.5", "Audio Description (Prerecorded)", "AA")],
            tested=30,
            total=55,
        ),
        criteria_lines=[
            CriterionLine(
                clause="WCAG 1.1.1",
                name="Non-text Content",
                level="A",
                result="Automated failure found",
                pages=2,
            ),
            CriterionLine(
                clause="WCAG 1.2.5",
                name="Audio Description (Prerecorded)",
                level="AA",
                result="Cannot be tested by automation (a person must check)",
                pages=0,
            ),
            CriterionLine(
                clause="WCAG 1.4.3",
                name="Contrast (Minimum)",
                level="AA",
                result="Only items to review",
                pages=0,
            ),
            CriterionLine(
                clause="WCAG 3.1.1",
                name="Language of Page",
                level="A",
                result="No automated issue found (a person must still check)",
                pages=0,
            ),
            CriterionLine(
                clause="WCAG 4.1.2",
                name="Name, Role, Value",
                level="A",
                result="Automated failure found",
                pages=1,
            ),
        ],  # fmt: skip
        change=ChangeSince(
            available=audit,
            lines=[
                "Compared with the audit finished on 12 November 2026, on the 2 pages that both audits covered: 1 new problem, 3 problems no longer reported, and 1 problem still reported."
            ]
            if audit
            else [
                "Change since an earlier audit is shown only for a report on one audit, because other scopes mix results from different dates."
            ],
        ),
        appendix=[
            AppendixRow(
                url="https://www.example.com/",
                title="Home",
                audited_on="26 November 2026",
                stale=False,
                critical=5,
                serious=0,
                moderate=0,
                minor=0,
                to_review=3,
            ),
            AppendixRow(
                url="https://www.example.com/about",
                title="About us",
                audited_on="12 November 2026",
                stale=not audit,
                critical=2,
                serious=2,
                moderate=0,
                minor=0,
                to_review=1,
            ),
        ],  # fmt: skip
        narrative=[],
    )
    d.narrative = build_project_narrative(d)
    if screen_reader:
        d.screen_reader = sample_screen_reader_section(hostile=hostile)
    return d
