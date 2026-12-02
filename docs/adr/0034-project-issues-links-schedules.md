# ADR 0034: Issues that last, share links, schedules, the project API and project types

- **Status:** Accepted
- **Date:** 2026-12-03
- **Builds on:** ADR 0030 to 0033, PROJECT_PLAN 3.25 slice E

## Persistent issues (US-376 to US-378)
- **An issue is one problem on one site**, identified by the finding's `cluster_key` (the rule plus the element's selector, the same key that groups findings in a
  scan). A project has one issue for each key it has ever seen. An issue records the pages it was found on (`project_issue_pages`, with whether it is still
  found there), when it was first and last seen, and the audits those were.
- **Status** is `open`, `fixed`, `ignored` or `accepted_risk`.
  - Automatic: a new problem is `open`. It becomes `fixed` only when *every page it was found on has been audited again and no longer has it*. An audit of a few
    pages never marks something fixed that it did not look at. A fixed issue that is found again is reopened, and the history says so.
  - By a person: any status can be chosen by a contributor or manager. `ignored` and `accepted_risk` need a reason, which is kept. Those two statuses
    carry into the next audit: the problem is still recorded as found, but it is not reopened and does not count as new.
- **Everything that happens to an issue is an event** (detected, resolved, reopened, status changed, assigned, commented), with who did it and which audit
  it belongs to. That is the issue's history and the source of "what changed since last time".
- **Issues are brought up to date from audits, in order**, as each project audit finishes, and again on demand for any project audit not yet counted
  (`scan_jobs.issues_synced_at`), so audits saved into a project later, and audits from before this feature, are included.
- **Assignees and comments.** A contributor or manager assigns an issue to a person who can see the project, and anyone who is a contributor or above comments.
  Viewers read. The person assigned, and people who commented before, are told by the existing notification system (email and in-app, with the
  recipient's preferences). A person is never told about their own action.
- **Fixes are reused, honestly.** The existing fix cache already reuses a fix for the identical element. For an issue that comes back in a later audit with a
  slightly different element, a fix already worked out for the same issue in the same project is offered again at no credit, with a note that it came from
  an earlier audit and must be checked against this element. A colour fix is never reused: it is worked out from the measurements and costs nothing.

## Share links (US-379)
A manager or an organisation administrator creates a **read-only link** for someone outside the organisation (an auditor, a client). It shows the project's
health, its issues with their status, and the finished reports. It never shows people, assignees, comments, the activity log, settings or anything that
could be changed. A link has a label, an expiry (at most 90 days) and can be revoked at once; at most ten are active per project. Only a hash of the token is
stored, and the token is shown once, in the address after a `#` so it is not sent to servers or leaked in referrer headers. Use is counted and each
creation and revocation is in the audit log. Responses are not cached and not indexed.

## Scheduled re-audits (US-380)
A contributor or manager schedules an audit of chosen pages daily, weekly or monthly. Each run starts an ordinary audit of those pages (ADR 0032) as the person who
set it up, so credits are reserved, charged per page audited and returned as usual. If a run cannot start (not enough credits, the person is no longer a
contributor, no page can be audited) it is skipped, the reason is recorded and the person is told; the schedule carries on at the next time. Issues are updated
from every scheduled audit, and each schedule shows what changed in its latest run: new, no longer found, and reopened. At most five schedules per project.

## The project API (US-381)
`/v1/projects`, `/v1/projects/{id}`, `/pages`, `/issues`, `/audits` and `/reports`, with the scopes `projects:read` and `projects:write`. They call the same code as the
web app, so visibility, plan limits, credits and rate limits are the same. A key acts as the person who created it, without administrator rights, so it
sees the projects that person can see.

## Project types (US-382)
`type` is `website` or `documents`. A documents project holds uploaded documents (PDF, Word, PowerPoint) and shows their results; it has no site
address, pages, discovery or consolidated report. Mobile apps have no audit engine yet, so there is no mobile type until their phase.

Every route that names a document first checks that, if the document is kept in a project, the person can see that project; the public API does the same. A fixed
copy stays in its source's project. Uploading into a project is built; moving a document that already exists into one is not.

## Not decided here
Webhooks for issue events, issue comments through the API, mentions, and moving an existing document into a project.
