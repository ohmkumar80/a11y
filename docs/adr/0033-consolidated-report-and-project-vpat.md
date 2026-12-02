# ADR 0033: One consolidated report per audit, and one VPAT per project

- **Status:** Accepted
- **Date:** 2026-12-03
- **Builds on:** ADR 0030 to 0032, PROJECT_PLAN 3.14 (report templates and gates), 3.25 slice D

## Why
A scan had its own report and its own VPAT draft, so an audit of 40 pages produced either one report that was the whole scan or, in practice, one document per
scan. People asked for one document that covers what was audited, says what it covers, and lists each problem once with every page it affects.

## Decisions
- **One new template, `project_report`, used for every scope.** It is not a template per page. Sections, in order: cover; summary (pages audited out of
  pages found, failures by severity, the five most important issues, and the change since the audit before it); scope and method; criteria table;
  issues by root cause; one-row-per-page appendix. It is registered like the other templates (versioned, hashed, rendered in the sandboxed Jinja
  environment, checked by `check_template_html`) and has a Word twin and a CSV.
- **The same gates as every report.** PDF: veraPDF PDF/UA-1. Word: the structure check (title, language, real headings, repeating table headers,
  alternative text on every picture). CSV: the schema check. A file that fails is never stored or offered.
- **Scope is chosen explicitly and frozen when the report is requested.**
  - *This audit*: the pages that got a result in one audit.
  - *Latest result per page, last N days*: for every page of the project, its most recent result. A result older than N days is **stale**: it is
    still in the report, flagged as stale in the appendix and counted in the summary.
  - *Chosen pages*: the same, for the pages that were picked.
  The exact results used (`result_ids`) and the audits they came from (`scan_ids`) are stored on the report, with the page count at that moment, so a
  report can be explained and rebuilt later whatever has happened since. The cover states the date range of the results.
- **Honest wording.** The cover says "Automated audit, draft". The summary never says a site conforms, the criteria table says which criteria
  automation cannot test, and a stale result is marked. Nothing in the document is model-written.
- **Change since the last audit** is given for the *audit* scope only: the audit before it in the project, compared by problem (same rule and element
  pattern), as new, fixed and unchanged. For the other scopes there is no single "before", and the report says so.
- **Branding and product details come from the project.** Report title, organisation name and logo go on the cover (the logo has alternative text);
  product name, version and contact go in the details table. Nothing is entered again per report.
- **CSV** stays one row per finding and page, because developers filter it. It gains the date each page was audited and whether the result is stale.
- **The project VPAT** is built from the latest result for every audited page of the project (no age limit; the draft says which results it used and their
  dates). The rules of the existing VPAT stand: automation can suggest "Does Not Support" or "Partially Supports" and never "Supports"; a person edits,
  must explain, and signs off; nothing can be exported before sign-off. Only organisation administrators create, edit, sign off and export VPATs, as today.
  A project has one VPAT draft per standard and edition. When newer results arrive, a person reopens the VPAT (which removes the sign-off) and chooses
  "Rebuild from the latest results", which replaces the drafted rows, including any edits to them, after a warning. A signed-off VPAT cannot be rebuilt.
- **Visibility.** A project report is visible to the people who can see its project (ADR 0030): the API checks the project before every read, like
  scans. A report needs at least one result; an audit still running, or a project with no results, cannot be reported on.

## Not built here
- Persistent issue status across audits, assignees, share links, scheduled reports (slice E).
- Comparing two arbitrary audits, and trend charts in the document.
