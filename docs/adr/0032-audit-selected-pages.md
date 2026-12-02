# ADR 0032: Auditing chosen pages, and one credit per page

- **Status:** Accepted
- **Date:** 2026-12-03
- **Builds on:** ADR 0030 (projects), ADR 0031 (page discovery), PROJECT_PLAN 3.5 and 3.25 (decision 32)

## How credits were counted before
A scan reserved **one** `urls_monthly` credit for the whole job, whatever it covered. A crawl of 25 pages cost one credit; `pages_per_scan` only limited how
big a crawl could be. A start page that failed for the customer's reason (bad address, unreachable site) kept the credit; a platform failure gave it back.
That rule cannot price "audit these 40 pages", so it conflicts with decision 32 for any audit of chosen pages.

## Decisions
- **A new scan mode, `pages`, audits exactly the pages that were chosen.** The chosen addresses are stored with the scan (`scan_job_pages`, in order). The
  scanner visits those and nothing else: no links are followed. `single` and `crawl` scans are unchanged and still cost one credit each. Whether crawls
  should also be priced per page is a pricing question for the owner and is not changed here.
- **One credit per page audited.** All credits for the audit are reserved when it starts (the quota check is one atomic step, so two audits cannot both
  take the last credits). When the audit ends, one credit is kept for each page that was actually audited. Every other page gives its credit back:
  a page that could not be reached, was blocked by robots.txt or was not reached because the audit stopped. This is deliberately more generous than
  the single-scan rule, because the pages come from a list we found ourselves and the person should never pay for a page that has no result.
  A scan that is lost to a worker failure keeps the credits only for the pages that did get a result.
- **The cost is shown before the run.** The preview gives the number of pages, the credits, the balance now and after, the pages that cannot be audited
  and why, and the limits that apply. Nothing is reserved until the person confirms.
- **What can be chosen.** Pages that were found without a problem, or that were added and have not been checked yet. Not choosable: pages that redirect (audit
  where they lead), pages with an error, pages blocked by robots.txt, excluded pages and pages that are gone from the site. An audit has at most
  `pages_per_scan` pages (the plan limit that already exists) and never more than the platform ceiling `scan.engines.max_pages_cap`.
- **Verified sites.** More than `scan.engines.unverified_crawl_pages` pages in one audit needs the site's ownership verified, the same rule as for large
  crawls.
- **One page per template.** For each template group (ADR 0031) one representative is chosen: the page closest to the home page, then the shortest address.
  Pages whose template is not known yet are not chosen by this and are counted in the answer.
- **Re-running failed pages** starts a new audit over the pages of an audit that have no result, linked to the first (`parent_scan_id`) and priced the same
  way. Reports in slice D combine results across audits by page.
- **Progress and notification.** Each chosen page shows waiting, done or the reason it failed. People can leave; the person who started the audit is told when
  it finishes (the existing scan-finished notification, which names the project's pages instead of one address).

## Not decided here
- Whether `single` and `crawl` scans should also be charged per page. Changing it moves every plan's `urls_monthly` number.
