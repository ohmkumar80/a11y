# ADR 0037: Screen reader audit (free phase: virtual screen reader with an AI check)

- **Status:** Accepted (free phase). The premium phase is recorded here and built later.
- **Date:** 2026-12-05
- **Builds on:** ADR 0007 (scanner and egress), ADR 0024 (data policy), ADR 0027 (own AI models), ADR 0033 (consolidated report), PROJECT_PLAN 3.3, 3.13 and 3.24, US-383 to US-403

## Why
A client who buys an accessibility compliance report expects it to say what a screen reader user would hear. Real NVDA and JAWS are Windows desktop programs: they need a
Windows machine with a desktop session, so they cannot run in the Linux web workers (Windows containers have no desktop session either). VoiceOver needs a Mac, and the
mobile readers need a device or an emulator. Running those costs money and operations work, so we go in two phases and say plainly which one produced each result.

## Evidence tiers
Every screen reader result carries the tier that produced it. The report never shows a tier-1 result as if it came from a real screen reader.

| Tier | What it is | Where it runs | Phase |
|---|---|---|---|
| 0 | axe, IBM and HTML_CodeSniffer plus the Chromium accessibility tree | Linux web worker | Built (tree capture is US-385) |
| 1 | **Virtual screen reader transcript**, checked by code and then by an AI against the picture | Linux web worker | **Free phase (this ADR)** |
| 2 | Real NVDA on Windows, real VoiceOver on a Mac | Dedicated hosts | Premium (US-398, US-399) |
| 3 | Human expert pass, including JAWS, iOS and TalkBack | A person or a vendor | Premium (US-400 to US-403, A11Y-17) |

## Decision: free phase
1. **Capture (US-384, US-385).** In the page the scanner already has open, after the three engines, we run `@guidepup/virtual-screen-reader` (MIT, pinned and hashed
   like the engines) from the top of the page to the end. Each step records the spoken phrase, the role, the accessible name, the element's xpath, css and rectangle,
   and whether it is visible. The Chromium accessibility tree is saved next to it. Bounded: at most 2,500 steps and 20 seconds a page; hitting a bound is recorded, never an error.
2. **Checks by code first (US-386).** No AI at this step. We compare the transcript with the page: visible text that is never spoken, controls with no name, generic names ("click here"),
   image names that are file names, spoken names that do not contain the words shown on the control (2.5.3), and spoken order against visual order (an item spoken after one that is
   shown below it in the same column, or beside it on the same line, on the side where reading starts). Each anomaly names its WCAG
   success criteria (1.1.1, 1.3.1, 1.3.2, 2.4.3, 4.1.2) and carries a severity.
3. **AI check on the flagged items only (US-387).** The gateway task `sr_verify` (needs vision) receives, for each anomaly, a small picture of the element and its surroundings (taken during the scan, so no image library runs on the server), the
   spoken phrases around it and the anomaly type. It answers in a fixed JSON shape: verdict (`confirmed`, `not_a_problem`, `unsure`), confidence, a short reason and, when it can, a better
   name or description. Anything the model cannot decide stays `unsure`. If no model is allowed or available, the anomaly stays, marked "not checked by AI" with the reason; the audit never fails for that.
4. **People decide the unsure ones (US-391).** An anomaly counts as a **finding** only when the AI was confident it is a problem (confidence of at least 0.6) or a person confirmed it; it is
   **dismissed** when the AI was confident it is not, or a person dismissed it; everything else (unsure, low confidence, not checked) is **needs review**. A member of the organisation works through
   the needs-review list in the product, and a decision applies to the same suspect on every page of the audit. The report counts only findings. (The platform reviewer flow used for documents, ADR 0023,
   is a paid service for files; a reviewer for screen reader results is part of the premium phase.)
5. **Privacy and cost (US-392, US-393).** The request carries the organisation's data policy (`data_class="customer_document"`): the platform's providers are filtered by the policy and the
   organisation's own models are used first when it has them. Signed-in pages are sent only if the project allows pictures of signed-in pages. The same suspect on many pages (a header, a footer) is asked about once and the answer is copied to the others, at most 60 questions an audit, and every call is metered in AIUsage under the task `sr_verify` (shown in the AI costs screens).
