# ADR 0036: Signed-in audits (login steps with a test account)

- **Status:** Accepted
- **Date:** 2026-12-03
- **Builds on:** ADR 0007 (egress and SSRF), ADR 0030 and 0032 (projects, auditing chosen pages), ADR 0034 (schedules), ADR 0027 (re-authentication for risky changes), PROJECT_PLAN 3.6 and 3.25, US-230

## Why
Most of what a customer must make accessible sits behind a login: dashboards, account pages, checkout, admin areas. The scanner only sees public pages, so the audit
misses the pages people use most. A project already holds the site, its verified domain, its pages and its schedules, so the login belongs to the project.

## Decision: the project signs in with a test account, at the start of every audit
Decided with the owner on 2026-12-03: **login steps and a test account first**; uploading a saved browser session is a later slice. The reason is scheduled re-audits (ADR 0034):
a saved session expires, a login does not. The price is that we hold a credential, so most of this ADR is about holding it safely.

### What a person enters (one login per project)
- **Sign-in page address.** Must be on the project's site (the same host, with or without `www.`), and the domain must be **verified**. `https` only, except hosts the development
  setting allows. The address is checked again when it is used (ADR 0007).
- **Test account username and password.** Both encrypted with the platform master key (the same secret box as AI keys and storage keys). They are write-only: no API or page ever
  returns them. The page shows the username masked (`te•••@example.com`) so a person can tell which account is saved.
- **Optional selectors** for the username field, the password field and the sign-in button. Left empty, the worker finds them: the visible text, email or username input; the
  visible password input; the button that submits that form. Selectors are plain CSS, at most 200 characters, and only ever used to find an element.
- **Two-step logins** (username, then password on the next screen) work without extra setup: if no password field is visible after the username, the worker submits and waits for one.
- **Optional success check:** a CSS selector that must be visible once signed in. Without it, signing in succeeded when the password field is gone and we are no longer on the
  sign-in page.
- **Take screenshots of signed-in pages: off by default** (see Data below).
- **Use by default** switch: audits, schedules and the API sign in unless the person chooses otherwise for one audit.

Not supported, and said so plainly on the page: two-step verification on the test account, CAPTCHAs, and sign-in through another company's page (single sign-on). Ask the
customer to create a test account that is exempt from those. Each is detected and reported by name rather than failing with a generic error.

### Who and what
- **Manager of the project, or organisation administrator,** can see the login's status, save, test, switch and remove it. Contributors can start an audit that uses it.
  Saving, replacing and removing need the person's password again (and their two-step code), exactly like storage and AI model changes (ADR 0027). Every change is in the audit
  log and the organisation's administrators are told.
- **Plan:** entitlement `authenticated_scans`: Growth and Enterprise. A platform administrator can grant it to any plan or organisation. Feature flag `signed_in_audits`.
- **Credits:** unchanged. One credit per page audited. A login that fails returns every credit (nothing was audited), and the login itself is free.

### How a signed-in audit runs
1. At the start, the worker reads and decrypts the login (nothing else in the platform ever does) and signs in once, in a fresh browser context, using the same egress proxy as every scan.
2. **Before typing anything it checks the page it is on is the project's own origin.** If the sign-in address redirects elsewhere, it stops with `login_redirected_away`. A
   credential is never typed into a page on another host.
3. The browser's cookies and storage after signing in are kept **in memory only** and given to each page's fresh context. They are never written to disk, to the database, to a
   log or to a report, and are dropped when the audit ends.
4. The worker only **opens the chosen pages and reads them**. After sign-in it clicks nothing and submits nothing. A chosen page whose address looks like signing out (`logout`,
   `signout`, `log-out`, `sign-out`, `disconnect`) is not opened (`logout_page`), so an audit cannot end its own session.
5. A page must be on the project's site. Any other address is skipped (`off_site`).
6. If a page sends the browser back to the sign-in page (the session ended), the worker signs in again, at most twice in one audit, and retries that page once. A page that still
   lands on the sign-in page is recorded as `login_required` and its credit is returned.
7. **Lock-out protection.** After **three failed sign-ins in a row** the login is marked failing and no audit or schedule uses it until someone tests it successfully. A wrong
   password retried by a daily schedule must not lock the customer's test account. A test can be run at most five times an hour per project.
8. The result of every audit says whether it was **signed in** (`scan_jobs.authenticated`), shown on the audit and in reports, so nobody mistakes it for a public-visitor audit.

### Test sign-in
`POST /projects/{id}/login/test` queues `web.login_test` on the web queue and the page polls. It does the sign-in and the success check, reads no page and costs no credit, and stores
only: ok or failed, a code, a plain-language message, the time, and the **path** of the page it landed on (no query string, which may hold tokens). A login is saved without a passing
test, but only a login whose last test passed (or an audit that signed in) shows as **Working**.

### Failure codes (plain-language messages, no detail from the customer's site)
`login_unreachable`, `login_form_not_found`, `login_rejected`, `login_needs_verification` (a code or two-step prompt appeared), `login_captcha`, `login_redirected_away`, `login_timeout`,
`login_failing` (locked out by rule 7), `login_required` (a page sent us back), `logout_page`, `off_site`.

## Data: what a signed-in page may contain
A signed-in page can hold personal data (names, email, orders). We reduce what we keep, and are honest about what remains:
- The page asks for a **test account with no real personal data**, and says so next to the form.
- **No screenshots** of signed-in pages unless the person turns them on for that project.
- Findings keep the element's own HTML (the existing rule), which can include text from the page. **Share links (ADR 0034) therefore show a notice** on a project with a login
  when one is created: the shared view lists page addresses and element snippets from signed-in pages. They are not hidden in this slice. Not decided here: hiding signed-in
  findings from share links.
- The session and the credentials are removed when the login or the project is removed (the row is deleted; there is no soft delete).

## What this does not do yet
- **Page discovery while signed in.** Find pages is a plain HTTP crawl that cannot sign in. Pages behind a login are added by hand or pasted as a list (already built) and then audited.
- **Saved browser session upload**, TOTP secrets for two-step verification, and sign-in through single sign-on. Later slices.
- **Several logins per project** (for example a user role and an admin role) and recorded click-by-click journeys.
- **Customer-held secret storage** (their own KMS or secrets manager). The credential is encrypted with the platform key.
- Hiding signed-in findings from share links; the `/v1` API setting `signed_in` per audit (it follows the project's default).

## Tests
Fixture site with a sign-in form (one-step and two-step), a wrong password, a CAPTCHA page, a verification prompt, a page that expires the session, and a page that redirects the
sign-in address to another host. Assertions: nothing secret in any API response, log line or finding; a credential is never typed on another origin; three failures stop the login;
credits are returned on a failed sign-in; row-level security (another organisation or a non-manager sees nothing); the page passes the accessibility gates.
