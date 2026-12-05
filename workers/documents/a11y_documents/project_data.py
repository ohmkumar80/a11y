"""Data for the consolidated project report (ADR 0033): one document for a set of audited pages, issues listed once with the pages they affect.

Like the single-scan report, everything here is deterministic: the text is built from the numbers, nothing is written by a model, and the same
stored results always give the same report. The results used were fixed when the report was requested (``reports.result_ids``)."""

from __future__ import annotations

import base64
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from a11y_core.finding_titles import report_title
from a11y_core.rules import get_registry
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .data import (
    CONF_LABEL,
    LEGAL_LABEL,
    MAX_SHOTS,
    SEVERITIES,
    CriteriaBuckets,
    CriterionRef,
    Example,
    StandardInfo,
    _crit,
    shot_fields,
)
from .sr_section import ScreenReaderSection, load_section

MAX_ISSUES = 150
MAX_PAGES_LISTED = 25
STATUS_LABEL = "Automated audit, draft"


class IssueRow(BaseModel):
    rule: str
    title: str
    criteria: list[CriterionRef]
    severity: str
    occurrences: int
    pages: int
    page_urls: list[str]
    pages_more: int
    confidence: str
    agreement: str
    fix: list[str]
    fix_is_draft: bool
    example: Example | None


class CriterionLine(BaseModel):
    clause: str
    name: str
    level: str
    result: str
    pages: int


class AppendixRow(BaseModel):
    url: str
    title: str
    audited_on: str
    stale: bool
    critical: int
    serious: int
    moderate: int
    minor: int
    to_review: int


class ChangeSince(BaseModel):
    available: bool
    lines: list[str]


class ProjectReportData(BaseModel):
    screen_reader: ScreenReaderSection | None = None
    organization: str
    project_name: str
    title: str
    site: str
    site_host: str
    product: dict[str, str]
    logo_b64: str | None = None
    logo_mime: str | None = None
    logo_alt: str = ""
    status_label: str = STATUS_LABEL
    generated_on: str
    date_from: str
    date_to: str
    scope_mode: str
    scope_label: str
    scope_detail: str
    days: int | None
    standard: StandardInfo
    audits: int
    pages_audited: int
    pages_found: int
    stale_pages: int
    engine_versions: dict[str, str]
    rules_version: str
    severity_counts: dict[str, int]
    failures: int
    needs_review: int
    best_practices: int
    issues_total: int
    issues: list[IssueRow]
    top_issues: list[IssueRow]
    criteria: CriteriaBuckets
    criteria_lines: list[CriterionLine]
    change: ChangeSince
    appendix: list[AppendixRow]
    narrative: list[str]
    template_version: str = ""

    @property
    def logo_src(self) -> str | None:
        return (
            f"data:{self.logo_mime};base64,{self.logo_b64}"
            if self.logo_b64 and self.logo_mime
            else None
        )


RESULT_LABEL = {
    "failed": "Automated failure found",
    "needs_review": "Only items to review",
    "no_issues_found": "No automated issue found (a person must still check)",
    "not_tested": "Cannot be tested by automation (a person must check)",
}
_CONF_RANK = {"high": 0, "medium": 1, "low": 2}
_CONF_BACK = {0: "high", 1: "medium", 2: "low", 3: "review"}


def _day(d: datetime) -> str:
    return d.strftime("%d %B %Y")


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _merge(values: list[dict]) -> dict[str, str]:
    """Engine versions across the audits used: one version if they all agree, otherwise every version that was used."""
    seen: dict[str, list[str]] = {}
    for v in values:
        for k, ver in (v or {}).items():
            if ver not in seen.setdefault(k, []):
                seen[k].append(ver)
    return {k: " and ".join(sorted(vs)) for k, vs in sorted(seen.items())}


