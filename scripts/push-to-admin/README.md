# push-to-admin

Pushes the epics and user stories in `docs/USER_STORIES.md` to the 9th Direction admin project-management API (epic = idea, story = task). Node 18+, no dependencies.

Run (from the repo root; needs `NINTH_BASE_URL`, `NINTH_USER`, `NINTH_PASSWORD` in `.env`):

    node scripts/push-to-admin/push-to-admin.js --parse                                   # show parsed structure, no network
    node scripts/push-to-admin/push-to-admin.js --dry-run --project-name "<name>" [--project-key KEY] [--verbose]   # login + GETs only
    node scripts/push-to-admin/push-to-admin.js --push    --project-name "<name>" [--project-key KEY] [--epic E26,E3]

Safe to re-run: ids are kept in `.push-state.json` (gitignored) and the server is checked for the same story ID before anything is created. Over-limit text stops the run instead of being cut. The script never sends DELETE.

---

# Nightly tests

`report-test-bugs.js` is the last step of [.github/workflows/nightly.yml](../../.github/workflows/nightly.yml). The workflow runs the checks, each job leaves a result file, and the `report-bugs` job turns real failures into bugs in the tracker (project A11Y). It follows the rules in `~/.claude/CLAUDE.md` ("Release validation"). `push-to-admin.js` is unchanged; the reporter has its own, wider but still locked-down, client (no DELETE, no redirects, an allow-list of method and path).

## What runs

| Area | Jobs | Result files |
|---|---|---|
| Functional | pytest for `apps/api` (this includes the worker, scanner and isolation tests), Playwright e2e with axe (unchanged gate), UI vitest, design-token contrast | `junit-pytest-api.attempt1/2.xml`, `playwright-e2e.json`, `junit-vitest-ui.xml`, `junit-checks-ui.xml` |
| Performance | stack started with docker compose on production images, then Lighthouse CI (6 public pages, median of 3) and k6 (at most 5 virtual users, about 50 s) | `lighthouse-assertions.json`, `k6-results.json` |
| Security | `pnpm audit --prod`, `pip-audit`, gitleaks (full history, redacted), CodeQL (Python, JS/TS), Trivy on the four images, ZAP baseline (passive) on the local web app | `pnpm-audit.json`, `pip-audit.json`, `gitleaks.json`, `codeql-*.sarif`, `trivy-<image>.json`, `zap-baseline.json` |

Functional tests keep their existing design: pytest talks to a Postgres service container and the e2e suite mocks the API per test. The compose stack is used where a real stack matters: performance and ZAP.

Lighthouse and k6 are used because the first measures what a browser experiences on the pages people open, and the second puts a small, bounded, repeatable load on the API endpoints. k6's thresholds fail the run directly, which keeps the "breach" rule simple. Thresholds are in `.github/nightly/lighthouserc.json` and `.github/nightly/k6/api.js`; they were set from local runs and should be tightened after a few nightly runs have shown the runner's real numbers.

## One-time setup (done by a person, in the GitHub settings)

1. **Environment** `bug-reporting` (Settings, Environments). Limit it to the `main` branch. Add the three **secrets** `NINTH_BASE_URL` (the `www` host, so no redirect is needed), `NINTH_USER`, `NINTH_PASSWORD`. Only the `report-bugs` job uses this environment. The reporter never prints, logs or uploads them.
2. **Repository variables** (Settings, Secrets and variables, Variables):

| Variable | Meaning | Default |
|---|---|---|
| `NINTH_FIX_VERSION_ID` | tracker version currently being validated (a number). Without it nothing new is filed | unset |
| `RELEASE_TAG` | goes in the bug's `foundIn`. If unset, `main@<commit>` is used | unset |
| `REPORT_BUGS_LIVE` | `true` lets scheduled runs, and manual runs with dry run unticked, write to the tracker | unset = dry run |
| `AUTO_CLOSE_BUGS` | `true` closes bugs created by this automation when their check passes on a full nightly run | unset = off |
| `MIN_FILE_SEVERITY` | lowest severity that is filed (s1 to s4). Lower ones are only listed in the summary | `s3` |
| `MAX_NEW_BUGS` | most new bugs per run. The rest are listed and filed on later runs | `10` |
| `TRIVY_SEVERITY` | image scan levels | `CRITICAL,HIGH` |

