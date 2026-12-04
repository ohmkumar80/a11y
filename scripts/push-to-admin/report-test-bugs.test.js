// Run: node --test scripts/push-to-admin/
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const path = require('path');
const L = require('./report-lib');

const FX = path.join(__dirname, 'fixtures');
const read = (f) => fs.readFileSync(path.join(FX, f), 'utf8');
const ctx = L.runContext({ GITHUB_SHA: 'a'.repeat(40), GITHUB_REF_NAME: 'main', GITHUB_RUN_ID: '9', GITHUB_REPOSITORY: 'o/r', GITHUB_SERVER_URL: 'https://github.com', GITHUB_ACTIONS: 'true', RUNNER_OS: 'Linux', RUNNER_ARCH: 'X64' }, new Date('2026-12-05T00:00:00Z'));
const opts = (o = {}) => ({ minSeverity: 's3', maxNew: 10, fixVersionId: '3', autoClose: false, fullRun: false, user: 'bot', ...o });
const EPICS = { functional: 11, performance: 12, security: 13 };
const one = (area, check, o = {}) => ({ source: 'playwright', area, passes: [], findings: [L.mk(area, o.source || 'playwright', check, { severity: 's2', message: 'boom', ...o })] });
const run = (sources, o = {}) => L.plan({ sources, existing: o.existing || [], opts: opts(o.opts), ctx, epicIds: o.epics === undefined ? EPICS : o.epics });

// A tracker that records every call, for asserting what was and was not sent.
const fakeTracker = (impl = () => ({})) => { const calls = []; return { calls, request: async (m, p, b) => { calls.push([m, p, b]); return impl(m, p, b); } }; };

test('dedup: an open bug with the same title is updated, never duplicated', async () => {
  const f = one('functional', 'e2e a.spec.ts › x');
  const existing = [{ id: 7, key: 'A11Y-300', title: f.findings[0].title, status: 'todo', type: 'bug', severity: 's2', stepsToReproduce: 'auto-id: x\n\nSeen on 3 nightly run(s). Last seen: 2026-12-03 old-url' }];
  const p = run([f], { existing });
  assert.deepEqual(p.actions.map((a) => a.kind), ['update']);
  const t = fakeTracker();
  await L.execute(p, t, { live: true });
  assert.deepEqual(t.calls.map((c) => c[0] + ' ' + c[1]), ['PUT /project-tasks/7']);
  const steps = t.calls[0][2].stepsToReproduce;
  assert.match(steps, /Seen on 4 nightly run\(s\)\. Last seen: 2026-12-05 https:\/\/github\.com\/o\/r\/actions\/runs\/9/);
  assert.equal((steps.match(/Seen on/g) || []).length, 1, 'the line is replaced, not appended, so the field never grows');
});

test('dedup: a bug that is already done does not block a new one (regression)', () => {
  const f = one('functional', 'e2e a.spec.ts › x');
  const p = run([f], { existing: [{ id: 7, key: 'A11Y-300', title: f.findings[0].title, status: 'done', type: 'bug' }] });
  assert.deepEqual(p.actions.map((a) => a.kind), ['create']);
});

test('dedup: two failures of the same check in one run make one bug', () => {
  const a = one('functional', 'same'); const b = one('functional', 'same');
  assert.equal(run([a, b]).actions.length, 1);
});

test('flaky: fail then pass on retry is reported but never filed (playwright)', () => {
  const r = L.parsePlaywright(JSON.parse(read('playwright-results.json')));
  const p = run([r]);
  assert.equal(p.flaky.length, 1);
  assert.ok(!p.actions.some((a) => a.fields && a.fields.title === p.flaky[0].title));
  assert.ok(p.actions.some((a) => a.kind === 'create' && /axe: \/login as ANON \(light\)/.test(a.fields.title)), 'the test that failed twice is filed');
});