6. **Report (US-390).** A "Screen reader audit" section in the consolidated report maps results to success criteria and is labelled **automated screen reader simulation**, with the evidence tier, the confidence, the spoken excerpt and a picture of the element.

7. **Change between audits (US-396).** Every audit keeps its readings (written once), so a later audit can be compared with an earlier one: `GET /scans/{id}/readings/diff` lists, page by page (pages match by address),
   the phrases newly spoken or no longer spoken and the problems that are new or fixed. The comparison is made by code. An optional short summary (`summary=true`) is written by a text model (gateway task `sr_diff_summary`, `customer_document`
   data class, so the data policy applies) from those differences only; it never changes the numbers and the comparison works without it.

8. **Where testers see it (US-404 to US-406).** The scan results page in the organisation's workspace has a "Screen reader audit" section: the counts (problems, to review, dismissed), the list with each problem's spoken excerpt, the AI's verdict and reason, the picture, and the decision a person can make (contributor role in a project); the log of what was spoken, page by page; and downloads of the log as text or JSON (`GET /scans/{id}/readings/export`, also written to the audit log). Every place says it is an automated simulation. The section is absent when the audit has no readings, so a plan or an audit without it shows nothing.

9. **Shared links (US-407).** The read-only page behind a project's share link (ADR 0034) lists the confirmed screen reader problems of the latest audit, by kind, with the criteria, severity and pages, labelled as an automated simulation. It is read by people outside the organisation, so it carries only counts and generic titles: no items waiting for a person, no spoken text, element names, AI reasons, notes or pictures (a page behind a sign-in can hold private text). The numbers come from one shared function (`a11y_core.sr_summary`) that counts like the report does.

10. **Project screens (US-408, US-409).** A project's overview shows the screen reader results of its last audit (confirmed problems by kind, items waiting for a person, pages that could not be read) with a link to that audit's results, where the items are decided. The list of audits has a "Screen reader simulation" column with each audit's counts, shown only when an audit has a reading. Both use `sr_summary`, so every screen, the shared link and the report give the same numbers for the same audit, counted in places (the same suspect on several pages is one place). Tracking confirmed problems as project issues over time (US-410) is not built: an issue needs a stable identity across audits, and that needs a decision first.

### What this does not claim
- It is not a test with NVDA, JAWS, VoiceOver or TalkBack. A virtual screen reader follows the accessibility tree and the specifications; it does not reproduce the quirks of a real program,
  browse mode against focus mode, verbosity settings or the browser's own bugs.
- An AI judgement is a reviewed suggestion, not a conformance decision. The report's conformance wording stays with the human sign-off (ADR 0033).
- We publish how good the check is: US-394 measures precision and recall on known pages in CI, and US-395 compares it with real NVDA on a set of pages.

## Where things live
- Capture and checks: the web worker (`a11y_web_audit.screen_reader`), behind the setting `scan.screen_reader` (off in a plan without the entitlement).
- Results: one reading per scanned page and its anomalies, with the row-level rule of the other scan tables. A reading is written once; the AI verdicts and reviews are added to the anomalies.
- Plan entitlement `screen_reader_audit` and feature flag `screen_reader_audit`.
- AI: task `sr_verify` in the AI routing settings, like every other task.

## Premium phase (later, when the client asks)
Real NVDA through Guidepup on a Windows virtual machine, VoiceOver on a Mac host on demand, a decision on JAWS (licence terms for use in a paid service, a cloud vendor or a human pass), a vendor comparison,
TalkBack on an emulator, and a plan entitlement with a cost per run. The same result shape is used, with a different tier label, so the report section does not change.

## Consequences
- Screen reader evidence arrives without any new hosts. A scan takes a little longer (the 20 second bound).
- The result for a page is a simulation. The report and the product say so everywhere the result appears.
- The calibration work (US-395) decides whether the premium tier is worth building.
