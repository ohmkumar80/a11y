# User stories and status

This is [PROJECT_PLAN.md](PROJECT_PLAN.md) rewritten as user stories. Each row is one story. The plan stays the source of truth for scope and design. This file is the tracker for what is done.

**Last updated:** 2026-12-03. Status comes from the repository (branch `phase-1`, not yet merged) and the test runs recorded in the plan.

## How to read this

| Status | Meaning |
|---|---|
| **Done** | Built, tested and visible in the running app. A "draft" note means a human specialist must still review the content. |
| **Partly** | Some of the story works. The Notes column says what is missing. |
| **Not started** | Due in the current stage, but no work yet. |
| **Deferred** | Needs the owner's input or a person outside the code (a specialist, an accountant, an account). Agreed on 2026-11-28 to move to the final phase. |
| **Later** | Belongs to Phase 2 to 5 and is not due yet. |

**Personas.** *Visitor* (someone on the public site), *Member* (a person in a customer organisation), *Org admin* (the company admin of a customer), *Enterprise admin* (an org admin on the Enterprise plan), *Developer* (someone integrating through the API), *Platform admin* (our Super Admin), *Billing admin*, *Content editor / Reviewer / Publisher*, *Support agent*, *Accessibility lead* (our own owner of accessibility), *Ops owner*, *Business owner*.

**Build order (decided 2026-11-28):** Phase 0, 1, then **3**, then 2, 4, 5. The phase numbers did not change; documents and eBooks now come before the deep web audit. Four items move into Phase 3 (upload safety, per-organisation data policy, granular admin roles and human review cost); they are marked below.

**Priority change (2026-12-01):** the Enterprise security track in E23 (own S3 storage and own AI models, plan 3.22) is built next, ahead of the remaining Phase 3 slices, for a customer demo around 2026-12-08. Stories marked "Demo slice" must work for that date; the rest of E23 follows it.

**Stages.** 0 = Foundations, 1a = sellable to design partners, 1b = breadth and hardening, 2 to 5 = later phases.

**Definition of done for every UI story** (plan section 2.7): keyboard operable, correct names and roles, no axe violations in light and dark, works at 200% zoom and 320px, drag actions have a single-pointer alternative, targets at least 24 by 24px, live updates announced sensibly, checked with a screen reader.

---

## Summary

| Status | Stories |
|---|---|
| Done | 161 |
| Partly | 14 |
| Not started | 30 |
| Deferred | 27 |
| Later | 81 |
| **Total** | **313** |

| Epic | Done | Partly | Not started | Deferred | Later |
|---|---|---|---|---|---|
| E1. Our own product is accessible (plan section 2) | 5 | 4 | 1 | 2 | 3 |
| E2. Generated files are accessible (plan section 2.5) | 3 | 0 | 0 | 0 | 1 |
| E3. Foundations (Phase 0) | 8 | 0 | 2 | 0 | 0 |
| E4. Accounts, organisations, trial and seats | 7 | 0 | 2 | 0 | 0 |
| E5. Plans, quotas, coupons and pricing (plan 3.5 and 3.19) | 5 | 0 | 0 | 3 | 3 |
| E6. Admin-configurable platform (plan 3.11) | 8 | 1 | 1 | 2 | 3 |
| E7. AI gateway, tiering and validation (plan 3.7, 3.11.2, 3.13) | 5 | 1 | 3 | 1 | 0 |
| E8. Web scanner (plan 3.2, 3.6) | 11 | 0 | 1 | 0 | 0 |
| E9. Standards and rules (plan 3.8) | 3 | 0 | 0 | 1 | 0 |
| E10. Findings, Fix Workbench and code fixes (plan 3.13) | 7 | 0 | 4 | 0 | 0 |
| E11. Reports and VPAT (plan 3.14) | 6 | 0 | 0 | 1 | 0 |
| E12. Notifications and templates (plan 3.14) | 5 | 0 | 3 | 0 | 1 |
| E13. Public API and webhooks (plan 3.17) | 6 | 0 | 1 | 0 | 5 |
| E14. Reliability and operations (plan 3.15) | 3 | 2 | 1 | 0 | 2 |
| E15. Billing with Razorpay (plan 3.16) | 0 | 0 | 0 | 6 | 3 |
| E16. Security and trust (plan 3.6, 3.18) | 2 | 0 | 1 | 6 | 1 |
| E17. Knowledge base and Content Agent (plan 3.20) | 0 | 0 | 0 | 0 | 6 |
| E18. Phase 2: deep web audit and monetisation (built after Phase 3) | 0 | 1 | 0 | 0 | 6 |
| E19. Phase 3: documents and eBooks (built before Phase 2) | 0 | 0 | 0 | 0 | 8 |
| E20. Phase 4: audio and video | 0 | 0 | 0 | 0 | 5 |
| E21. Phase 5: mobile, refunds and support | 0 | 0 | 0 | 0 | 7 |
| E22. Decisions the plan needs (plan section 5) | 4 | 1 | 0 | 5 | 0 |
| E23. Enterprise security: own storage and own models (plan 3.22), first priority of Phase 2 | 12 | 2 | 0 | 0 | 4 |
| E24. AI tools hub (plan 3.23) | 12 | 0 | 1 | 0 | 2 |
| E25. AI cost and usage visibility (plan 3.24) | 1 | 2 | 8 | 0 | 9 |
| E26. Projects, page discovery and one consolidated report (plan 3.25) | 32 | 0 | 0 | 0 | 1 |
| E27. Screen reader audit (plan 3.3) | 16 | 0 | 1 | 0 | 11 |