test('flaky: pytest attempt1 fail + attempt2 pass is flaky; fail twice is real; no rerun is not filed', () => {
  const r = L.parseJUnit('pytest-api', read('junit-pytest-api.attempt1.xml'), read('junit-pytest-api.attempt2.xml'));
  assert.deepEqual(r.findings.map((f) => f.status), ['fail', 'flaky', 'fail']);
  const unretried = L.parseJUnit('pytest-api', read('junit-pytest-api.attempt1.xml'), '<testsuites/>');
  assert.ok(unretried.findings.every((f) => f.status === 'unretried'));
  const p = run([unretried]);
  assert.equal(p.actions.length, 0);
  assert.equal(p.skipped.length, 3);
});

test('severity: isolation tests are s1, other failures s2; scanners follow their own scale', () => {
  const j = L.parseJUnit('pytest-api', read('junit-pytest-api.attempt1.xml'), read('junit-pytest-api.attempt2.xml'));
  assert.equal(j.findings.find((f) => /rls_isolation/.test(f.check)).severity, 's1');
  assert.equal(j.findings.find((f) => /test_projects/.test(f.check)).severity, 's2');
  assert.equal(L.parseGitleaks(JSON.parse(read('gitleaks.json'))).findings[0].severity, 's1');
  assert.deepEqual(L.parseTrivy(JSON.parse(read('trivy-api.json')), 'api').findings.map((f) => f.severity), ['s1', 's3']); // UNKNOWN is dropped
  const grouped = L.parseTrivy({ SchemaVersion: 2, Results: [{ Target: 't', Vulnerabilities: [{ VulnerabilityID: 'CVE-1', PkgName: 'libc', InstalledVersion: '1', Severity: 'HIGH' }, { VulnerabilityID: 'CVE-2', PkgName: 'libc', InstalledVersion: '1', Severity: 'MEDIUM' }] }] }, 'api').findings;
  assert.equal(grouped.length, 1, 'one bug per package'); assert.equal(grouped[0].severity, 's2'); assert.equal(grouped[0].title, '[auto] security: trivy api: libc');
  assert.deepEqual(L.parsePnpmAudit(JSON.parse(read('pnpm-audit.json'))).findings.map((f) => f.severity), ['s2', 's4']);
  const zap = L.parseZap(JSON.parse(read('zap-baseline.json'))).findings;
  assert.deepEqual(zap.map((f) => f.severity), ['s3']); // informational is not a defect
  const sarif = L.parseSarif(JSON.parse(read('codeql.sarif'))).findings;
  assert.equal(sarif.find((f) => /sql-injection/.test(f.check)).severity, 's2');
  assert.equal(sarif.filter((f) => /sql-injection/.test(f.check)).length, 1, 'two lines in one file are one defect');
  const lh = L.parseLighthouse(JSON.parse(read('lighthouse-assertions.json'))).findings;
  assert.deepEqual(lh.map((f) => f.severity), ['s3', 's2']); // 0.62 vs 0.8 is s3; LCP 6100 vs 2500 is more than 2x so s2
});

test('severity: k6 breaches. Failure rates are s2; slowness is s3 unless over twice the limit', () => {
  const k = L.parseK6({ metrics: {
    http_req_failed: { values: { rate: 0.4 }, thresholds: { 'rate<0.01': { ok: false } } },
    'http_req_duration{endpoint:me}': { values: { 'p(95)': 900 }, thresholds: { 'p(95)<800': { ok: false } } },
    'http_req_duration{endpoint:scans}': { values: { 'p(95)': 2500 }, thresholds: { 'p(95)<1000': { ok: false } } },
    checks: { values: { rate: 1 }, thresholds: { 'rate>0.99': { ok: true } } } } });
  assert.deepEqual(k.findings.map((f) => f.severity), ['s2', 's3', 's2']);
  assert.equal(k.passes.length, 1);
});

test('the filing threshold: s4 findings are listed, not filed', () => {
  const p = run([one('security', 'low thing', { severity: 's4', source: 'trivy-api' })]);
  assert.equal(p.actions.length, 0);
  assert.match(p.skipped[0].reason, /below the filing threshold s3/);
});