def build_narrative(d: ProjectReportData) -> list[str]:
    """Plain sentences from the numbers only. Every figure here is also in a table (a test checks it)."""
    n = d.pages_audited
    out = [
        f"{_plural(n, 'page was', 'pages were')} audited with three automated accessibility engines between {d.date_from} and {d.date_to}"
        + (
            f" ({_plural(d.pages_found, 'page', 'pages')} are listed for the project)."
            if d.scope_mode != "audit"
            else f", out of {_plural(d.pages_found, 'page', 'pages')} listed for the project."
        )
        + f" The results are checked against {d.standard.label}."
    ]
    if d.failures:
        sev = ", ".join(
            f"{d.severity_counts.get(s, 0)} {s}" for s in SEVERITIES if d.severity_counts.get(s)
        )
        out.append(
            f"The tests reported {_plural(d.failures, 'failure', 'failures')} ({sev}), caused by {_plural(d.issues_total, 'distinct problem', 'distinct problems')}."
        )
        if d.issues:
            widest = max(d.issues, key=lambda i: (i.pages, i.occurrences))
            out.append(
                f'The problem that affects the most pages is "{widest.title}": {_plural(widest.pages, "page", "pages")}.'
            )
    else:
        out.append(
            "The automated tests reported no failures. That does not mean the site conforms: automated tests cannot check every criterion."
        )
    if d.needs_review:
        out.append(
            f"A further {_plural(d.needs_review, 'item needs', 'items need')} a person to judge whether it is a problem."
        )
    f, t = len(d.criteria.failed), d.criteria.tested
    out.append(
        f"{f} of the {d.criteria.total} criteria in this standard had at least one automated failure. "
        f"Automated checks exist for {t} of the {d.criteria.total} criteria, so {d.criteria.total - t} need to be evaluated by a person."
    )
    if d.stale_pages:
        out.append(
            f"{_plural(d.stale_pages, 'result is', 'results are')} more than {d.days} days old and marked as stale in the appendix. Audit those pages again before relying on them."
        )
    return out


async def _change_since(
    db: AsyncSession, project_id, scan_id, in_scope: list[str], created_at: datetime
) -> ChangeSince:
    prev = (
        await db.execute(
            text(
                "SELECT id, finished_at FROM scan_jobs WHERE project_id=:p AND id <> :s AND status='SUCCEEDED' AND parent_scan_id IS NULL "
                "AND created_at < (SELECT created_at FROM scan_jobs WHERE id=:s) ORDER BY created_at DESC LIMIT 1"
            ),
            {"p": project_id, "s": scan_id},
        )
    ).first()
    if prev is None:
        return ChangeSince(
            available=False, lines=["There is no earlier audit of this project to compare with."]
        )
    common = [
        r[0]
        for r in (
            await db.execute(
                text(
                    "SELECT a.url FROM scan_pages a JOIN scan_pages b ON b.url = a.url AND b.scan_id = :prev AND b.status = 'OK' "
                    "WHERE a.scan_id = :now AND a.status = 'OK'"
                ),
                {"prev": prev.id, "now": scan_id},
            )
        ).all()
    ]
    if not common:
        return ChangeSince(
            available=False,
            lines=[
                "The earlier audit and this one have no page in common, so there is nothing to compare."
            ],
        )

    async def keys(sid) -> set[str]:
        rows = await db.execute(
            text(
                "SELECT DISTINCT f.cluster_key FROM scan_findings f JOIN scan_pages pg ON pg.id = f.page_id "
                "WHERE f.scan_id = :s AND f.kind = 'violation' AND f.sc && CAST(:scs AS varchar[]) AND pg.url = ANY(:urls)"
            ),
            {"s": sid, "scs": in_scope, "urls": common},
        )
        return {r[0] for r in rows.all()}

    now_k, prev_k = await keys(scan_id), await keys(prev.id)
    new, fixed, same = len(now_k - prev_k), len(prev_k - now_k), len(now_k & prev_k)
    when = _day(prev.finished_at) if prev.finished_at else "the earlier audit"
    return ChangeSince(
        available=True,
        lines=[
            f"Compared with the audit finished on {when}, on the {_plural(len(common), 'page', 'pages')} that both audits covered: "
            f"{_plural(new, 'new problem', 'new problems')}, {_plural(fixed, 'problem', 'problems')} no longer reported, and {_plural(same, 'problem', 'problems')} still reported."
        ],
    )