3. Create the three epics once: `node scripts/push-to-admin/report-test-bugs.js --ensure-epics --live` (without `--live` it only prints what it would do). They are "Nightly testing: Functional", "Nightly testing: Performance" and "Nightly testing: Security". Bugs are filed under the epic for their area.

## First live run checklist

1. Run the workflow by hand with dry run ticked. The `report-bugs` summary shows what would be filed, updated and closed, with the tracker read (login and GETs only).
2. Read it. Set `NINTH_FIX_VERSION_ID`. Set `REPORT_BUGS_LIVE=true` only when you are happy.
3. Leave `AUTO_CLOSE_BUGS` off until a few nights have gone well. A passing nightly proves the fix is on `main`, not that it is deployed; the global rule is to close a bug only after the fix is deployed and the check passes again.

## Rules the reporter follows

- **Real failures only.** A functional test that fails is run once more. Failed twice is real. Failed then passed is flaky: shown in the summary, never filed. A failure that was not re-run is not filed either.
- **One bug per distinct defect.** Title format `[auto] <area>: <check>`; the title is the dedup key. Image findings are grouped per image and package; CodeQL per rule and file; npm per advisory.
- **No duplicates.** If an open task has the same title, its steps are updated in place (the "Seen on N nightly runs. Last seen" line is replaced, so the field never grows). A done bug with the same title does not block a new one: that is a regression.
- **Limits.** A field over the tracker's limit is never sent or cut: it is reported in the summary and the run exits with 3. Only an error message is quoted with a visible cut marker ("[message cut at 1500 of N characters ...]") and the result is still checked against the limit. The limits for `stepsToReproduce`, `environment` and `foundIn` are not documented, so the values in `report-lib.js` are conservative guesses; the server's own `{error}` is reported if it disagrees.
- **A failed tracker call does not stop the rest.** It is listed with the server's message and the run exits with 3.
- **Missing results are not "all clear".** If a tool crashed before writing its file, or wrote an error instead of a report, the summary says so.
- **Auto-close** (off by default): only after a full run of all areas, only bugs with the automation's marker lines in their steps that were also created by the automation's own tracker account, and only if the check was seen passing (tests) or its scanner ran and no longer reports it. Never a bug a person made.
- **Nothing sensitive in a bug.** gitleaks findings carry the rule, file, line and short commit only; the matched value, author name and email are never read. Any secret value known to the process is replaced by `***` in everything sent.

## Severity mapping

| Finding | Severity |
|---|---|
| gitleaks secret; a failing isolation, SSRF or egress test (`rls`, `ssrf`, `egress`, `enterprise_security`, `isolation`) | s1 |
| Critical vulnerability (npm, CodeQL 9.0 and over, Trivy) | s1 |
| High vulnerability (CodeQL 7.0 to 8.9, Trivy HIGH, npm high, ZAP High) | s2 |
| Failed e2e (including axe), pytest or UI test, token contrast | s2 |
| k6 failed-request or failed-check threshold; any perf metric over twice its limit | s2 |
| Medium vulnerability (npm moderate, CodeQL 4.0 to 6.9, Trivy MEDIUM, ZAP Medium); `pip-audit` findings (it gives no severity) | s3 |
| Other performance threshold breach (Lighthouse, k6 latency) | s3 |
| Low vulnerability (and ZAP Low). Listed only, because `MIN_FILE_SEVERITY` is s3 | s4 |

## Using it locally

    node --test scripts/push-to-admin/report-test-bugs.test.js                    # unit tests
    node scripts/push-to-admin/report-test-bugs.js --input results --dry-run      # offline: prints what it would file, contacts nothing
    node scripts/push-to-admin/report-test-bugs.js --input results --dry-run --online   # also logs in and reads the tracker (no writes) to preview dedupe
    node scripts/push-to-admin/report-test-bugs.js --input results --live         # writes (needs NINTH_* in .env and NINTH_FIX_VERSION_ID)

`scripts/push-to-admin/fixtures/` holds a sample result set. The Playwright (with two tests edited to show a failure and a flaky pass), gitleaks and k6 files are real tool output; pytest, pnpm-audit, Trivy, ZAP, CodeQL and Lighthouse samples are small hand-written files in each tool's documented format (the parsers were also checked against real Trivy, ZAP and Lighthouse output produced locally).