test('the per-run cap: extra new bugs are skipped with a reason, not dropped silently', () => {
  const many = Array.from({ length: 5 }, (_, i) => one('functional', `t${i}`));
  const p = run(many, { opts: { maxNew: 2 } });
  assert.equal(p.actions.filter((a) => a.kind === 'create').length, 2);
  assert.equal(p.skipped.length, 3);
  assert.match(p.skipped[0].reason, /cap of 2/);
});

test('limit check: an over-long field is never sent and never truncated, and it is reported', async () => {
  const f = one('functional', 'x'.repeat(400));
  const p = run([f]);
  assert.equal(p.actions[0].kind, 'limit');
  const t = fakeTracker();
  const res = await L.execute(p, t, { live: true });
  assert.equal(t.calls.length, 0);
  assert.match(res.problems[0], /title is \d+ characters \(limit 300\)/);
});

test('limit check: an update that would overflow the steps field is reported, not cut', () => {
  const f = one('functional', 'y');
  const existing = [{ id: 1, key: 'A11Y-1', title: f.findings[0].title, status: 'todo', type: 'bug', stepsToReproduce: 'z'.repeat(L.LIMITS.stepsToReproduce) }];
  assert.equal(run([f], { existing }).actions[0].kind, 'limit');
});

test('a long error message is quoted with a visible cut marker, and still checked against the limit', () => {
  const f = one('functional', 'z', { message: 'e'.repeat(4000) });
  const a = run([f]).actions[0];
  assert.equal(a.kind, 'create');
  assert.match(a.fields.stepsToReproduce, /\[message cut at 1500 of 4000 characters/);
});

test('no fix version: nothing new is filed, and the summary says why', () => {
  const p = run([one('functional', 'a')], { opts: { fixVersionId: '' } });
  assert.equal(p.actions.length, 0);
  assert.match(p.skipped[0].reason, /NINTH_FIX_VERSION_ID/);
});

test('a missing epic is a reported problem, and nothing is filed in the wrong epic', async () => {
  const p = run([one('security', 'a', { source: 'zap' })], { epics: { ...EPICS, security: null } });
  const t = fakeTracker();
  const res = await L.execute(p, t, { live: true });
  assert.equal(t.calls.length, 0);
  assert.match(res.problems[0], /--ensure-epics/);
});

test('files a bug in two steps: POST under the epic, then PUT type/severity/fixVersionId and the observed fields', async () => {
  const t = fakeTracker((m) => (m === 'POST' ? { id: 55, key: 'A11Y-310' } : {}));
  const res = await L.execute(run([one('security', 'a', { source: 'zap' })]), t, { live: true });
  assert.deepEqual(t.calls.map((c) => `${c[0]} ${c[1]}`), ['POST /project-tasks', 'PUT /project-tasks/55']);
  assert.equal(t.calls[0][2].ideaId, 13);
  const put = t.calls[1][2];
  assert.equal(put.type, 'bug'); assert.equal(put.severity, 's2'); assert.equal(put.fixVersionId, '3');
  assert.equal(put.foundIn, 'main@aaaaaaa'); assert.match(put.environment, /GitHub Actions, Linux X64/);
  assert.equal(res.filed[0].key, 'A11Y-310');
});

test('a failed tracker call is reported and the rest carries on', async () => {
  let n = 0;
  const t = fakeTracker((m) => { if (m === 'POST' && ++n === 1) throw new Error('title is too long (HTTP 400)'); return m === 'POST' ? { id: 60 + n, key: `A11Y-${n}` } : {}; });
  const res = await L.execute(run([one('functional', 'a'), one('functional', 'b')]), t, { live: true });
  assert.equal(res.problems.length, 1); assert.match(res.problems[0], /too long/);
  assert.equal(res.filed.length, 1);
});

test('if the second step fails, the half-made task is finished on the next run (found by title, not duplicated)', async () => {
  const t = fakeTracker((m) => { if (m === 'PUT') throw new Error('server error (HTTP 500)'); return { id: 70, key: 'A11Y-320' }; });
  const f = one('functional', 'half');
  const res = await L.execute(run([f]), t, { live: true });
  assert.match(res.problems[0], /created A11Y-320 but could not set the bug fields/);
  const next = run([f], { existing: [{ id: 70, key: 'A11Y-320', title: f.findings[0].title, status: 'todo', type: 'story', stepsToReproduce: '' }] });
  assert.equal(next.actions[0].kind, 'update');
  assert.equal(next.actions[0].fields.type, 'bug');
});

test('dry run never calls the tracker', async () => {
  const t = fakeTracker(() => { throw new Error('must not be called'); });
  const res = await L.execute(run([one('functional', 'a')]), t, { live: false });
  assert.equal(t.calls.length, 0);
  assert.equal(res.wouldFile.length, 1);
});

test('auto-close: off by default, and only for a full run, an automation marker and the automation account', () => {
  const title = '[auto] functional: e2e a.spec.ts › x';
  const mine = { id: 1, key: 'A11Y-1', title, status: 'todo', type: 'bug', createdBy: 'bot', stepsToReproduce: 'auto-id: 1\nauto-source: playwright\n' };
  const pass = { source: 'playwright', area: 'functional', findings: [], passes: [title] };
  const kinds = (o, existing = [mine]) => L.plan({ sources: [pass], existing, opts: opts(o), ctx, epicIds: EPICS }).actions.map((a) => a.kind);
  assert.deepEqual(kinds({}), [], 'switched off');
  assert.deepEqual(kinds({ autoClose: true }), [], 'not a full run');
  assert.deepEqual(kinds({ autoClose: true, fullRun: true }), ['close']);
  assert.deepEqual(kinds({ autoClose: true, fullRun: true }, [{ ...mine, createdBy: 'a-person' }]), [], 'created by a person');
  assert.deepEqual(kinds({ autoClose: true, fullRun: true }, [{ ...mine, stepsToReproduce: 'no marker' }]), [], 'no automation marker');
  assert.deepEqual(kinds({ autoClose: true, fullRun: true }, [{ ...mine, title: '[auto] functional: some other test' }]), [], 'a test that was not seen passing is not closed');
  assert.deepEqual(L.plan({ sources: [{ ...pass, source: 'zap', area: 'security' }], existing: [mine], opts: opts({ autoClose: true, fullRun: true }), ctx, epicIds: EPICS }).actions, [], 'its tool did not run');
});

test('auto-close: a scanner bug closes when the scanner ran and no longer reports it; a still-failing check never closes', () => {
  const title = '[auto] security: zap Content Security Policy (CSP) Header Not Set (10038)';
  const bug = { id: 2, key: 'A11Y-2', title, status: 'in_progress', type: 'bug', createdBy: 'bot', stepsToReproduce: 'auto-id: 2\nauto-source: zap\n' };
  const ran = { source: 'zap', area: 'security', findings: [], passes: [] };
  const o = opts({ autoClose: true, fullRun: true });
  assert.deepEqual(L.plan({ sources: [ran], existing: [bug], opts: o, ctx, epicIds: EPICS }).actions.map((a) => a.kind), ['close']);
  const still = { source: 'zap', area: 'security', passes: [], findings: [L.mk('security', 'zap', 'zap Content Security Policy (CSP) Header Not Set (10038)', { severity: 's3' })] };
  assert.deepEqual(L.plan({ sources: [still], existing: [bug], opts: o, ctx, epicIds: EPICS }).actions.map((a) => a.kind), ['update']);
});

test('secrets are scrubbed from anything that is sent', () => {
  L.addSecret('hunter2-password');
  const a = run([one('functional', 'leak', { message: 'login failed for hunter2-password' })]).actions[0];
  assert.ok(!a.fields.stepsToReproduce.includes('hunter2-password'));
});

test('gitleaks: the secret, author and email are never copied into a bug', () => {
  const r = L.parseGitleaks([{ RuleID: 'r', File: 'f.txt', StartLine: 3, Commit: 'abcdef1234', Secret: 'SUPERSECRETVALUE', Match: 'SUPERSECRETVALUE', Author: 'Some Person', Email: 'p@example.com' }]);
  const text = JSON.stringify(r.findings);
  for (const bad of ['SUPERSECRETVALUE', 'Some Person', 'p@example.com']) assert.ok(!text.includes(bad));
});

test('Tracker: no DELETE, only allow-listed method+path, and redirects are not followed', async () => {
  const t = new L.Tracker({ base: 'https://www.example.test', user: 'u', password: 'pw-for-tests', fetchImpl: async () => ({ status: 302, headers: { get: () => 'https://example.test/' }, ok: false }) });
  await assert.rejects(t.request('DELETE', '/project-tasks/1'), /DELETE is never used/);
  await assert.rejects(t.request('GET', '/project-comments?entity=task&id=1'), /Not allowed/);
  await assert.rejects(t.request('PUT', '/projects'), /Not allowed/);
  await assert.rejects(t.request('GET', '/project-tasks?project=3'), /redirected to https:\/\/example\.test\//);
});

test('Tracker: sends redirect:manual, logs in again once on a 401, and masks the password in errors', async () => {
  const seen = []; let logins = 0;
  const res = (status, body) => ({ status, ok: status < 400, headers: { get: () => null }, json: async () => body, text: async () => JSON.stringify(body) });
  const fetchImpl = async (url, init) => {
    seen.push([init.method, url.replace('https://t.test', ''), init.redirect]);
    if (url.endsWith('/login')) { logins += 1; return res(200, { token: `tok-${logins}-abcdef` }); }
    if (init.headers.Authorization === 'Bearer tok-1-abcdef') return res(401, { error: 'expired' });
    return res(200, [{ id: 1 }]);
  };
  const t = new L.Tracker({ base: 'https://t.test', user: 'u', password: 'pw-for-tests', fetchImpl });
  await t.login();
  assert.deepEqual(await t.request('GET', '/projects'), [{ id: 1 }]);
  assert.equal(logins, 2);
  assert.ok(seen.every((s) => s[2] === 'manual'));
  const bad = new L.Tracker({ base: 'https://t.test', user: 'u', password: 'pw-for-tests', fetchImpl: async () => res(400, { error: 'bad: pw-for-tests' }) });
  bad.token = 'x';
  await assert.rejects(bad.request('GET', '/projects'), (e) => !e.message.includes('pw-for-tests') && /bad: \*\*\*/.test(e.message));
});

test('a tool that wrote an error instead of a report is flagged as unreadable, never read as a clean pass', () => {
  assert.throws(() => L.parsePnpmAudit({ error: { code: 'ERR_PNPM_AUDIT_BAD_RESPONSE' } }), /not a pnpm audit report \(the tool reported/);
  assert.throws(() => L.parseTrivy({}, 'api'), /not a Trivy report/);
  assert.throws(() => L.parseZap({}), /not a ZAP report/);
  const tmp = fs.mkdtempSync(path.join(require('os').tmpdir(), 'rtb-'));
  fs.writeFileSync(path.join(tmp, 'pnpm-audit.json'), '{"error":{"code":"x"}}');
  const r = L.loadResults(tmp);
  assert.equal(r.sources.length, 0); assert.equal(r.unreadable.length, 1);
});

test('loadResults reads the whole fixtures folder and reports unreadable files', () => {
  const r = L.loadResults(FX);
  assert.deepEqual(r.sources.map((s) => s.source).sort(), ['codeql', 'gitleaks', 'k6', 'lighthouse', 'playwright', 'pnpm-audit', 'pytest-api', 'trivy-api', 'zap']);
  assert.deepEqual(r.unreadable, []);
});
