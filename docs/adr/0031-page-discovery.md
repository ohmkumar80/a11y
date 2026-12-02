# ADR 0031: Page discovery for projects

- **Status:** Accepted
- **Date:** 2026-12-02
- **Builds on:** ADR 0007 (egress proxy), ADR 0030 (projects), PROJECT_PLAN 3.25 slice B

## Why
A project needs to know which pages its site has before anyone chooses what to audit. Finding pages must be cheap, must not use audit credits, and
must not become a way to hammer or map a site we do not control.

## Decisions
- **A discovery run is a plain HTTP crawl, not a browser run.** No accessibility engine runs and no audit credit is used. It reads `robots.txt`,
  every sitemap it points to (and `/sitemap.xml`), and follows same-site links from the project's address down to the project's crawl depth. Every
  request goes through the same egress proxy as the scanner (ADR 0007), so each hop, including redirects, is checked against the public-address and
  port rules. Pages that only exist after JavaScript runs are found through the sitemap, or can be added by hand; a browser-rendered discovery is a
  possible later option.
- **Politeness.** robots.txt is honoured: a disallowed page is recorded as "blocked by robots.txt" and never fetched. Requests start no faster than
  the politeness delay (default 250 ms) and at most four at a time. Asset files (pdf, images, scripts and so on) are not indexed.
- **What a page records.** Normalised address (lower-case host, no fragment, no default port, tracking parameters removed, query parameters sorted),
  title, section (the first path segment; empty for the home page), the HTTP status, depth, where it came from (`sitemap`, `link`, `manual`, `csv`),
  when it was first and last seen, and a **template key**.
- **Template key (structural fingerprint).** The set of paths of structural elements (landmarks, headings, lists, tables, forms and similar, no text, no
  attributes, no counts) is hashed. Pages built from one template give the same key whatever their text or the length of their lists; a different
  layout gives a different key. It is deliberately coarse and is a convenience for choosing representatives, not a statement about design.
- **Redirects.** A redirect inside the site is recorded as its own row pointing at the final address, and the final page is recorded normally. A redirect
  loop, too many hops, or a redirect to another site is recorded with a code and not followed. A link cycle is harmless: every address is visited once.
  Addresses that differ only in query values are limited to three per path and parameter-name set, so a calendar cannot generate pages forever.
- **Re-crawl.** A run compares with the page list. Pages not seen again are marked *removed from the site* (kept in the list, hidden by default),
  but only when the run was not cut short by a cap. Pages added by hand or CSV are never marked removed. New pages and pages whose title, template or
  status changed are listed on the run. Pages that match an exclude pattern are not indexed.
- **Excluding.** Patterns (for example `/admin/*`, matched against the path and query) are part of the project's crawl rules. A page can also be excluded or
  included by hand. Excluded pages stay in the list.
- **Caps, as plan entitlements.** `pages_per_project` (pages indexed in one project) and `projects_max` (projects in an organisation, not counting
  Quick checks and archived projects), both edited in the admin plan screen. A platform ceiling and rate limits are the `discovery.limits`
  setting: runs per organisation per hour, a wait between runs of one project, one run at a time per organisation, and the number of pages a site we
  have not verified can have indexed (default 50, separate from the scanner's `unverified_crawl_pages` because discovery is cheap). Above that number the site's
  ownership must be verified in the project settings, the same rule as for large crawls.
- **Visibility.** Pages and runs follow their project: a person who cannot see the project cannot see its pages (row-level security through the
  project). Workers act for the organisation and so open their sessions as administrators (ADR 0030).
- **Not built here.** Choosing pages and auditing them (slice C), discovery that renders JavaScript, scheduled discovery, and a notification when a run finishes.