async def load_project_report(db: AsyncSession, rep, *, organization: str) -> ProjectReportData:
    reg = get_registry()
    standard_id = rep.standard
    if standard_id not in reg.standards:
        raise ValueError(f"unknown standard {standard_id}")
    st = reg.standards[standard_id]
    proj = (
        await db.execute(
            text(
                "SELECT name, base_url, host, product_info, branding, logo, logo_mime FROM projects WHERE id=:p"
            ),
            {"p": rep.project_id},
        )
    ).first()
    if proj is None:
        raise ValueError("the project no longer exists")
    ids = list(rep.result_ids)
    if not ids:
        raise ValueError("the report covers no pages")
    scope = rep.scope or {}
    days = scope.get("days")
    results = (
        await db.execute(
            text(
                "SELECT id, scan_id, url, title, scanned_at FROM scan_pages WHERE id = ANY(CAST(:r AS uuid[])) ORDER BY url"
            ),
            {"r": ids},
        )
    ).all()
    scans = (
        await db.execute(
            text(
                "SELECT engine_versions, rules_version FROM scan_jobs WHERE id = ANY(CAST(:s AS uuid[]))"
            ),
            {"s": list(rep.scan_ids)},
        )
    ).all()
    in_scope = [c.id for c in reg.criteria_for(standard_id)]
    cutoff = rep.created_at - timedelta(days=days) if days else None
    stale_ids = {r.id for r in results if cutoff and r.scanned_at < cutoff}

    sc_rows = (
        await db.execute(
            text(
                "SELECT DISTINCT unnest(sc) AS sc, kind FROM scan_findings WHERE page_id = ANY(CAST(:r AS uuid[]))"
            ),
            {"r": ids},
        )
    ).all()
    summary = reg.summarise(standard_id, [{"sc": [r.sc], "kind": r.kind} for r in sc_rows])
    counts = (
        await db.execute(
            text(
                "SELECT kind, severity, count(*) n FROM scan_findings WHERE page_id = ANY(CAST(:r AS uuid[])) "
                "AND (sc && CAST(:scs AS varchar[]) OR kind = 'best_practice') GROUP BY kind, severity"
            ),
            {"r": ids, "scs": in_scope},
        )
    ).all()
    sev = {s: 0 for s in SEVERITIES}
    needs = best = 0
    for r in counts:
        if r.kind == "violation":
            sev[r.severity] += r.n
        elif r.kind == "needs_review":
            needs += r.n
        else:
            best += r.n

    rows = (
        await db.execute(
            text(
                "SELECT f.cluster_key, min(f.canonical_rule_id) AS rule, min(f.title) AS title, min(array_to_string(f.sc, ',')) AS sc, "
                "min(CASE f.severity WHEN 'critical' THEN 0 WHEN 'serious' THEN 1 WHEN 'moderate' THEN 2 ELSE 3 END) AS sev, count(*) AS occ, "
                "count(DISTINCT f.page_id) AS pages, min(CASE f.confidence WHEN 'high' THEN 0 WHEN 'medium' THEN 1 WHEN 'low' THEN 2 ELSE 3 END) AS conf, "
                "max(cardinality(f.engines)) AS agree, max(cardinality(f.covering)) AS cover, array_agg(DISTINCT pg.url) AS urls "
                "FROM scan_findings f JOIN scan_pages pg ON pg.id = f.page_id "
                "WHERE f.page_id = ANY(CAST(:r AS uuid[])) AND f.kind = 'violation' AND f.sc && CAST(:scs AS varchar[]) "
                "GROUP BY f.cluster_key ORDER BY sev, pages DESC, occ DESC, rule, f.cluster_key LIMIT :lim"
            ),
            {"r": ids, "scs": in_scope, "lim": MAX_ISSUES},
        )
    ).all()
    issues_total = (
        await db.execute(
            text(
                "SELECT count(DISTINCT cluster_key) FROM scan_findings WHERE page_id = ANY(CAST(:r AS uuid[])) AND kind='violation' AND sc && CAST(:scs AS varchar[])"
            ),
            {"r": ids, "scs": in_scope},
        )
    ).scalar_one()
    issues: list[IssueRow] = []
    budget = MAX_SHOTS
    for r in rows:
        ex = (
            await db.execute(
                text(
                    "SELECT pg.id AS page_id, pg.url, f.css, f.html, f.message, f.rect FROM scan_findings f JOIN scan_pages pg ON pg.id = f.page_id "
                    "WHERE f.page_id = ANY(CAST(:r AS uuid[])) AND f.cluster_key = :k ORDER BY pg.url, f.xpath LIMIT 1"
                ),
                {"r": ids, "k": r.cluster_key},
            )
        ).first()
        title = report_title(reg, r.rule, r.title, ex.message if ex else None)
        pic: dict = {}
        if ex and budget > 0:
            pic = await shot_fields(db, ex.page_id, ex.url, ex.rect, title, ex.message)
            budget -= 1 if pic else 0
        guide = reg.content.get(r.rule)
        urls = sorted(r.urls)
        issues.append(
            IssueRow(
                rule=r.rule,
                title=title,
                criteria=[
                    _crit(reg, standard_id, c) for c in (r.sc or "").split(",") if c in reg.criteria
                ],
                severity=SEVERITIES[r.sev],
                occurrences=r.occ,
                pages=r.pages,
                page_urls=urls[:MAX_PAGES_LISTED],
                pages_more=max(0, len(urls) - MAX_PAGES_LISTED),
                confidence=CONF_LABEL.get(_CONF_BACK[r.conf], _CONF_BACK[r.conf]),
                agreement=f"{r.agree} of {max(r.cover, r.agree)} engines",
                fix=list(guide.steps[:3]) if guide else [],
                fix_is_draft=bool(guide and guide.status == "draft"),
                example=Example(page=ex.url, css=ex.css, html=ex.html, message=ex.message, **pic)
                if ex
                else None,
            )
        )

    fail_pages = {
        r.sc: r.p
        for r in (
            await db.execute(
                text(
                    "SELECT sc, count(DISTINCT page_id) AS p FROM (SELECT unnest(sc) AS sc, page_id FROM scan_findings "
                    "WHERE page_id = ANY(CAST(:r AS uuid[])) AND kind='violation') x GROUP BY sc"
                ),
                {"r": ids},
            )
        ).all()
    }
    bucket = {
        c: key
        for key in ("failed", "needs_review", "no_issues_found", "not_tested")
        for c in getattr(summary, key)
    }
    lines = [
        CriterionLine(
            clause=reg.clause(standard_id, c.id),
            name=c.name,
            level=c.level,
            result=RESULT_LABEL[bucket.get(c.id, "not_tested")],
            pages=fail_pages.get(c.id, 0),
        )
        for c in reg.criteria_for(standard_id)
    ]
    lines.sort(
        key=lambda x: [int(p) if p.isdigit() else 0 for p in x.clause.split()[-1].split(".")]
    )

    per_page: dict = {}
    for r in (
        await db.execute(
            text(
                "SELECT page_id, kind, severity, count(*) n FROM scan_findings WHERE page_id = ANY(CAST(:r AS uuid[])) "
                "AND kind IN ('violation', 'needs_review') AND sc && CAST(:scs AS varchar[]) GROUP BY page_id, kind, severity"
            ),
            {"r": ids, "scs": in_scope},
        )
    ).all():
        e = per_page.setdefault(r.page_id, {s: 0 for s in SEVERITIES} | {"review": 0})
        if r.kind == "violation":
            e[r.severity] += r.n
        else:
            e["review"] += r.n
    appendix = [
        AppendixRow(
            url=r.url,
            title=r.title or "",
            audited_on=_day(r.scanned_at),
            stale=r.id in stale_ids,
            critical=per_page.get(r.id, {}).get("critical", 0),
            serious=per_page.get(r.id, {}).get("serious", 0),
            moderate=per_page.get(r.id, {}).get("moderate", 0),
            minor=per_page.get(r.id, {}).get("minor", 0),
            to_review=per_page.get(r.id, {}).get("review", 0),
        )
        for r in results
    ]

    mode = scope.get("mode", "latest")
    first, last = min(r.scanned_at for r in results), max(r.scanned_at for r in results)
    if mode == "audit":
        label = "One audit"
        detail = f"Every page that was audited in one audit, which finished on {_day(last)}."
        change = await _change_since(db, rep.project_id, rep.scan_ids[0], in_scope, rep.created_at)
    else:
        label = (
            "The latest result for each page"
            if mode == "latest"
            else "The latest result for the chosen pages"
        )
        detail = f"{label}, taken from {_plural(len(rep.scan_ids), 'audit', 'audits')}. A result older than {days} days is marked as stale."
        change = ChangeSince(
            available=False,
            lines=[
                "Change since an earlier audit is shown only for a report on one audit, because other scopes mix results from different dates."
            ],
        )
    brand = proj.branding or {}
    info = proj.product_info or {}
    org = brand.get("organisation_name") or organization
    title = brand.get("report_title") or "Accessibility audit report"
    d = ProjectReportData(
        organization=org,
        project_name=proj.name,
        title=title,
        site=proj.base_url or "",
        site_host=proj.host or urlsplit(proj.base_url or "").hostname or proj.name,
        product={
            k: v
            for k, v in (
                ("Product", info.get("name", "")),
                ("Version", info.get("version", "")),
                ("Vendor", info.get("vendor", "")),
                ("Contact", info.get("contact", "")),
            )
            if v
        },
        logo_b64=base64.b64encode(bytes(proj.logo)).decode() if proj.logo else None,
        logo_mime=proj.logo_mime if proj.logo else None,
        logo_alt=f"Logo of {org}" if proj.logo else "",
        generated_on=_day(rep.created_at),
        date_from=_day(first),
        date_to=_day(last),
        scope_mode=mode,
        scope_label=label,
        scope_detail=detail,
        days=days,
        standard=StandardInfo(
            id=st.id,
            label=st.label,
            legal_status=st.legal_status,
            legal_label=LEGAL_LABEL.get(st.legal_status, st.legal_status),
            citation=st.citation,
            notes=st.notes,
            mapping_review=reg.review["status"],
        ),  # fmt: skip
        audits=len(rep.scan_ids),
        pages_audited=len(results),
        pages_found=int(scope.get("pages_found", len(results))),
        stale_pages=len(stale_ids),
        engine_versions=_merge([s.engine_versions for s in scans]),
        rules_version=" and ".join(
            sorted({s.rules_version or reg.standards_version for s in scans})
        )
        or reg.standards_version,
        severity_counts=sev,
        failures=sum(sev.values()),
        needs_review=needs,
        best_practices=best,
        issues_total=issues_total,
        issues=issues,
        top_issues=issues[:5],
        criteria=CriteriaBuckets(
            failed=[_crit(reg, standard_id, c) for c in summary.failed],
            needs_review=[_crit(reg, standard_id, c) for c in summary.needs_review],
            no_issues_found=[_crit(reg, standard_id, c) for c in summary.no_issues_found],
            not_tested=[_crit(reg, standard_id, c) for c in summary.not_tested],
            tested=summary.automated_coverage[0],
            total=summary.automated_coverage[1],
        ),
        criteria_lines=lines,
        change=change,
        appendix=appendix,
        narrative=[],
    )
    d.narrative = build_narrative(d)
    d.screen_reader = await load_section(db, ids, standard_id, pages_audited=len(results))
    return d
