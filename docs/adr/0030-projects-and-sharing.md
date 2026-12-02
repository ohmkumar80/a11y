# ADR 0030: Projects and sharing

- **Status:** Accepted
- **Date:** 2026-12-02
- **Builds on:** ADR 0007 (egress proxy and domain rules), the row-level security rules in PROJECT_PLAN 3.4, and PROJECT_PLAN 3.25 (decisions 31 to 33)

## Why
Web audits were a flat list of scans, and the site address, verification, standards and crawl settings were entered again each time. Colleagues could not
share work. Page discovery, page selection, one consolidated report, logged-in journeys and monitoring all need a container to attach to. That container
is a **project**: one site, with its defaults, its people and its audits.

## Decisions
- **A project belongs to one organisation** and holds, once: name, site address and host, default standards, crawl settings, product details for the VPAT,
  branding, visibility and members. `type` is `website`; documents and mobile apps may reuse the container later.
- **Only organisation administrators create, archive and restore projects** (decision 31). Letting members create them is a possible later setting and is
  not built.
- **Visibility is `organisation` (the default) or `members`.**
  - `organisation`: everyone in the organisation can see the project and is a *viewer*. Named people can be raised to contributor or manager.
  - `members`: only the named people and organisation administrators can see it.
  - Organisation administrators can always see and manage every project. They are not listed as members.
- **Roles.** *Viewer* reads results and reports. *Contributor* also runs audits and saves a quick check into the project. *Manager* also edits the project's
  settings and its people. Archiving stays with organisation administrators. A person's seat is unchanged whatever their project roles.
- **The row-level security rule** has two parts. The existing organisation rule (`organization_id = app_org_id()`) always applies. On `projects` there is
  also a visibility rule: `visibility = 'organisation'` or `app_is_org_admin()` or `app_user_id()` is in `projects.member_ids`. `project_members` rows
  are visible exactly when their project is. Inserting a project needs an organisation administrator, and nothing deletes one (archive only).
- **`member_ids` repeats the member list on purpose.** A policy on `projects` that looked into `project_members`, whose own policy looks back at
  `projects`, is a loop Postgres refuses. So the user ids are copied onto the project row; the API changes both in one transaction and a test checks
  they agree. Who may *change* a project (manager, contributor, viewer) is checked in the API, not in row-level security.
- **The session carries the person.** `tenant_session` gains optional `user_id` and `org_admin`, set with `set_config(..., true)` like `app.org_id`.
  A session without them sees no named-people project: it fails closed. Workers and the sweeper are trusted server code acting for the organisation, so
  they open their sessions as organisation administrators; that value is never taken from a request.
- **Scans inside a project are protected in the API, not in row-level security.** Scan tables keep the organisation rule so workers, the sweeper and the
  public API are unchanged. Every route that reads a scan, its findings, its pages, its screenshots, its reports or a fix by id checks
  `scan_jobs.project_id` against `projects`, which row-level security filters, so a person who cannot see the project gets "not found", and lists leave
  those scans out. VPAT routes are organisation-administrator only, and administrators see every project. An API key acts as the person who made it,
  without administrator rights, so it follows the same rule. Moving the rule into the scan tables is possible later and is a larger
  change. A test covers it.
- **Domain verification is reused.** The project's host is looked up in `verified_domains`. The project page shows the status and the guided steps to every
  person who can manage the project; the Verify action stays organisation-administrator only, as for the Workspace domains panel.
- **Quick check stays.** A scan with no project is a quick check. A contributor (or above) can save it into a project afterwards; nothing else about a quick
  check changes.
- **Activity log.** Project changes are written to the existing audit log with `project.*` actions and the project id in the detail. The project's activity
  list shows them only to people who can see the project.
- **Existing audits** are grouped into projects inside the database migration (decision 33): one project per organisation and host (lower case, without
  `www.`), visible to the organisation, for hosts with two or more audits or any crawl; hosts with a single one-page audit go to an organisation-wide
  "Quick checks" project. Nothing is deleted and there is no undo.

## Not built yet
- Pages, discovery, selecting pages and the consolidated report (slices B to D).
- Limits per plan (projects, pages indexed) arrive with slice B.
- Persistent issues, assignees, comments, share links, scheduled re-audits and `/v1` project endpoints (slice E).
- The organisation setting that lets members create projects (US-358).