**What the numbers say.** The large Phase 1 features that need no outside input are built. The stories still open for Phase 1 are Razorpay billing and `price_quote`, the items that need a person (a specialist, an accountant, counsel, a human audit, the owner's decisions), and a list of small gaps (organisation logo, removing a team member, mark-as-fixed in the Workbench, a dead-letter queue, tracing and metrics, and similar). Phases 2 to 5 have not started, by design.

**Not yet verified.** These statuses come from the repository and test runs on a local branch. CI has never run on GitHub, and no manual screen reader pass has been done.

---

## E1. Our own product is accessible (plan section 2)

| ID | As a | I want | So that | Stage | Status | Notes |
|---|---|---|---|---|---|---|
| US-001 | Member using a screen reader | every screen to meet WCAG 2.2 AA | I can use the product without help | 0 | Done | Axe runs on every route in light and dark in CI. Manual NVDA and VoiceOver pass is still outstanding (US-009) |
| US-002 | Developer on our team | accessibility checks to block a merge | accessibility never regresses | 0 | Done | Lint, Storybook axe, component tests with keyboard checks, e2e axe, contrast check on tokens (`.github/workflows/ci.yml`). CI has not yet run on GitHub |
| US-003 | Keyboard user | a skip link, landmarks, one h1, a unique page title per route, and a route-change announcement | I always know where I am | 0 | Done | A unique-title test covers every route including `?id=` pages |
| US-004 | Low-vision user | sufficient contrast, visible focus, reflow at 320px, reduced motion, forced colours | the UI works for my settings | 0 | Partly | Contrast, focus and reflow are gated. Forced-colours snapshot is not a gate yet |
| US-005 | Member | charts to have a table view, text summary and non-colour cues | I can read the data | 1a | Partly | Quota meters have text values. Charts are not built yet, so the chart rule is untested |
| US-006 | Member | live scan progress that does not flood my screen reader | I can follow a scan calmly | 1a | Done | One polite live region with milestone updates |
| US-007 | Member | forms with labels, inline errors, an error summary and no redundant entry | I can finish them (SC 3.3.7, 3.3.8) | 0 | Done | Shared `Form` component; no CAPTCHA |
| US-008 | Member | the same help link on every page | I can always find help (SC 3.2.6) | 0 | Partly | A `/help` page exists. Confirm the link on every dashboard |
| US-009 | Accessibility lead | a manual release pass with NVDA, JAWS, VoiceOver and TalkBack, plus a keyboard, high-contrast and voice-control pass | automated checks are not our only evidence | 1b | Deferred | Needs a person. Part of the final-phase list |
| US-010 | Accessibility lead | paid usability sessions with disabled users each quarter | we learn what automation misses | 2 | Later | |
| US-011 | Nightly build | our own scanner and a virtual screen reader to run against staging | we dogfood the product | 2 | Later | Needs a staging environment |
| US-012 | Visitor | an Accessibility Statement with our target, known issues and a feedback contact | I know how we stand | 1b | Partly | `/accessibility` page exists. Needs a refresh once the human audit is done |
| US-013 | Business owner | our own ACR (VPAT 2.5 INT) from a human audit | we can show enterprise buyers our own conformance | 1b | Deferred | Needs a human audit |
| US-014 | Visitor | an accessible feedback channel with a committed response time | I can report a barrier | 1b | Not started | The support-ticket "accessibility barrier" category (US-265) is the planned channel |
| US-015 | Org admin | brand colours checked for contrast when saved | a customer theme cannot break our UI | 2 | Later | |

## E2. Generated files are accessible (plan section 2.5)

| ID | As a | I want | So that | Stage | Status | Notes |
|---|---|---|---|---|---|---|
| US-020 | Member | the audit PDF to be tagged PDF/UA-1 and pass veraPDF before I can download it | I can share it with anyone | 1a | Done | WeasyPrint plus veraPDF gate (ADR 0008) |
| US-021 | Member | the VPAT DOCX to use real headings, repeating table headers and alt text | it is usable in a screen reader | 1a | Done | Structure check in CI on golden samples |
| US-022 | Member | a CSV export with UTF-8, BOM and a header row | it opens correctly in spreadsheets | 1a | Done | Schema test |
| US-023 | Member | remediated customer files to be re-validated before delivery | I never get a broken file | 3 | Later | |

## E3. Foundations (Phase 0)

| ID | As a | I want | So that | Stage | Status | Notes |
|---|---|---|---|---|---|---|
| US-030 | Developer on our team | a monorepo, one-command `docker compose up`, `.env.example` and a Makefile | I can run the whole stack | 0 | Done | |
| US-031 | Developer on our team | a CI pipeline with lint, types, tests, migration check, accessibility gates, container builds and secret scanning | quality is enforced | 0 | Done | `ci.yml` exists. It has never run on GitHub because nothing is pushed yet |
| US-032 | Developer on our team | a UI package with tokens, React Aria components and Storybook | screens share one accessible base | 0 | Done | Button, Link, TextField, Select, Dialog, Table, Tabs, Toast, Meter, Card and more |
| US-033 | Member | an app shell with landmarks, skip link, route announcer and error pages | navigation works for everyone | 0 | Done | |
| US-034 | Visitor | to sign up, verify my email, log in, reset my password and accept an invite | I can get started | 0 | Done | Short-lived access tokens, refresh cookie |
| US-035 | Developer on our team | row-level security and an isolation test suite | one customer never sees another's data | 0 | Done | ADR 0005 |
| US-036 | Developer on our team | structured logs with trace ids, OpenTelemetry, Prometheus and Grafana in compose | we can observe the system | 0 | Not started | No tracing or metrics stack is wired in yet |
| US-037 | Developer on our team | a `PaymentProvider` interface and a fake provider | billing code is testable | 0 | Not started | Comes with the Razorpay work (US-190) |
| US-038 | Developer on our team | ADRs for the main architecture choices | decisions are recorded | 0 | Done | ADRs 0001 to 0019 |
| US-039 | Developer on our team | a template system with versioned storage and a sandboxed renderer | emails and reports are editable and safe | 0 | Done | Notification templates built (ADR 0013); report templates in code |

## E4. Accounts, organisations, trial and seats

| ID | As a | I want | So that | Stage | Status | Notes |
|---|---|---|---|---|---|---|
| US-050 | Visitor | to start a 14-day trial for my company | I can try it | 1a | Done | |
| US-051 | Org admin | to invite people and see "X of Y seats used" | I manage my team | 1a | Done | Seat guard is race-safe |
| US-052 | Org admin | an upgrade prompt when seats or quota run out | I know what to do next | 1a | Done | Structured error the UI renders |
| US-053 | Org admin | a read-only locked state when the trial ends | my data is kept but I cannot scan | 1a | Done | `LOCKED_READ_ONLY` |
| US-054 | Org admin | to see my plan, quota meters and coupon | I know my limits | 1a | Done | `/org` |
| US-055 | Org admin | to upload my company logo | reports carry our brand | 1a | Not started | Plan lists "branding (logo only)" under `/org` |
| US-056 | Org admin | to remove a team member | people who leave lose access | 1b | Not started | Listed with the org endpoints in plan 3.17 |
| US-057 | Platform admin | a tenant directory with manual plan assignment and trial funnel counts | I can support customers | 1a | Done | `/admin` Organisations |
| US-058 | Platform admin | to give one organisation an exception to its plan, with a reason and an end date | I can make a special deal without a new plan | 1b | Done | Overrides (ADR 0019); audited |

## E5. Plans, quotas, coupons and pricing (plan 3.5 and 3.19)

| ID | As a | I want | So that | Stage | Status | Notes |
|---|---|---|---|---|---|---|
| US-060 | Platform admin | to manage plans and entitlements in the admin | I change commercial terms without a deploy | 1a | Done | Launch limits are placeholders |
| US-061 | Platform admin | quota reservations that cannot overspend under parallel requests | a plan limit is a real limit | 1a | Done | Concurrency tests pass |
| US-062 | Platform admin | coupons with terms and redemption limits | I can run promotions | 1a | Done | |
| US-063 | Platform admin | bulk coupon batches with a campaign report and a kill switch | I can run a campaign | 1b | Done | ADR 0019 |
| US-064 | Org admin | credits for AI code fixes that are only used when a fix is accepted | I pay only for useful fixes | 1b | Done | `ai_code_fixes_monthly` meter; recipes, cache and failures are free |
| US-065 | Platform admin | one pure `price_quote` function used by checkout, Payment Links, invoices and previews | prices are never inconsistent | 1a | Deferred | Built together with Razorpay |
| US-066 | Platform admin | plan versions that never change after publishing, with grandfathering and notice before a move | a price edit never changes an existing bill | 1b | Deferred | Comes with `price_quote` |
| US-067 | Platform admin | a total discount cap and a stacking policy | discounts cannot reach near-free | 1b | Deferred | Comes with `price_quote` |
| US-068 | Platform admin | automatic promotions, add-ons and top-ups | I can sell more flexibly | 2 | Later | |
| US-069 | Business owner | eligibility discounts (non-profit, education, government) and partner or referral attribution | I can serve these segments | 2 | Later | |
| US-070 | Business owner | coupon analytics and a pricing page generated from published plans | marketing and billing always match | 2 | Later | |

## E6. Admin-configurable platform (plan 3.11)

| ID | As a | I want | So that | Stage | Status | Notes |
|---|---|---|---|---|---|---|
| US-080 | Platform admin | typed settings with global, plan and organisation scopes, versions, audit and rollback | I can change behaviour safely without a redeploy | 0 | Done | ADR 0006 |
| US-081 | Platform admin | secrets that are write-only and encrypted | keys are never shown again | 0 | Done | |
| US-082 | Platform admin | forms generated from each setting's schema | every setting has an accessible editor | 0 | Done | |
| US-083 | Platform admin | draft, publish and "high risk" guards on dangerous settings | a bad edit cannot break production | 0 | Done | |
| US-084 | Platform admin | to set the two-step verification policy per admin group | I can turn it off in development and require it in production | 1a | Done | ADR 0010. Off is refused in production |
| US-085 | Platform admin | to choose the email provider and test the connection | I can switch mail servers without a deploy | 1b | Done | ADR 0016; password encrypted |
| US-086 | Platform admin | feature flags per plan or organisation | I can roll features out gradually | 1b | Done | ADR 0016 |
| US-087 | Platform admin | to set legal page content and see public pages with footer links | legal text lives in settings | 1b | Partly | Mechanism done. No legal text is shipped on purpose; the owner or counsel writes it |
| US-088 | Platform admin | scan engine settings, including screenshot options | I tune scanning without code | 1a | Done | |
| US-089 | Platform admin | granular admin roles | each admin gets only the access they need | 1b | Deferred | Needs the owner to decide who may do what. Also needed by the Phase 3 review console, so it must land before US-242 |
| US-090 | Platform admin | two-person approval for high-risk changes | one person cannot make a damaging change alone | 1b | Deferred | Same decision as US-089 |
| US-091 | Platform admin | an editor and preview for report templates | I can edit report wording | 1a | Not started | Plan lists an admin template editor. Email wording is editable (US-132) |
| US-092 | Platform admin | a payment gateway registry and tax settings | I can change payment setup in the admin | 2 | Later | |
| US-093 | Platform admin | prompt versioning with evaluation-gated activation and staged rollouts | prompt changes are safe | 2 | Later | |
| US-094 | Platform admin | per-organisation data policy (regions, retention, zero-retention AI use) | enterprise data rules are honoured for uploaded files | 3 | Later | Moved forward from Phase 2 |

## E7. AI gateway, tiering and validation (plan 3.7, 3.11.2, 3.13)

| ID | As a | I want | So that | Stage | Status | Notes |
|---|---|---|---|---|---|---|
| US-100 | Platform admin | to add AI providers and models as data and route each task | providers are swappable | 1a | Done | DeepSeek, Azure OpenAI, OpenAI, OpenAI-compatible, Anthropic and a fake provider |
| US-101 | Platform admin | automatic fallback to another provider when one fails | an outage does not stop work | 1a | Done | Works across vendors |
| US-102 | Platform admin | "Test connection" and quick-add for a provider | I do not save a broken key | 1a | Done | |
| US-103 | Platform admin | per-task budgets and metering | AI cost is capped and visible | 1a | Partly | Metering and budgets exist; model prices start at 0 and need setting (now editable in /admin > AI costs, which also lists models used without a price). The per-tenant cost view is built; per-tenant caps are not |
| US-104 | Enterprise admin | to use my own AI provider key | my data stays under my own contract | 1a | Done | `/org/ai`, SSRF-guarded. Extended by US-296 to US-299 (custom endpoint, a slot per input kind) |
| US-105 | Platform admin | an AWS Bedrock adapter | we can use Bedrock models | 1a | Deferred | Needs AWS request signing and an account to test against |
| US-106 | Platform admin | a cheap model first, a stronger model only when needed, and an independent reviewer | quality is high and cost is low | 1a | Done | Ladder with escalation and reviewer (ADR 0011) |
| US-107 | Platform admin | shadow-mode promotion of cheaper models and a cost-versus-quality dashboard | I move to cheaper models safely | 1b | Not started | |
| US-108 | Platform admin | a human review queue for fixes the AI could not validate | nothing unchecked reaches a customer | 1b | Not started | Those fixes are held as "needs review" today |
| US-109 | Business owner | the share of findings fixed without a model call, and cost per accepted fix, reported | I can prove the unit economics | 1a | Not started | Exit criterion; metrics exist per fix but no report |

## E8. Web scanner (plan 3.2, 3.6)

| ID | As a | I want | So that | Stage | Status | Notes |
|---|---|---|---|---|---|---|
| US-110 | Member | to scan a URL, or crawl a bounded site | I see accessibility problems | 1a | Done | Respects robots.txt |
| US-111 | Member | three engines to run in one page and their results merged with a confidence score | I get fewer false alarms | 1a | Done | axe, IBM Equal Access, HTML_CodeSniffer |
| US-112 | Member | similar findings grouped by template | I fix a root cause once | 1a | Done | Clusters |
| US-113 | Member | a full-page screenshot with the problem element outlined | I can see the problem | 1a | Done | ADR 0012 |
| US-114 | Org admin | to prove I own a domain before scanning it deeply | scanning is authorised | 1a | Done | Domain verification |
| US-115 | Platform admin | scans to be unable to reach internal addresses | scanning untrusted URLs is safe | 1a | Done | Egress proxy, SSRF checks (ADR 0007). Production needs a separate network for the web worker |
| US-116 | Platform admin | per-organisation rate and concurrency limits | one customer cannot starve others | 1a | Done | |
| US-117 | Platform admin | a recorded scanner benchmark gated in CI | recall and precision are known | 1a | Done | `docs/benchmark.md`. The independent GOV.UK review was AI-assisted and needs a specialist's re-check |
| US-118 | Platform admin | custom checks for the known gaps in the benchmark | detection improves | 1b | Not started | About 35 known gaps |
| US-119 | Platform admin | a worker killed mid-scan to resume or fail with a reason and leave no credits reserved | scans are reliable | 1a | Done | State machine, heartbeat, sweepers |
| US-120 | Platform admin | orphaned reservations released automatically | credits are not stuck | 1a | Done | Sweeper every 10 minutes |
| US-121 | Platform admin | pinned engine versions recorded per scan | results are reproducible | 1a | Done | |

## E9. Standards and rules (plan 3.8)

| ID | As a | I want | So that | Stage | Status | Notes |
|---|---|---|---|---|---|---|
| US-125 | Member | to switch the standard (WCAG 2.0, 2.1, 2.2, Section 508, EN 301 549, GIGW, ADA and others) and see scores recalculated | I report against the law that applies to me | 1a | Done | 87 criteria, 12 standards, 42 canonical rules |
| US-126 | Accessibility lead | mappings to be signed off by a named specialist | we never overstate compliance | 1a | Deferred | All mappings are `draft` until a specialist signs off |
| US-127 | Member | an explanation, a fix and examples for every rule | I know what to do | 1a | Done | 43 guides, each example run through the real engines. Draft until reviewed. 9 rules are marked for human checking |
| US-128 | Member | an honest "automated coverage X of Y" score | I am not told I comply when I may not | 1a | Done | "Not Evaluated" defaults |

## E10. Findings, Fix Workbench and code fixes (plan 3.13)

| ID | As a | I want | So that | Stage | Status | Notes |
|---|---|---|---|---|---|---|
| US-135 | Member | a list of scans and a findings view with filters | I can review results | 1a | Done | |
| US-136 | Member | the Fix Workbench: problem list, screenshot with the element outlined, guidance and a checked code fix | I can fix problems one by one | 1a | Done | `/workspace/scan/workbench` |
| US-137 | Member | a code fix that has been re-scanned and passes before I see it | I never get a fix that makes it worse | 1a | Done | Static checks plus the re-scan oracle |
| US-138 | Member | fixes from fixed recipes for common problems, free of charge | common fixes are instant | 1a | Done | 6 recipes. No image-alt recipe by design |
| US-139 | Member | fixes for React and other stacks | I get code in my framework | 1b | Not started | Fixes are HTML attribute-level today |
| US-140 | Member | fixes to page content, not only attributes | more problems can be fixed | 1b | Not started | The scanner stores only the opening tag |
| US-141 | Member | to mark a problem fixed or ignored and re-scan one page | I track progress | 1a | Not started | Listed as not yet in the plan |
| US-142 | Member | a text description of the selected element next to the screenshot | I do not depend on the picture | 1a | Done | |
| US-143 | Platform admin | a screenshot retention policy | storage does not grow forever | 1b | Not started | |
| US-411 | Member | each finding in the results to name the page it is on, with a filter by page | I know where to fix it in an audit of many pages | 2 | Done | 2026-12-03, from first use on a real project. Page column and Page filter on the results; the Workbench link keeps the chosen page |
| US-412 | Member | the Fix Workbench to say which project and audit it is for, and to switch project, audit or page | I can work through any project's problems, not only the newest | 2 | Done | 2026-12-03. Project, Audit and Page dropdowns; each finished audit in a project links to its workbench; the workspace next-step card names the project and audit |

## E11. Reports and VPAT (plan 3.14)

| ID | As a | I want | So that | Stage | Status | Notes |
|---|---|---|---|---|---|---|
| US-145 | Member | in-app results, CSV, PDF and DOCX exports | I can share results | 1a | Done | |
| US-146 | Member | a VPAT draft with "Not Evaluated" defaults that never proposes "Supports" | the draft is honest | 1a | Done | WCAG tables |
| US-147 | Org admin | to edit the VPAT and sign it off before export | a human stands behind it | 1a | Done | Export only after sign-off |
| US-148 | Member | VPAT chapters for Section 508, EU and international | I can answer any buyer | 1a | Deferred | Needs the authoritative source text |
| US-149 | Member | per-element screenshots in reports | the report shows the problem | 1a | Done | ADR 0035. One cropped, outlined picture per problem, 95 mm wide, at most 60 per report; audit and project reports, PDF and Word |
| US-150 | Platform admin | report layouts as permanent templates | reports stay consistent | 1a | Done | |
| US-413 | Member | every PDF report to carry a page footer "Powered by 9th Direction Technology Solutions Private Limited" and contrast-checked colour | reports look finished and stay readable | 1a | Done | 2026-12-03, ADR 0035. Replaced the closing "Generated by a11y." line; severity is still spelled out, never colour alone; Word reports get the footer too |

## E12. Notifications and templates (plan 3.14)

| ID | As a | I want | So that | Stage | Status | Notes |
|---|---|---|---|---|---|---|
| US-130 | Member | emails for verify, invite, reset, trial ending and ended, scan finished and failed, and scan limit reached | I know what is happening | 1a | Done | ADR 0013; accessible fixed layout, now the shared one of US-414 |
| US-131 | Member | an in-app notification list with an unread count and mark-as-read | I do not rely on email | 1b | Done | ADR 0017 |
| US-132 | Platform admin | to edit email wording with a preview, a test send and a delivery log | I tune messages without a deploy | 1a | Done | Guards stop unknown placeholders and generic link text |
| US-133 | Member | to opt out of scan emails | I control my inbox | 1b | Done | |
| US-414 | Member | every email to use one properly designed, accessible HTML layout | emails look the same, are easy to read and work in any mail client | 1a | Done | 2026-12-03, ADR 0035. Header, button with the address printed beneath, preheader, footer with the accessibility statement, help and the Powered-by credit, dark mode, plain-text part; no images or layout tables; every colour pair at least 4.5:1. A real inbox ignored the padding on `main`, so spacing sits on `div`s around it (fixed the same day) |
| US-134 | Member | per-event preferences and digests | I choose exactly what I get | 1b | Not started | Digests are listed in Phase 2 |
| US-151 | Member | payment emails (receipt, failed payment, plan changed) | I know about billing events | 1a | Not started | Comes with Razorpay |
| US-152 | Platform admin | bounce handling | bad addresses are marked | 1b | Not started | |
| US-153 | Org admin | Slack or Teams alerts and Indian-language email variants | I get alerts where I work | 2 | Later | |

## E13. Public API and webhooks (plan 3.17)

| ID | As a | I want | So that | Stage | Status | Notes |
|---|---|---|---|---|---|---|
| US-160 | Developer | scoped API keys I can create and revoke | my systems can call the API safely | 1a | Done | Stored hashed; `/org/api` |
| US-161 | Developer | a versioned `/v1` API for scans, findings, summary, reports and the audit log | I can integrate | 1a | Done | 10 endpoints (ADR 0014) |
| US-162 | Developer | idempotency keys and rate limits | retries are safe | 1a | Done | |
| US-163 | Developer | an accessible API reference with a published OpenAPI file | I can learn the API | 1b | Done | `/developers`. Runnable examples and a changelog are missing |
| US-164 | Developer | signed, retried webhooks for scan and report events | I hear about results without polling | 1b | Done | ADR 0015; checked against internal addresses on every delivery |
| US-165 | Developer | an audit-log endpoint | our security team can pull it | 1b | Done | `GET /v1/audit-log` |
| US-166 | Developer | Python and TypeScript SDKs and an `a11y` CLI | I integrate faster | 2 | Later | |
| US-167 | Developer | OAuth 2.0 client credentials | I use standard machine auth | 2 | Later | |
| US-168 | Developer | a GitHub Action and GitLab template that fail a build on new violations | accessibility is part of CI | 2 | Later | |
| US-169 | Org admin | Jira and GitHub issue sync, Slack and Teams | findings flow into our tools | 2 | Later | |
| US-170 | Enterprise admin | SSO (SAML or OIDC) and SCIM provisioning | I manage users centrally | 2 | Later | Needed before large enterprise deals |
| US-171 | Developer | org read and write endpoints, webhook management and finding-lifecycle endpoints through the API | I can manage everything programmatically | 1b | Not started | Webhooks are managed in the UI only today |

## E14. Reliability and operations (plan 3.15)

| ID | As a | I want | So that | Stage | Status | Notes |
|---|---|---|---|---|---|---|
| US-175 | Ops owner | scheduled canaries for the browser, PDF and mail server | I find outages before customers do | 1b | Done | ADR 0018 |
| US-176 | Ops owner | a read-only operations page with health, queues and incidents | I see the state of the system | 1b | Done | `/admin` Operations tab |
| US-177 | Ops owner | runbooks for the common failures | anyone can respond | 1b | Done | 12 runbooks |
| US-178 | Ops owner | paging and a public status page | the right person is told and customers are informed | 1b | Not started | |
| US-179 | Ops owner | retries by error class and a dead-letter queue | failures are handled and visible | 0 | Partly | Retries and sweepers exist. No dead-letter queue yet |
| US-180 | Ops owner | provider circuit breakers | a failing provider is skipped quickly | 1a | Partly | Fallback exists; confirm breaker behaviour |
| US-181 | Ops owner | an Ops Agent that suggests and, with approval, runs allow-listed actions | incidents are handled faster | 2 | Later | Starts once real incidents exist |
| US-182 | Ops owner | billing reconciliation incidents | payment drift is caught | 2 | Later | |

## E15. Billing with Razorpay (plan 3.16)

| ID | As a | I want | So that | Stage | Status | Notes |
|---|---|---|---|---|---|---|
| US-190 | Developer on our team | a Razorpay test-mode spike that also tests its checkout accessibility | we know it works for everyone | 1a | Deferred | To do together with the owner; account activation (KYC) has a long lead time |
| US-191 | Business owner | a webhook receiver that checks the signature and ignores duplicates and out-of-order events | payment state is correct | 1a | Deferred | Exit criterion with forged-signature tests |
| US-192 | Billing admin | to send a Payment Link that activates a plan through the webhook | a design partner can pay | 1a | Deferred | |
| US-193 | Business owner | GST-compliant invoices as accessible PDF/UA with a gap-free series | we meet tax rules | 1a | Deferred | A chartered accountant confirms rate, SAC code and e-invoicing first |
| US-194 | Billing admin | essential `/admin/billing` screens | I can see and handle payments | 1a | Deferred | |
| US-195 | Org admin | a read-only `/org/billing` with plan and invoices | I can see what I paid | 1a | Deferred | |
| US-196 | Org admin | self-serve subscriptions, plan changes, dunning and an accessible upgrade checkout | I can pay without staff | 2 | Later | |
| US-197 | Billing admin | nightly reconciliation, `PAST_DUE` and lock handling | state never drifts | 2 | Later | |
| US-198 | Billing admin | refunds and credit notes (admin-initiated) | I can return money properly | 2 | Later | |

## E16. Security and trust (plan 3.6, 3.18)

| ID | As a | I want | So that | Stage | Status | Notes |
|---|---|---|---|---|---|---|
| US-200 | Platform admin | admin sessions that refresh safely and detect replay | a stolen cookie is not enough | 1a | Done | Rotating httpOnly cookie |
| US-201 | Platform admin | two-step verification for every admin role | admin takeover is hard | 1a | Done | TOTP and recovery codes. WebAuthn is not built |
| US-202 | Platform admin | a security owner and a penetration test before the first paying customer | we meet buyer expectations | 1b | Deferred | Needs people and a vendor |
| US-203 | Business owner | a privacy contact, data-processing terms, subprocessor list and retention policy | enterprise buyers can approve us | 1b | Deferred | Needs the owner and counsel |
| US-204 | Business owner | customers to accept terms at sign-up | we are protected and they are informed | 1b | Deferred | Needs legal text |
| US-205 | Platform admin | production secrets set and the web worker network isolated | production is safe | 1b | Deferred | Part of the production checklist in the plan |
| US-206 | Business owner | SOC 2 or ISO 27001 readiness | large buyers can sign | 3 | Later | Only when a deal requires it |
| US-207 | Business owner | a defined market wedge, a competitor comparison and 5 to 10 prospect interviews | we are not just another scanner | 1a | Deferred | Needs the owner. An exit item for 1a |
| US-208 | Business owner | a unit-cost model that sets plan quotas | plans do not lose money | 1a | Not started | |
| US-209 | Business owner | a product name, domain and trademark check | we can launch publicly | 1b | Deferred | Needs the owner |

## E17. Knowledge base and Content Agent (plan 3.20)

| ID | As a | I want | So that | Stage | Status | Notes |
|---|---|---|---|---|---|---|
| US-215 | Content editor | to write and manage articles with a workflow and audit trail | content is controlled | 2 | Later | `/admin/content` |
| US-216 | Reviewer | a review queue and an accessibility publishing gate that scans the rendered page | no inaccessible article goes live | 2 | Later | |
| US-217 | Visitor | a public `/learn` with search, RSS and sitemap | I can learn accessibility | 2 | Later | |
| US-218 | Member | "Learn more" links from rule pages | I go deeper from a finding | 2 | Later | |
| US-219 | Content editor | a Content Agent that plans and drafts articles, checks code samples with our scanner, and refreshes articles | I write faster, with human approval | 2 | Later | Draft-only; a named human publishes |
| US-220 | Content editor | about 20 reviewed launch articles | the agent has good examples | 2 | Later | Written by people first |

## E18. Phase 2: deep web audit and monetisation (built after Phase 3)

| ID | As a | I want | So that | Stage | Status | Notes |
|---|---|---|---|---|---|---|
| US-230 | Member | authenticated scans with encrypted login state | I can scan pages behind login | 2 | Slice 1 done | Built 2026-12-04 as a project feature with a test-account login (ADR 0036). Later: saved browser session upload, discovery while signed in, two-step codes, single sign-on, several logins |
| US-231 | Member | a keyboard and focus-trap check with an explanation of what it found | I find keyboard problems | 2 | Later | |
| US-232 | Member | a virtual screen reader transcript in the workbench | I hear what a user would hear | 2 | Later | |
| US-233 | Member | a vision check for text in images, contrast over images and alt text quality | I find what code checks miss | 2 | Later | |
| US-234 | Member | scheduled monitoring, a scan-to-scan difference and digests | I see progress over time | 2 | Later | |
| US-235 | Platform admin | MRR and ARR, trial conversion, AI cost per tenant and budget caps | I run the business on data | 2 | Partly | AI cost per tenant is built (2026-12-02): /admin > AI costs shows cost, tokens, errors, fallbacks and speed by task, model, organisation and day, CSV export, and model prices. NOT built: MRR and ARR, trial conversion, budget caps per tenant |
| US-236 | Org admin | white-label reports with contrast-validated brand colours | reports carry our brand | 2 | Later | |

## E19. Phase 3: documents and eBooks (built before Phase 2)

| ID | As a | I want | So that | Stage | Status | Notes |
|---|---|---|---|---|---|---|
| US-245 | Platform admin | uploaded files to be scanned for malware, limited in size, protected against zip bombs, stored encrypted and deleted after a retention period | accepting customer files is safe | 3 | Later | First story of Phase 3; nothing else may accept an upload without it. Moved forward |
| US-246 | Member | to upload a PDF and get a veraPDF-based audit, a findings report and a document workbench that shows the problems | I know what is wrong with my document | 3 | Later | First sellable slice: audit only |
| US-247 | Business owner | the human review cost per document measured and plan quotas set from it | document plans do not lose money | 3 | Later | Extends US-208 |
| US-240 | Member | to have my PDF remediated, with complex files sent to human review, then re-validated | my documents become accessible | 3 | Later | Layout analysis, tag tree, alt text; follows US-246 |
| US-241 | Member | the same for DOCX, PPTX and EPUB3 | all my document types are covered | 3 | Later | |
| US-242 | SME reviewer | a review console with a queue, assignment, side-by-side review and SLA tracking | people check what AI cannot | 3 | Later | No drag-only actions |
| US-243 | Member | a document workbench with editable alt text and a reading-order editor with move up and down buttons | I can correct the result | 3 | Later | |
| US-244 | Developer | `/v1/documents` endpoints | I can automate document checks | 3 | Later | |

## E20. Phase 4: audio and video

| ID | As a | I want | So that | Stage | Status | Notes |
|---|---|---|---|---|---|---|
| US-250 | Member | transcripts and captions from my audio and video in VTT, SRT, TXT and DOCX | my media is accessible | 4 | Later | |
| US-251 | Member | a caption editor with text rows and time inputs and remappable shortcuts | I can fix captions | 4 | Later | |
| US-252 | Member | audio description with human approval and an accessible MP4 | blind users can follow the video | 4 | Later | |
| US-253 | Member | Indian-language captions | I serve the domestic market | 4 | Later | |
| US-254 | Developer | `/v1/media` endpoints | I can automate media checks | 4 | Later | |

## E21. Phase 5: mobile, refunds and support

| ID | As a | I want | So that | Stage | Status | Notes |
|---|---|---|---|---|---|---|
| US-260 | Member | to upload an Android APK and get an accessibility audit and fix suggestions | my app is checked | 5 | Later | Sandboxed emulator |
| US-261 | Member | iOS and real screen reader capture | I get real-device evidence | 5 | Later | Backlog by demand |
| US-262 | Developer | `/v1/mobile` endpoints | I can automate mobile checks | 5 | Later | |
| US-263 | Org admin | to request a refund from `/org/billing` with a reason | I can get money back under the policy | 5 | Later | |
| US-264 | Billing admin | a refund queue with the eligibility calculation, approval and a confirmed Razorpay refund and credit note | refunds are correct and auditable | 5 | Later | `/admin/billing/refunds` |
| US-265 | Org admin | to create support tickets with attachments, reply, close, reopen and rate | I get help | 5 | Later | `/org/support` |
| US-266 | Support agent | to assign, answer and resolve tickets with SLA timers, internal notes and canned replies | support is organised | 5 | Later | `/admin/support` |

## E22. Decisions the plan needs (plan section 5)

| ID | As a | I want | So that | Stage | Status | Notes |
|---|---|---|---|---|---|---|
| US-280 | Business owner | the UI library chosen | the UI is consistent | 0 | Done | React Aria Components (ADR 0001) |
| US-281 | Business owner | one production cloud chosen | we can deploy | 0 | Done | ADR 0002 |
| US-282 | Business owner | the AI providers and data policy chosen | we know where data goes | 0 | Done | ADR 0003. Zero-retention agreements are not confirmed |
| US-283 | Business owner | the task broker chosen | jobs are reliable | 0 | Done | Redis (ADR 0004) |
| US-284 | Business owner | a named accessibility specialist (IAAP CPACC or WAS) to own mappings and VPAT approvals | claims are defensible | 1a | Deferred | Needs a person |
| US-285 | Business owner | a chartered accountant to confirm GST rate, SAC code, e-invoicing and retention | invoices are valid | 1a | Deferred | Needs a person |
| US-286 | Business owner | the refund policy, support scope and plan change policy confirmed | policy is clear before we build | 1b | Deferred | |
| US-287 | Business owner | named owners for accessibility, security, accounting, privacy, operations, content and pricing | someone is responsible for each area | 1b | Deferred | |
| US-288 | Business owner | concrete models assigned to the light, standard and premium tiers | the cost ladder works as designed | 1a | Partly | Routes are set for the providers the owner has configured |
| US-289 | Business owner | hosting in an India region and an observability stack chosen | we meet data and operations needs | 1b | Deferred | |

## E24. AI tools hub (plan 3.23)

| ID | As a | I want | So that | Stage | Status | Notes |
|---|---|---|---|---|---|---|
| US-310 | Signed-in user | an AI tools page in the navigation showing every tool, with a reason in words when I cannot use one | I know what exists and why something is unavailable | 2 | Done | `/workspace/tools`. Built 2026-12-02 |
| US-311 | Content author | to generate text with a tone, length and audience, and to copy it | I get a draft quickly and edit it | 2 | Done | Growth and Enterprise by default |
| US-312 | Content author | to translate text and keep its layout | I can publish in other languages | 2 | Done | A fluent speaker should still check it |
| US-313 | Content author | to improve, simplify, shorten, expand, fix or put text into plain language | my content is clearer and more accessible | 2 | Done | |
| US-314 | Content author | to turn a rough idea into a clear prompt, or improve one | I get better results from AI | 2 | Done | A saved prompt library is not built |
| US-315 | Teacher | to generate quiz questions from my own material, with answers and explanations | I save time without questions about things I did not teach | 2 | Done | Questions are shape-checked; the page tells me to check them. Enterprise by default |
| US-316 | Teacher | to find which standards my content supports | I can align lessons | 2 | Done | Codes are checked against an administrator's catalogue; without one they are marked unchecked |
| US-317 | Signed-in user | one place for the accessibility service: scan a website, check a document, write alt text for a picture | I do not have to know where each feature is | 2 | Done | Front door to existing features plus alt text |
| US-318 | Platform admin | to choose which plans get each tool and a monthly limit, and to give one organisation a different set | I can sell Pro and Enterprise differently without a deploy | 2 | Done | Admin "AI tools" tab; `tools.catalog` |
| US-319 | Platform admin | a default model for text and one for pictures, and each tool able to have its own model | I do not have to route every task by hand | 2 | Done | `ai.defaults`; Quick add ticks the kinds a model handles |
| US-320 | Enterprise admin | the tools to use my own models, and never the platform's if I chose so | no data leaves my accounts | 2 | Done | Through ADR 0027 |
| US-321 | Content author | to generate images, audio and video | I can make media for my content | 2 | Not started | Listed as "Coming soon". Needs model adapters and storage |
| US-322 | Platform admin | a standards catalogue import screen | I do not have to paste codes into a setting | 2 | Later | |
| US-323 | Teacher | to export assessments to a document or a learning-system format | I can use them where I teach | 2 | Later | |
| US-324 | Organisation admin | to see my organisation's AI use: requests, tokens, what for, by day, who ran which tool, and how far each tool is into its monthly limit | I can see what we use and when we will hit a limit | 2 | Done | `/org/ai-usage`. Usage only, never what the platform paid. Built 2026-12-02 |

---

## E23. Enterprise security: own storage and own models (plan 3.22), first priority of Phase 2

Built next, for a customer demo around 2026-12-08. "Demo slice" stories must work for that date; the Later stories follow it.

| ID | As a | I want | So that | Stage | Status | Notes |
|---|---|---|---|---|---|---|
| US-290 | Enterprise admin | a Security page that shows my storage, my AI models, my data policy and a list of recent changes, each with a status | I can see and control where my data and AI are | 2 | Done | Demo slice. `/org/security` hub shows storage, AI models and data policy with a word for each state, and the last changes. Enterprise only. Built 2026-12-01 |
| US-291 | Enterprise admin | to connect my own S3 bucket with a bucket name, region and access key (and an endpoint for S3-compatible stores) | my files are kept in my own cloud account | 2 | Done | Demo slice. Bucket, region, access key and an endpoint for S3-compatible stores. Keys are encrypted, write-only and never shown again |
| US-292 | Enterprise admin | a "Test connection" that writes, reads and deletes a small test file and says exactly what failed | I do not save a connection that cannot work | 2 | Done | Demo slice. Writes, reads back and deletes a probe file; names the failing step. Saving runs the same test and saves only if it passes |
| US-293 | Enterprise admin | every new upload, remediated file, report and screenshot to be stored only in my bucket, and each file to show where it is held | I can prove where my data lives | 2 | Partly | Demo slice. Uploads, originals and fixed copies are stored only in the customer's bucket, and each file records its target. NOT done: generated web-scan reports and screenshots still live in the platform database |
| US-294 | Enterprise admin | that if my bucket cannot be reached the job fails with a clear reason, my credits come back and I am told, and nothing is stored on your servers instead | my data never ends up somewhere I did not choose | 2 | Done | Demo slice. Uploads, scans, audits, fixes and AI runs fail with a reason, pages are returned, administrators are emailed once, nothing is kept on platform storage. Tested with fakes and the local store, not yet a real AWS bucket |
| US-295 | Enterprise admin | to disconnect my bucket, and to have your retention rules delete files in my bucket | I stay in control after the contract | 2 | Done | Demo slice. Disconnect keeps the encrypted key only while files remain; retention deletes in the customer's bucket |
| US-296 | Enterprise admin | to add my own AI endpoint (OpenAI-compatible, or Anthropic) with its address, key and model name, as well as OpenAI, Azure OpenAI and DeepSeek | I can use a self-hosted model or my company gateway | 2 | Done | Demo slice. OpenAI-compatible and Anthropic added to OpenAI, Azure OpenAI and DeepSeek; Azure Responses API; the full address can be pasted; public HTTPS only, re-checked before every call |
| US-297 | Enterprise admin | to set a model for each kind of input: text, image, audio and video | each kind of work goes to the model I trust for it | 2 | Done | Demo slice. A list of models, each ticked for the kinds it handles (text, image, audio, video) with a default per kind, so one model is added once. Audio and video serve no task until Phase 4 |
| US-298 | Enterprise admin | to test each model with a small sample call and see the result | I know the endpoint and key work before I rely on them | 2 | Done | Demo slice. Test per model: sample call for text and image, a connection check for audio and video, one line per kind |
| US-299 | Enterprise admin | an "own models only" mode that never falls back to your AI, and a choice of which tasks use my models | no data leaves my accounts | 2 | Done | Demo slice. "Use only my own models" never reaches the platform's AI, even when the own model fails, is switched off or the plan lapses; which tasks use them is a list |
| US-300 | Enterprise admin | changes to storage and model settings to need a recent sign-in, be recorded and be emailed to the organisation's admins | a stolen session cannot quietly redirect our data | 2 | Done | Demo slice. Password (and two-step code if enabled) in the same request; five wrong tries lock for 15 minutes; audited; every administrator emailed. The older /org/ai page asks too |
| US-301 | Enterprise admin | an activity list of every change to these settings, with who and when | I can answer an auditor | 2 | Done | Demo slice. Activity list on the hub with who and when |
| US-302 | Platform admin | an overview of which organisations use own storage or own models and their health, an Enterprise-only entitlement, and a per-organisation kill switch | I can support and protect the platform | 2 | Done | Demo slice. /admin > Enterprise security: who uses what, health, files held, 7-day errors, per-organisation switches with a required reason. Entitlements `byo_storage` and `byok_ai` |
| US-303 | Business owner | a demo script, a sandbox bucket and test data for the customer meeting | the demo runs without surprises | 2 | Partly | Demo slice. Demo script in docs/demo/enterprise-security-demo.md. The sandbox bucket needs the owner's AWS account (commands included) |
| US-304 | Enterprise admin | to connect with a cross-account role and an External ID instead of access keys, with a ready policy to copy | no long-lived key is stored | 2 | Later | Recommended default right after the demo |
| US-305 | Enterprise admin | to move my existing files into my bucket, with progress, checks and resume | everything lives in one place | 2 | Later | Copy, verify, switch, then delete the original |
| US-306 | Enterprise admin | to choose my own encryption key (KMS) so I can read the files in my bucket directly | I control the keys | 2 | Later | Needs a decision (plan section 5, item 26) |
| US-307 | Platform admin | a scheduled health check of each connection and a warning before it fails | problems are found before a customer scan fails | 2 | Later | |

## E25. AI cost and usage visibility (plan 3.24)

Slice 1 is built next, with the Enterprise security track (E23). Slice 2 comes with the rest of Phase 2. Slice 3 follows. The platform admin AI costs tab in `/admin` (built 2026-12-02) already covers part of slice 1.

| ID | As a | I want | So that | Stage | Status | Notes |
|---|---|---|---|---|---|---|
| US-330 | Enterprise admin | to enter prices for my own models (per million input and output tokens, per image, per audio or video minute) | the cost screens show what my own usage costs me | 2 | Not started | Slice 1. Optional; labelled "estimated from your prices" |
| US-331 | Org admin | a usage page for a chosen period showing calls, tokens in and out, errors, latency and estimated cost, compared with the previous period | I know how much AI we use | 2 | Not started | Slice 1. `/org/ai/usage`; organisation admins only |
| US-332 | Org admin | the same figures model by model | I see which models cost and do the most | 2 | Not started | Slice 1. Includes fallback count and error rate per model |
| US-333 | Org admin | the figures by task or feature, by day and by source (platform-provided or my own accounts), and the most expensive jobs | I can find where the cost comes from | 2 | Not started | Slice 1. Never shows prompts or content |
| US-334 | Org admin | a missing price to show "not priced", not zero, and a count of calls without a price | I am not misled by a low total | 2 | Not started | Slice 1 |
| US-335 | Org admin | every chart to come with a data table and to export as CSV | I can read it with a screen reader and use it in a spreadsheet | 2 | Not started | Slice 1. Accessibility requirement for all charts |
| US-336 | Platform admin | an overview of all AI use across organisations: spend, tokens, calls, errors, fallbacks, with own-account usage kept out of our cost | I see the whole platform at once | 2 | Done | Slice 1. `/admin` → AI costs, with CSV |
| US-337 | Platform admin | breakdowns by organisation and by model, with drill-down from organisation to model to task, and from model to the organisations using it | I can find who and what drives cost | 2 | Partly | Slice 1. By task, model, organisation and day exist; drill-downs and breakdowns by provider, tier and plan do not |
| US-338 | Platform admin | a list of models and organisations with unpriced usage, and a way to set the price and apply it to earlier usage after a preview | cost is never understated | 2 | Partly | Slice 1. Unpriced models are called out and prices are editable; the organisation list, the backfill and its audit are not built |
| US-339 | Platform admin | to choose per plan whether organisations see a cost figure for platform AI or only usage against their allowance | I control what customers see about our costs | 2 | Not started | Slice 1. Setting `finops.org_view`; decision 29 |
| US-340 | Platform admin | each call's price to be stored with the call and the daily roll-up to match the raw rows | past costs never change by accident and every screen agrees | 2 | Not started | Slice 1. `price_snapshot`, `AIUsageDaily` |
| US-341 | Org admin | usage against my plan allowance with a month-end forecast, and an email at 80 and 100 percent of a spend threshold I set for my own models | I am not surprised by cost | 2 | Later | Slice 2 |
| US-342 | Org admin | efficiency figures: share of findings fixed without a model call, tokens avoided, cost per accepted fix, escalation and validation pass rates | I see the value of the setup | 2 | Later | Slice 2 |
| US-343 | Platform admin | margin per organisation (plan revenue minus platform AI cost) | I know which customers are profitable | 2 | Later | Slice 2. Needs billing data (E15) |
| US-344 | Platform admin | monthly caps per organisation and overall, threshold alerts and spike alerts raised as incidents | a runaway cost is caught early | 2 | Later | Slice 2. Alerts go to `/admin/ops` |
| US-345 | Platform admin | a monthly AI cost report by email and CSV from a template | finance gets it without asking | 2 | Later | Slice 2 |
| US-346 | Platform admin | to enter a provider's invoice total and compare it with our computed cost | I can explain any difference | 2 | Later | Slice 3 |
| US-347 | Developer | a `/v1/usage/ai` read endpoint | I can pull usage into our own reports | 2 | Later | Slice 3. Scope `usage:read` |
| US-348 | Org admin | an optional hard monthly stop for my own models, and an optional per-person breakdown | I can control spend and see who uses what | 2 | Later | Slice 3. Per-person view is an organisation opt-in for privacy |
| US-349 | Platform admin | a read-only finance role for the cost screens | finance can look without being able to change settings | 2 | Later | Slice 3. Part of granular admin roles |

## E26. Projects, page discovery and one consolidated report (plan 3.25)

Built as the second priority track, before logged-in journeys, the browser extension and scheduled monitoring. Slices A to E are built (2026-12-03); the only story left is US-358 (members creating projects), which is a later option.

| ID | As a | I want | So that | Stage | Status | Notes |
|---|---|---|---|---|---|---|
| US-350 | Org admin | to create a project with a name, the site address and who can see it | my team has one place for this website | 2 | Done | Slice A. Three fields; everything else has defaults |
| US-351 | Org admin | to verify site ownership once, inside the project, with guided steps | every audit and crawl of this site is allowed without repeating it | 2 | Done | Slice A. Reuses domain verification. The Verify action stays with organisation administrators; managers see the steps and ask one (ADR 0030) |
| US-352 | Org admin | to share a project with the whole organisation or with named people, with manager, contributor and viewer roles | the right people can see and work on it | 2 | Done | Slice A. Row-level security rule plus isolation tests |
| US-353 | Member | a Projects entry in the navigation and a list of my projects with a health summary each | I find my site quickly | 2 | Done | Slice A. Only projects I may see |
| US-354 | Member | a project overview with health, trend, top issues, the last audit and a suggested next step | I know where to start | 2 | Done | Slice A.  |
| US-355 | Org admin | to save default standards, crawl rules, product details and branding on the project | nobody enters them again for each audit | 2 | Done | Slice A. Product details feed the VPAT cover |
| US-356 | Org admin | my existing audits to appear under projects grouped by site | my history is organised from day one | 2 | Done | Slice A. Decided 2026-12-02: done inside the database migration if cheap, with no admin button and no undo (still in development); skipped if not |
| US-357 | Member | to keep the single-address Quick check and save its result to a project afterwards | a fast check can become part of the project | 2 | Done | Slice A.  |
| US-358 | Org admin | to choose whether members may also create projects | I can delegate setting up sites | 2 | Later | Slice A follow-up. Not needed now: organisation admins create projects (decided 2026-12-02) |
| US-359 | Org admin | to archive and restore a project and see its activity log | old sites stay tidy and changes are traceable | 2 | Done | Slice A.  |
| US-360 | Member | a Find pages action that discovers pages from the sitemap and links without running any accessibility engine | I see my site's pages before spending credits | 2 | Done | Slice B. Honours robots.txt and politeness; no audit credits. A plain HTTP crawl: pages that exist only after JavaScript runs are found through the sitemap or added by hand (ADR 0031) |
| US-361 | Member | a page list with title, section, status and last result, with search and filters | I can find the pages that matter | 2 | Done | Slice B.  |
| US-362 | Member | to add pages by hand or from a CSV and to exclude patterns | the list matches how I think of my site | 2 | Done | Slice B.  |
| US-363 | Member | a re-crawl that shows new, removed and changed pages | I keep the list current | 2 | Done | Slice B.  |
| US-364 | Member | pages grouped by template | I can audit one of each kind instead of all of them | 2 | Done | Slice B. Structural fingerprint |
| US-365 | Platform admin | caps on pages indexed and projects per plan, and discovery rate limits | a large site cannot run unbounded | 2 | Done | Slice B. Plan limits `pages_per_project` and `projects_max` in the admin plan screen; ceilings and rate limits in the `discovery.limits` setting. Above 50 pages (setting) a site must be verified |
| US-366 | Member | to select pages with checkboxes, all that match a filter, or a whole section, and audit just those | I audit what I chose | 2 | Done | Slice C. New audit mode for chosen pages |
| US-367 | Member | a one page per template choice | I get good coverage for few credits | 2 | Done | Slice C.  |
| US-368 | Member | to see the page count, the credits and my balance before the run starts, with one credit per page audited | there are no surprises | 2 | Done | Slice C. Decided 2026-12-02; a credit is kept for each page that got a result and returned for every other page (ADR 0032). Single and crawl scans still cost one credit |
| US-369 | Member | per-page progress that I can leave and a notification when it finishes, and to re-run failed pages alone | a long audit does not hold me up | 2 | Done | Slice C.  |
| US-370 | Member | a page table that works fully by keyboard and screen reader, with select all and a spoken selected count | everyone on my team can use it | 2 | Done | Slice C. Accessibility story. The shared table is now a native table, so Tab reaches controls in cells (P3-24 fixed); select-all, spoken count, and a sticky bar that never covers the focused row |
| US-371 | Member | one consolidated report per audit with a cover, summary, scope and method, criteria table, issues by root cause with the pages affected, and a per-page appendix, as PDF, Word and CSV | I hand over one clear document | 2 | Done | Slice D. One template, not one per page |
| US-372 | Member | to choose the report scope (this audit, the latest result per page in the last N days, or chosen pages) and to see stale pages flagged with a date range | the report is honest about what it covers | 2 | Done | Slice D.  |
| US-373 | Org admin | a project-level VPAT draft built from all audited pages, with sign-off | I do not produce one per scan | 2 | Done | Slice D. Same human sign-off rule as today; built from the latest result of every audited page; rebuilding needs the VPAT reopened and replaces the drafted rows (ADR 0033) |
| US-374 | Org admin | the project's branding and product details on the report cover | the report looks like ours | 2 | Done | Slice D.  |
| US-375 | Business owner | the consolidated PDF to pass the PDF/UA check and the Word file the structure check | our own reports are accessible | 2 | Done | Slice D. veraPDF gate, as today |
| US-376 | Member | issues grouped by root cause across audits, with open, fixed, ignored and accepted-risk status that carries into the next audit | triage is done once | 2 | Done | Slice E. An issue is one problem per project (rule plus element selector); fixed only when every page it was on has been audited again and is clean; ignored and accepted risk need a reason and carry into the next audit (ADR 0034) |
| US-377 | Member | to assign an issue to a colleague and comment on it, with a notification | we fix things together | 2 | Done | Slice E.  |
| US-378 | Member | fix suggestions to be reused when the same issue shows up again | we do not pay for the same fix twice | 2 | Done | Slice E.  |
| US-379 | Org admin | a read-only share link with an expiry for an auditor or client | I can share results without adding a user | 2 | Done | Slice E. Revocable |
| US-380 | Org admin | to schedule a re-audit of chosen pages and see what changed since last time | I can watch progress | 2 | Done | Slice E. Daily, weekly or monthly; each run is an ordinary audit of the chosen pages, started as the person who set it up; skipped runs are recorded and the person told. Wider monitoring (many sites, alerts) stays in Phase 2 |
| US-381 | Developer | `/v1/projects`, pages, audits and reports endpoints | I can automate project work | 2 | Done | Slice E.  |
| US-382 | Org admin | projects to hold documents and mobile apps as well as websites | one project covers one product | 2 | Done | Slice E. A project is for a website or for documents (ADR 0034). Mobile apps have no audit yet, so there is no mobile type until their phase |

---

## E27. Screen reader audit (plan 3.3)

Added 2026-12-05. Real NVDA and JAWS need a Windows host and cannot run in the Linux scan workers, so this epic goes in two phases. The **free phase** (US-383 to US-397) uses a virtual screen reader on the Linux web worker, runs code checks first, then an AI vision check on the flagged items, and reports the result as an automated simulation. The **premium phase** (US-398 to US-403) adds real screen readers and is built when the client asks for it. The tracker epic is the same (A11Y-283 to A11Y-303).

Related stories that stay in their own epics: US-232 (virtual screen reader transcript in the workbench, E18), US-011 (our own scanner and a virtual screen reader against staging, E1), US-009 (manual release pass with NVDA, JAWS, VoiceOver and TalkBack, E1), US-261 (iOS and real screen reader capture, E21) and US-335 (every chart with a data table and CSV, E25).

| ID | As a | I want | So that | Stage | Status | Notes |
|---|---|---|---|---|---|---|
| US-383 | Product owner | a decision record and an update to plan section 3.3 that define the evidence tiers (virtual, real NVDA or VoiceOver, human) | the report never claims more than was tested | 2 | Done | Free tier. Tiers: 0 axe and accessibility tree, 1 virtual screen reader with AI check, 2 real NVDA or VoiceOver on dedicated hosts, 3 human expert pass. Free tier covers 0 and 1. |
| US-384 | Member | each audited page to produce a virtual screen reader transcript (what would be spoken, element by element, in reading order) | I can see what a screen reader user would hear | 2 | Done | Free tier. Uses @guidepup/virtual-screen-reader inside Playwright on the Linux web worker. First half of A11Y-160 (the workbench view is A11Y-160 itself). |
| US-385 | Member | the Chromium accessibility tree saved with each transcript | each spoken phrase can be traced to the element and role it came from | 2 | Done | Free tier. Tier 0 evidence. Stored with the scan; no prompt or customer content goes to a model at this step. |
| US-386 | Member | the transcript checked by code against the page before any AI runs: visible text never spoken, spoken text not visible, unnamed controls, and spoken order against visual order | only real anomalies reach the AI, which keeps cost and false alarms down | 2 | Done | Free tier. Deterministic first, as in the keyboard agent. Visual order from bounding boxes. Maps to WCAG 1.1.1, 1.3.2, 2.4.3 and 4.1.2. |
| US-387 | Member | an AI vision check of each flagged item (screenshot crop plus spoken text) that judges icon button names, alt text and reading order, with a confidence value and a suggested fix | I get a fix I can trust or a clear "not sure" | 2 | Done | Free tier. Only flagged items are sent. Low-confidence results go to US-391. The suggested name or description is shown with the finding; sending it to the code fix copilot is a follow-up. |
| US-388 | Member | scripted actions (submit a form, open a dialog, change route) checked for whether each visible change was announced | errors, toasts and status messages are not silent to screen reader users | 2 | Later | Free tier. WCAG 4.1.3 Status Messages and 3.3.1 Error Identification. |
| US-389 | Accessibility lead | a blind walkthrough score where the AI reads only the transcript of a key flow and says whether the task can be completed | I know whether a key flow works without sight, not only whether each element is labelled | 2 | Later | Free tier. Flows such as signup, first scan, read results, export. |
| US-390 | Member | a Screen reader audit section in the accessibility compliance report, mapped to WCAG success criteria, with the evidence type, confidence, transcript excerpt and screenshot crop | the client gets screen reader evidence in the report | 2 | Done | Free tier. Every result is labelled "automated screen reader simulation". Never presented as a test with a real screen reader. |
| US-391 | Accessibility lead | low-confidence AI findings sent to a human review queue instead of the report as fact | uncertain AI results are checked by a person before a client sees them | 2 | Done | Free tier. A member of the organisation confirms or dismisses them in the product; a platform reviewer is premium (ADR 0037). The review is built in the API; the screen for it comes with US-232 (A11Y-160). |
| US-392 | Org admin | the screen reader AI check to follow our data policy and use our own model if one is configured, with signed-in page content handled as we set | customer screenshots and transcripts are not sent anywhere we did not agree to | 2 | Done | Free tier. Follows the data policy and own-model settings (plan 3.22). |
| US-393 | Platform admin | pages grouped by template so similar pages share one screen reader analysis, and its AI cost shown in AI costs | cost stays predictable on large sites | 2 | Done | Free tier. Template fingerprinting from plan 3.2; usage recorded in AIUsage (plan 3.24). |
| US-394 | Accessibility lead | the AI check benchmarked in CI on the W3C "BAD" pages and the GOV.UK test pages against human-labelled results, reporting precision and recall | we can say how good the AI check is and notice when it gets worse | 2 | Later | Free tier. Keeps the benchmark suite in CI, as plan 3.2 asks for the scanner. |
| US-395 | Accessibility lead | a calibration spike that compares the virtual screen reader with real NVDA, run locally, on about ten fixture pages | we publish honest coverage numbers and know whether a real NVDA tier is worth building | 2 | Later | Free tier. Local run with Guidepup; no hosting needed. Decides the premium phase. |
| US-396 | Member | transcript snapshots kept per release and diffed, with an AI summary of the changes that matter | I see what changed for screen reader users between audits | 2 | Done | Free tier. Plan 2 already snapshots spoken output for our own flows. |
| US-397 | Nightly build | our own critical flows (signup, first scan, read results, export) run through the virtual screen reader with snapshot diffs | we dogfood the product before staging exists | 2 | Later | Free tier. Development-only version of A11Y-6, which needs staging. Evidence for our own ACR. |
| US-398 | Accessibility lead | real NVDA run on a dedicated Windows host through Guidepup, with the captured speech in the report as "real NVDA" | the client gets evidence from a real screen reader | 5 | Later | Premium, built when the client asks. Needs a Windows VM with a desktop session (not a Windows container). Build only after US-395 shows the gap is worth it. |
| US-399 | Accessibility lead | VoiceOver on macOS run on a dedicated Mac on demand | the client gets evidence from a real Apple screen reader | 5 | Later | Premium, built when the client asks. A dedicated Mac host has a 24-hour minimum on AWS, so run it on demand only. |
| US-400 | Product owner | a decision on JAWS: licence terms for use inside a paid service, a cloud vendor, or a human pass only | we are clear about what we claim for JAWS | 5 | Later | Premium, built when the client asks. JAWS needs a Windows host and a Freedom Scientific licence; the demo mode is not usable for automation. Until decided, the report says JAWS is not covered. |
| US-401 | Product owner | cloud real-screen-reader vendors (for example Assistiv Labs, BrowserStack) compared with our own Windows and Mac hosts on cost, API, coverage and data handling | we choose the cheaper and safer way to offer real screen reader runs | 5 | Later | Premium, built when the client asks. Research item. Vendor details have not been verified yet. |
| US-402 | Platform admin | premium screen reader audits to be a plan feature with a cost per run recorded | premium runs are priced and limited, not free | 5 | Later | Premium, built when the client asks. This is the point where the free tier turns into a project phase. |
| US-403 | Accessibility lead | TalkBack run on an Android emulator through Appium, with the speech output captured | Android screen reader evidence is available next to iOS (US-261) | 5 | Later | Premium, built when the client asks. Capturing TalkBack speech is fiddly; expect a spike first. |
| US-404 | Member who tests | the screen reader results of an audit on the scan results page in my organisation's workspace: how many problems, how many items to review, each problem with what was spoken, the AI's verdict, its confidence and a picture of the element | I can see the screen reader results without calling the API | 2 | Done | Free tier. Added 2026-12-05 at the product owner's request. "Screen reader audit" section on the scan results page, labelled as an automated simulation, shown only when the audit has readings. The workbench view stays with US-232. |
| US-405 | Member who tests | to confirm or dismiss the problems the AI was unsure about from that screen, with a note, and see what the decision changed | the items that need a person are settled where I work, and the report counts them correctly | 2 | Done | Free tier. Added 2026-12-05. A viewer of a project can read but not decide; one decision applies to the same problem on every page. |
| US-406 | Member who tests | to download the screen reader log of an audit (or of one page) as a text file or a JSON file, with what was spoken step by step and how each problem was settled | testers get the screen reader logs with the audit and can keep or share them | 2 | Done | Free tier. Added 2026-12-05. `GET /scans/{id}/readings/export`; the file says it is an automated simulation; each download is written to the audit log. |
| US-407 | Client with a share link | to see the screen reader results of the latest audit on the shared page: only confirmed problems, each with its WCAG criterion, severity and the pages it affects, labelled as an automated screen reader simulation | I understand what a screen reader user would meet on the site, without an account | 2 | Done | Free tier. Added 2026-12-05. Part of `GET /share/{token}`; carries no text from the pages, no items waiting for review, no reasons, notes or pictures. Absent when the audit has no readings or the feature is off. |
| US-408 | Member who manages a project | the project's overview to show the screen reader results of its latest audit: confirmed problems, items waiting for a person, pages that could not be read, and a link to the audit's results | I see at a glance whether the screen reader checks need my attention | 2 | Done | Free tier. Added 2026-12-05. Part of `GET /projects/{id}/overview`; counts and generic titles only, with a link to the audit's results where items are decided. |
| US-409 | Member who manages a project | each audit in the project's list of audits to show how many screen reader problems it found and how many wait for a person | I can compare audits and open the one that needs a decision | 2 | Done | Free tier. Added 2026-12-05. Part of `GET /projects/{id}/audits`; the column appears only when an audit has a reading. |
| US-410 | Member who manages a project | confirmed screen reader problems to appear in the project's issue list with a status like the other issues | screen reader problems are tracked over time with the rest of the project's issues | 2 | Not started | Free tier. Added 2026-12-05. Needs a design decision first: an issue needs a stable identity across audits (the same-suspect key is a candidate). |
