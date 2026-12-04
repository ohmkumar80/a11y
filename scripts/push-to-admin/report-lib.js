// Library for report-test-bugs.js: result-file parsers, severity rules, the planner (dedup, flaky, limits,
// auto-close) and a locked-down client for the 9th Direction admin API. No dependencies; Node 18+.
// Kept separate from the CLI so every rule can be unit tested (report-test-bugs.test.js).
'use strict';
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');

// ---------- constants ----------
const AREAS = ['functional', 'performance', 'security'];
// The result sources each area must produce when the workflow runs it. A source with no file means its step
// crashed before writing results, which is reported as a problem and never read as "all clear".
const EXPECTED = {
  functional: ['playwright', 'pytest-api', 'vitest-ui', 'checks-ui'],
  performance: ['k6', 'lighthouse'],
  security: ['gitleaks', 'pnpm-audit', 'pip-audit', 'codeql', 'zap', 'trivy-api', 'trivy-web', 'trivy-web-worker', 'trivy-docs-worker'],
};
const EPIC_TITLES = { functional: 'Nightly testing: Functional', performance: 'Nightly testing: Performance', security: 'Nightly testing: Security' };
const EPIC_TEXT = {
  functional: 'Bugs found by the nightly functional run: the Playwright e2e suite (with its axe checks), the API, worker and core pytest suites, and the UI unit tests.',
  performance: 'Bugs found by the nightly performance run: Lighthouse CI thresholds on key pages and k6 thresholds on key API endpoints, against a local stack.',
  security: 'Bugs found by the nightly security run: dependency audits, secret scan, CodeQL, container image scan and an OWASP ZAP baseline against a local stack.',
};
// taskTitle, ideaText, draftTitle and notes are the limits the server enforces (see push-to-admin.js). The three bug
// fields are NOT documented anywhere in this repo, so these are deliberately conservative guesses: if the real
// limit is higher we refuse valid text (safe); if it is lower the server answers with its own {error}, which is reported.
const LIMITS = { taskTitle: 300, notes: 5000, ideaText: 5000, draftTitle: 120, stepsToReproduce: 5000, environment: 500, foundIn: 100 };
const EXCERPT_CHARS = 1500; // an error message is quoted up to this size, with a visible marker when cut
const sevRank = (s) => Number(String(s).slice(1));
const worse = (a, b) => (sevRank(a) <= sevRank(b) ? a : b);
const stripAnsi = (s) => String(s || '').replace(/\u001b\[[0-9;]*[A-Za-z]/g, '');
const short = (sha) => String(sha || '').slice(0, 7);
const hash = (s) => crypto.createHash('sha256').update(String(s)).digest('hex').slice(0, 12);

// Tests in these areas guard tenant isolation or the SSRF boundary: a failure is a security-boundary failure (s1).
const S1_TEST = /rls|isolation|ssrf|egress|enterprise_security|cross[- ]tenant/i;

// ---------- secrets never leave this process ----------
const secretValues = new Set();
const addSecret = (v) => { if (v && String(v).length >= 4) secretValues.add(String(v)); };
function scrub(text) {
  let t = String(text);
  for (const s of secretValues) t = t.split(s).join('***');
  return t;
}

// ---------- finding model ----------
// status: fail | flaky | unretried | pass.  severity: s1..s4.
function mk(area, source, check, o = {}) {
  return { area, source, check, title: `[auto] ${area}: ${check}`, status: o.status || 'fail', severity: o.severity || 's3', message: stripAnsi(o.message || '').trim(), where: o.where || '', command: o.command || '', browser: o.browser || '', count: 1, reason: o.reason || '' };
}
const parsed = (source, findings = [], passes = []) => ({ source, findings, passes });
const functionalSeverity = (name) => (S1_TEST.test(name) ? 's1' : 's2');

// ---------- parsers ----------
function parsePlaywright(json, label = 'playwright') {
  const findings = []; const passes = [];
  const walk = (suite, trail) => {
    const isFile = suite.title === suite.file || /\.(spec|test)\.[jt]sx?$/.test(suite.title || '');
    const t = suite.title && !isFile ? [...trail, suite.title] : trail;
    for (const spec of suite.specs || []) {
      for (const test of spec.tests || []) {
        const name = [...t, spec.title].join(' › ');
        const check = `e2e ${path.basename(spec.file || suite.file || '')} › ${name}`;
        const results = test.results || [];
        const last = results[results.length - 1] || {};
        const message = (last.errors && last.errors[0] && last.errors[0].message) || (last.error && last.error.message) || '';
        const base = { message, where: spec.file ? `${spec.file}:${spec.line || ''}` : '', browser: test.projectName || '', severity: functionalSeverity(check), command: `pnpm --filter @a11y/web e2e -g "${spec.title}"` };
        if (test.status === 'unexpected') findings.push(mk('functional', label, check, { ...base, status: 'fail' }));
        else if (test.status === 'flaky') findings.push(mk('functional', label, check, { ...base, status: 'flaky' }));
        else if (test.status === 'expected') passes.push(`[auto] functional: ${check}`);
      }
    }
    for (const s of suite.suites || []) walk(s, t);
  };
  for (const s of json.suites || []) walk(s, []);
  return parsed(label, findings, passes);
}

const xmlUnescape = (s) => String(s).replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&apos;/g, "'").replace(/&#(\d+);/g, (_, n) => String.fromCharCode(Number(n))).replace(/&amp;/g, '&');
function xmlAttrs(s) { const a = {}; for (const m of s.matchAll(/([\w:.-]+)="([^"]*)"/g)) a[m[1]] = xmlUnescape(m[2]); return a; }
// Returns [{ id, name, outcome: pass|fail|skip, message }] from a JUnit file (pytest, vitest).
function parseJUnitCases(xml) {
  const cases = [];
  for (const m of String(xml).matchAll(/<testcase\b([^>]*?)(?:\/>|>([\s\S]*?)<\/testcase>)/g)) {
    const a = xmlAttrs(m[1]); const inner = m[2] || '';
    const id = `${a.classname || ''}::${a.name || ''}`;
    const bad = /<(failure|error)\b([^>]*?)(?:\/>|>([\s\S]*?)<\/\1>)/.exec(inner);
    if (bad) { const head = xmlAttrs(bad[2]).message || ''; const body = xmlUnescape(bad[3] || '').trim(); cases.push({ id, name: a.name, classname: a.classname || '', file: a.file || '', outcome: 'fail', message: body && body !== head && !body.startsWith(head) ? `${head}\n${body}`.trim() : body || head }); }
    else if (/<skipped\b/.test(inner)) cases.push({ id, name: a.name, classname: a.classname || '', outcome: 'skip', message: '' });
    else cases.push({ id, name: a.name, classname: a.classname || '', outcome: 'pass', message: '' });
  }
  return cases;
}
const junitCheck = (label, c) => `${label} ${c.classname}::${c.name}`;
// Working directories of the pytest runs, as set in .github/workflows/nightly.yml.
const PYTEST_DIRS = { 'pytest-api': 'apps/api', 'pytest-core': 'libs/core' };
function junitCommand(label, c) {
  if (PYTEST_DIRS[label]) { const [a, b, ...cls] = c.classname.split('.'); return `cd ${PYTEST_DIRS[label]} && pytest ${[`${a}/${b}.py`, ...cls, c.name].join('::')}`; }
  return label === 'vitest-ui' ? 'pnpm --filter @a11y/ui test' : label;
}
// attempt1 is the full run. attempt2 is a re-run of ONLY the tests that failed in attempt1 (pytest --last-failed).
// Fails twice = real. Fails then passes = flaky. A failure with no re-run is not treated as real.
function parseJUnit(label, attempt1, attempt2, single) {
  const findings = []; const passes = [];
  if (single !== undefined) {
    for (const c of parseJUnitCases(single)) {
      const check = junitCheck(label, c);
      if (c.outcome === 'fail') findings.push(mk('functional', label, check, { message: c.message, severity: functionalSeverity(check), command: junitCommand(label, c) }));
      else if (c.outcome === 'pass') passes.push(`[auto] functional: ${check}`);
    }
    return parsed(label, findings, passes);
  }
  const second = attempt2 === undefined ? null : new Map(parseJUnitCases(attempt2).map((c) => [c.id, c]));
  for (const c of parseJUnitCases(attempt1)) {
    const check = junitCheck(label, c);
    if (c.outcome === 'pass') { passes.push(`[auto] functional: ${check}`); continue; }
    if (c.outcome !== 'fail') continue;
    const again = second && second.get(c.id);
    const base = { message: c.message, severity: functionalSeverity(check), command: junitCommand(label, c) };
    if (!again) findings.push(mk('functional', label, check, { ...base, status: 'unretried', reason: 'it failed once and the re-run did not report it, so it is not treated as a real failure' }));
    else if (again.outcome === 'pass') findings.push(mk('functional', label, check, { ...base, status: 'flaky' }));
    else findings.push(mk('functional', label, check, { ...base, message: again.message || c.message }));
  }
  return parsed(label, findings, passes);
}

// k6 results come from handleSummary in .github/nightly/k6/api.js: { metrics: { name: { values, thresholds: { expr: { ok } } } } }.
function parseK6(json) {
  if (!json || typeof json.metrics !== 'object') throw new Error('not a k6 results file (no metrics)');
  const findings = []; const passes = [];
  for (const [metric, m] of Object.entries(json.metrics || {})) {
    for (const [expr, t] of Object.entries(m.thresholds || {})) {
      const check = `k6 ${metric} ${expr}`;
      if (t.ok) { passes.push(`[auto] performance: ${check}`); continue; }
      const stat = /^([\w()]+?)\s*[<>=]/.exec(expr);
      const limit = Number((/[<>]=?\s*([\d.]+)/.exec(expr) || [])[1]);
      const actual = stat && m.values ? m.values[stat[1]] : undefined;
      const isRate = /^(http_req_failed|checks)/.test(metric);
      let severity = isRate ? 's2' : 's3'; // failed requests or failed checks under load are a broken endpoint; slowness alone is s3
      if (!isRate && Number.isFinite(limit) && Number.isFinite(actual) && actual >= 2 * limit) severity = 's2';
      findings.push(mk('performance', 'k6', check, { severity, message: `Threshold "${expr}" on ${metric} was breached.${actual !== undefined ? ` Measured ${stat[1]} = ${Number(actual).toFixed(3)}.` : ''}`, command: 'k6 run .github/nightly/k6/api.js' }));
    }
  }
  return parsed('k6', findings, passes);
}

// lhci writes .lighthouseci/assertion-results.json: [{ name, expected, actual, operator, passed, level, url, auditId, auditProperty }].
function parseLighthouse(list) {
  if (!Array.isArray(list)) throw new Error('not a Lighthouse assertion list (expected a JSON array)');
  const findings = [];
  for (const a of list) {
    if (a.passed || a.level === 'warn') continue;
    const page = (() => { try { const u = new URL(a.url); return u.pathname + u.search; } catch { return a.url; } })();
    const what = a.auditId || a.auditProperty || a.name;
    const exp = Number(a.expected); const act = Number(a.actual);
    const extreme = a.name === 'minScore' ? act < exp / 2 : act >= 2 * exp;
    findings.push(mk('performance', 'lighthouse', `lighthouse ${what} on ${page}`, { severity: extreme ? 's2' : 's3', message: `Assertion ${a.name} ${a.operator || ''} ${a.expected} failed on ${page}: measured ${a.actual}.`, command: 'pnpm dlx @lhci/cli autorun --config=.github/nightly/lighthouserc.json' }));
  }
  return parsed('lighthouse', findings, []);
}

const NPM_SEV = { critical: 's1', high: 's2', moderate: 's3', low: 's4' };
function parsePnpmAudit(json) {
  if (!json || typeof json.advisories !== 'object') throw new Error(`not a pnpm audit report${json && json.error ? ` (the tool reported: ${JSON.stringify(json.error).slice(0, 150)})` : ''}`);
  const findings = [];
  for (const adv of Object.values(json.advisories || {})) {
    const sev = NPM_SEV[adv.severity]; if (!sev) continue;
    const id = adv.github_advisory_id || (adv.cves && adv.cves[0]) || adv.id;
    const paths = (adv.findings || []).flatMap((f) => f.paths || []).slice(0, 3).join('; ');
    findings.push(mk('security', 'pnpm-audit', `pnpm audit ${adv.module_name}: ${id}`, { severity: sev, message: `${adv.title}. Vulnerable: ${adv.vulnerable_versions}. Patched: ${adv.patched_versions || 'none'}. ${adv.url || ''}${paths ? ` Path: ${paths}` : ''}`, command: 'pnpm audit --prod' }));
  }
  return parsed('pnpm-audit', findings, []);
}

// pip-audit reports no severity at all, so every finding is s3 (a person can raise it).
function parsePipAudit(json) {
  if (!json || !Array.isArray(json.dependencies)) throw new Error('not a pip-audit report (no dependencies list)');
  const findings = [];
  for (const dep of json.dependencies || []) for (const v of dep.vulns || []) {
    findings.push(mk('security', 'pip-audit', `pip-audit ${dep.name}: ${v.id}`, { severity: 's3', message: `${dep.name} ${dep.version}: ${String(v.description || '').slice(0, 300)} Fixed in: ${(v.fix_versions || []).join(', ') || 'no fix released'}. (pip-audit gives no severity, so this is filed as s3.)`, command: 'pip-audit' }));
  }
  return parsed('pip-audit', findings, []);
}

// Only the rule, file, line and commit are read. Secret, Match, Author and Email are never copied.
function parseGitleaks(list) {
  if (!Array.isArray(list)) throw new Error('not a gitleaks report (expected a JSON array)');
  const groups = new Map();
  for (const l of Array.isArray(list) ? list : []) {
    const key = `${l.RuleID} in ${l.File}`;
    const g = groups.get(key) || { rule: l.RuleID, file: l.File, lines: [], commit: l.Commit };
    g.lines.push(l.StartLine); groups.set(key, g);
  }
  const findings = [...groups.entries()].map(([key, g]) => mk('security', 'gitleaks', `secret ${key}`, { severity: 's1', message: `gitleaks rule ${g.rule} matched in ${g.file} at line(s) ${g.lines.slice(0, 5).join(', ')}, commit ${short(g.commit)}. The matched value is not recorded here. Rotate the credential if it was real.`, command: 'gitleaks detect --redact' }));
  return parsed('gitleaks', findings, []);
}

function sarifSeverity(rule, level) {
  const n = Number(rule && rule.properties && rule.properties['security-severity']);
  if (Number.isFinite(n) && n > 0) return n >= 9 ? 's1' : n >= 7 ? 's2' : n >= 4 ? 's3' : 's4';
  return level === 'error' ? 's3' : 's4';
}
function parseSarif(sarif, source = 'codeql') {
  if (!sarif || !Array.isArray(sarif.runs)) throw new Error('not a SARIF file (no runs)');
  const groups = new Map();
  for (const run of sarif.runs || []) {
    const rules = (run.tool && run.tool.driver && run.tool.driver.rules) || [];
    for (const r of run.results || []) {
      const rule = (r.rule && rules[r.rule.index]) || rules.find((x) => x.id === r.ruleId) || (typeof r.ruleIndex === 'number' ? rules[r.ruleIndex] : null);
      const loc = r.locations && r.locations[0] && r.locations[0].physicalLocation;
      const file = (loc && loc.artifactLocation && loc.artifactLocation.uri) || '(unknown file)';
      const key = `${r.ruleId} in ${file}`;
      const g = groups.get(key) || { rule: r.ruleId, file, severity: null, lines: [], text: (r.message && r.message.text) || '' };
      const sev = sarifSeverity(rule, r.level);
      g.severity = g.severity ? worse(g.severity, sev) : sev;
      if (loc && loc.region && loc.region.startLine) g.lines.push(loc.region.startLine);
      groups.set(key, g);
    }
  }
  const findings = [...groups.entries()].map(([key, g]) => mk('security', source, `${source} ${key}`, { severity: g.severity, message: `${g.text} Line(s): ${g.lines.slice(0, 5).join(', ') || 'n/a'}${g.lines.length > 5 ? ` and ${g.lines.length - 5} more` : ''}.`, where: g.file, command: 'CodeQL analysis (see the nightly workflow)' }));
  return parsed(source, findings, []);
}

const TRIVY_SEV = { CRITICAL: 's1', HIGH: 's2', MEDIUM: 's3', LOW: 's4' };
// One bug per image and package (one upgrade fixes all of a package's CVEs). The title stays the same as CVEs come and go.
function parseTrivy(json, label) {
  if (!json || json.SchemaVersion === undefined) throw new Error('not a Trivy report (no SchemaVersion)');
  const groups = new Map();
  for (const res of json.Results || []) for (const v of res.Vulnerabilities || []) {
    const sev = TRIVY_SEV[v.Severity]; if (!sev) continue; // UNKNOWN has no severity to map
    const g = groups.get(v.PkgName) || { severity: sev, target: res.Target, installed: v.InstalledVersion, cves: [] };
    g.severity = worse(g.severity, sev); g.cves.push(`${v.VulnerabilityID} (${v.Severity}, fixed in ${v.FixedVersion || 'no fix released'})`);
    groups.set(v.PkgName, g);
  }
  const findings = [...groups.entries()].map(([pkg, g]) => mk('security', `trivy-${label}`, `trivy ${label}: ${pkg}`, { severity: g.severity, message: `${pkg} ${g.installed} in ${g.target} has ${g.cves.length} known vulnerabilit${g.cves.length === 1 ? 'y' : 'ies'}: ${g.cves.slice(0, 6).join('; ')}${g.cves.length > 6 ? `; and ${g.cves.length - 6} more` : ''}.`, command: `trivy image (${label})` }));
  return parsed(`trivy-${label}`, findings, []);
}

// The first whole sentence of an HTML description, so nothing is ever cut mid-sentence.
const firstSentence = (html) => { const t = stripAnsi(String(html || '').replace(/<[^>]+>/g, ' ')).replace(/\s+/g, ' ').trim(); const m = /^.*?[.!?](?=\s|$)/.exec(t); return m ? m[0] : t; };
const ZAP_SEV = { 3: 's2', 2: 's3', 1: 's4' }; // riskcode 0 is informational: not a defect
function parseZap(json) {
  if (!json || !Array.isArray(json.site)) throw new Error('not a ZAP report (no site list)');
  const findings = [];
  for (const site of json.site || []) for (const al of site.alerts || []) {
    const sev = ZAP_SEV[Number(al.riskcode)]; if (!sev) continue;
    const where = (al.instances || []).slice(0, 5).map((i) => `${i.method || 'GET'} ${i.uri}`).join('; ');
    findings.push(mk('security', 'zap', `zap ${al.alert || al.name} (${al.pluginid})`, { severity: sev, message: `${al.riskdesc || al.alert}. ${firstSentence(al.desc)} Seen on ${al.count || (al.instances || []).length} URL(s): ${where}`, command: 'ZAP baseline against the local stack' }));
  }
  return parsed('zap', findings, []);
}

// ---------- reading a results folder ----------
function walkFiles(dir) {
  const out = [];
  if (!fs.existsSync(dir)) return out;
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) out.push(...walkFiles(p)); else out.push(p);
  }
  return out;
}
// Returns { sources: [{source, area, findings, passes}], unreadable: [file], areasSeen: Set }.
function loadResults(dir) {
  const sources = []; const unreadable = []; const junit = {};
  const read = (f) => fs.readFileSync(f, 'utf8');
  for (const f of walkFiles(dir).sort()) {
    const b = path.basename(f); let m;
    try {
      if (/^playwright.*\.json$/.test(b)) sources.push(parsePlaywright(JSON.parse(read(f))));
      else if ((m = /^junit-(.+?)(?:\.attempt([12]))?\.xml$/.exec(b))) { const j = (junit[m[1]] ||= {}); j[m[2] ? `a${m[2]}` : 'single'] = read(f); }
      else if (/^k6.*\.json$/.test(b)) sources.push(parseK6(JSON.parse(read(f))));
      else if (/^lighthouse.*\.json$/.test(b)) sources.push(parseLighthouse(JSON.parse(read(f))));
      else if (/^pnpm-audit.*\.json$/.test(b)) sources.push(parsePnpmAudit(JSON.parse(read(f))));
      else if (/^pip-audit.*\.json$/.test(b)) sources.push(parsePipAudit(JSON.parse(read(f))));
      else if (/^gitleaks.*\.json$/.test(b)) sources.push(parseGitleaks(JSON.parse(read(f))));
      else if (/\.sarif$/.test(b)) sources.push(parseSarif(JSON.parse(read(f)), b.replace(/\.sarif$/, '').split('-')[0] === 'codeql' ? 'codeql' : b.replace(/\.sarif$/, '')));
      else if ((m = /^trivy-(.+)\.json$/.exec(b))) sources.push(parseTrivy(JSON.parse(read(f)), m[1]));
      else if (/^zap.*\.json$/.test(b)) sources.push(parseZap(JSON.parse(read(f))));
    } catch (e) { unreadable.push(`${b}: ${e.message}`); }
  }
  for (const [label, j] of Object.entries(junit)) {
    try { sources.push(j.single !== undefined ? parseJUnit(label, undefined, undefined, j.single) : j.a1 !== undefined ? parseJUnit(label, j.a1, j.a2) : (() => { throw new Error('only an attempt2 file was found'); })()); }
    catch (e) { unreadable.push(`junit-${label}: ${e.message}`); }
  }
  for (const s of sources) s.area = (s.findings[0] && s.findings[0].area) || areaOfSource(s.source);
  return { sources, unreadable };
}
function areaOfSource(src) {
  if (/^(playwright|pytest|vitest)/.test(src)) return 'functional';
  if (/^(k6|lighthouse)/.test(src)) return 'performance';
  return 'security';
}

// ---------- building the bug fields ----------
function runContext(env = process.env, now = new Date()) {
  const sha = env.GITHUB_SHA || '';
  const runUrl = env.GITHUB_SERVER_URL && env.GITHUB_REPOSITORY && env.GITHUB_RUN_ID ? `${env.GITHUB_SERVER_URL}/${env.GITHUB_REPOSITORY}/actions/runs/${env.GITHUB_RUN_ID}` : '(local run, no workflow URL)';
  const runner = [env.RUNNER_OS, env.RUNNER_ARCH].filter(Boolean).join(' ');
  const image = [env.ImageOS, env.ImageVersion].filter(Boolean).join(' ');
  return {
    runUrl, sha, date: now.toISOString().slice(0, 10), ref: env.GITHUB_REF_NAME || '',
    foundIn: env.RELEASE_TAG || (env.GITHUB_REF_NAME && sha ? `${env.GITHUB_REF_NAME}@${short(sha)}` : ''),
    runnerText: env.GITHUB_ACTIONS ? `GitHub Actions${runner ? `, ${runner}` : ''}${image ? ` (${image})` : ''}` : 'local run',
  };
}
function excerpt(msg) {
  const m = scrub(msg);
  return m.length > EXCERPT_CHARS ? `${m.slice(0, EXCERPT_CHARS)}\n[message cut at ${EXCERPT_CHARS} of ${m.length} characters; the full text is in the run's artifacts]` : m;
}
function stepsFor(f, ctx, seenCount = 1) {
  return [
    `auto-id: ${hash(f.title)}`, `auto-source: ${f.source}`, '',
    `Check: ${f.check}`, f.where && `Where: ${f.where}`, f.count > 1 && `Occurrences in this run: ${f.count}`,
    `Run: ${ctx.runUrl}`, `Commit: ${ctx.sha || '(unknown)'}${ctx.ref ? ` on ${ctx.ref}` : ''}`,
    f.command && `Re-run: ${f.command}`, '', 'Observed:', excerpt(f.message) || '(the tool gave no message)', '',
    `Seen on ${seenCount} run(s). Last seen: ${ctx.date} ${ctx.runUrl}`,
  ].filter((x) => x !== false && x !== undefined).join('\n');
}
function bugFields(f, ctx) {
  return {
    title: f.title,
    notes: `Found by the nightly test automation (${f.source}, ${f.area}). The "auto-id" and "auto-source" lines in the steps are used by the automation: please leave them in place.`,
    type: 'bug', severity: f.severity, stepsToReproduce: stepsFor(f, ctx),
    environment: [ctx.runnerText, f.browser && `browser: ${f.browser}`].filter(Boolean).join('; '),
    foundIn: ctx.foundIn,
  };
}
// Adds this run to an existing bug without growing it: the "Last seen" and count lines are replaced, not appended.
function refreshedSteps(existingSteps, ctx) {
  const seen = Number((/Seen on (\d+) run/.exec(existingSteps || '') || [])[1] || 1) + 1;
  const line = `Seen on ${seen} run(s). Last seen: ${ctx.date} ${ctx.runUrl}`;
  const lines = String(existingSteps || '').split('\n');
  const i = lines.findIndex((l) => /^Seen on \d+ run/.test(l));
  if (i >= 0) lines[i] = line; else lines.push('', line);
  return lines.join('\n');
}
function limitProblems(fields) {
  const over = [];
  for (const [k, lim] of [['title', LIMITS.taskTitle], ['notes', LIMITS.notes], ['stepsToReproduce', LIMITS.stepsToReproduce], ['environment', LIMITS.environment], ['foundIn', LIMITS.foundIn]]) {
    if (fields[k] !== undefined && String(fields[k]).length > lim) over.push(`${k} is ${String(fields[k]).length} characters (limit ${lim})`);
  }
  return over;
}

// ---------- the planner ----------
// Pure: decides what to file, update, close and skip. No network.
function plan({ sources, existing = [], opts, ctx, epicIds = null }) {
  const failing = new Map(); const flaky = []; const skipped = []; const actions = [];
  const passes = new Set(sources.flatMap((s) => s.passes));
  const findings = sources.flatMap((s) => s.findings);
  for (const f of findings) {
    if (f.status === 'flaky') { flaky.push(f); continue; }
    if (f.status === 'unretried') { skipped.push({ title: f.title, reason: f.reason }); continue; }
    if (f.status !== 'fail') continue;
    const have = failing.get(f.title);
    if (!have) failing.set(f.title, { ...f }); else { have.count += 1; have.severity = worse(have.severity, f.severity); }
  }
  const open = new Map(existing.filter((t) => t.status !== 'done' && String(t.title).startsWith('[auto] ')).map((t) => [t.title, t]));
  let creates = 0;
  for (const f of [...failing.values()].sort((a, b) => sevRank(a.severity) - sevRank(b.severity) || a.title.localeCompare(b.title))) {
    if (sevRank(f.severity) > sevRank(opts.minSeverity)) { skipped.push({ title: f.title, reason: `severity ${f.severity} is below the filing threshold ${opts.minSeverity}; listed here only` }); continue; }
    const hit = open.get(f.title);
    if (hit) {
      const fields = { stepsToReproduce: refreshedSteps(hit.stepsToReproduce, ctx) };
      if (hit.type !== 'bug') Object.assign(fields, bugFields(f, ctx), { title: undefined, notes: undefined, fixVersionId: opts.fixVersionId || undefined }); // finish a bug whose second step failed last time
      const over = limitProblems(fields);
      if (over.length) { actions.push({ kind: 'limit', title: f.title, over }); continue; }
      actions.push({ kind: 'update', finding: f, task: hit, fields }); continue;
    }
    if (!opts.fixVersionId) { skipped.push({ title: f.title, reason: 'NINTH_FIX_VERSION_ID is not set, so no new bug is filed' }); continue; }
    if (epicIds && !epicIds[f.area]) { actions.push({ kind: 'problem', title: f.title, message: `no epic "${EPIC_TITLES[f.area]}" exists; run report-test-bugs.js --ensure-epics` }); continue; }
    if (creates >= opts.maxNew) { skipped.push({ title: f.title, reason: `over the cap of ${opts.maxNew} new bugs per run; it will be filed on a later run if it still fails` }); continue; }
    const fields = bugFields(f, ctx); fields.fixVersionId = opts.fixVersionId;
    const over = limitProblems(fields);
    if (over.length) { actions.push({ kind: 'limit', title: f.title, over }); continue; }
    creates += 1; actions.push({ kind: 'create', finding: f, fields, epicId: epicIds ? epicIds[f.area] : null });
  }
  // Auto-close: off unless switched on, only after a full run, only bugs this automation created, only on a clean pass.
  if (opts.autoClose && opts.fullRun) {
    const ran = new Set(sources.map((s) => s.source));
    for (const t of existing) {
      if (t.status === 'done' || t.type !== 'bug' || !String(t.title).startsWith('[auto] ')) continue;
      const src = (/^auto-source: (.+)$/m.exec(t.stepsToReproduce || '') || [])[1];
      if (!src || !/^auto-id: /m.test(t.stepsToReproduce || '')) continue;      // not created by the automation
      if (!opts.user || t.createdBy !== opts.user) continue;                      // created by a person
      if (!ran.has(src) || failing.has(t.title) || flaky.some((f) => f.title === t.title)) continue;
      const isTest = /^(playwright|pytest|vitest)/.test(src);
      if (isTest ? !passes.has(t.title) : false) continue;                        // a test must be seen passing; a scanner just must not report it
      actions.push({ kind: 'close', task: t, fields: { status: 'done', stepsToReproduce: `${t.stepsToReproduce}\n\nPassing again on ${ctx.date}: ${ctx.runUrl}` } });
    }
  }
  const closeOver = actions.filter((a) => a.kind === 'close' && limitProblems(a.fields).length);
  for (const a of closeOver) { a.kind = 'limit'; a.title = a.task.title; a.over = limitProblems(a.fields); }
  return { actions, skipped, flaky, failing: [...failing.values()] };
}

// ---------- executing a plan ----------
async function execute(p, tracker, { live }) {
  const out = { filed: [], updated: [], closed: [], wouldFile: [], wouldUpdate: [], wouldClose: [], problems: [] };
  for (const a of p.actions) {
    const label = (a.finding && a.finding.title) || a.title || (a.task && a.task.title);
    if (a.kind === 'limit') { out.problems.push(`${label}: not sent, field over the tracker's limit: ${a.over.join('; ')}`); continue; }
    if (a.kind === 'problem') { out.problems.push(`${label}: ${a.message}`); continue; }
    if (!live) { (a.kind === 'create' ? out.wouldFile : a.kind === 'update' ? out.wouldUpdate : out.wouldClose).push(a); continue; }
    try {
      if (a.kind === 'create') {
        const made = await tracker.request('POST', '/project-tasks', { ideaId: a.epicId, title: a.fields.title, notes: a.fields.notes });
        const task = made && (made.id ? made : made.task);
        if (!task || !task.id) throw new Error('create returned no id; stopping this item so nothing is duplicated');
        try { await tracker.request('PUT', `/project-tasks/${task.id}`, { type: a.fields.type, severity: a.fields.severity, fixVersionId: a.fields.fixVersionId, stepsToReproduce: a.fields.stepsToReproduce, environment: a.fields.environment, foundIn: a.fields.foundIn }); }
        catch (e) { out.problems.push(`${label}: created ${task.key} but could not set the bug fields (${e.message}); the next run will find it by title and finish it`); out.filed.push({ key: task.key, severity: '?', title: label, partial: true }); continue; }
        out.filed.push({ key: task.key, severity: a.fields.severity, title: label });
      } else if (a.kind === 'update') {
        const body = {}; for (const [k, v] of Object.entries(a.fields)) if (v !== undefined) body[k] = v;
        await tracker.request('PUT', `/project-tasks/${a.task.id}`, body);
        out.updated.push({ key: a.task.key, severity: a.task.severity || a.fields.severity, title: label });
      } else if (a.kind === 'close') {
        await tracker.request('PUT', `/project-tasks/${a.task.id}`, a.fields);
        out.closed.push({ key: a.task.key, title: label });
      }
    } catch (e) { out.problems.push(`${label}: ${e.message}`); }
  }
  return out;
}

// ---------- the step summary ----------
function renderSummary({ live, ctx, areas, p, res, unreadable, missingAreas, onlineChecked }) {
  const L = []; const row = (x) => `- ${x.key ? `**${x.key}** ` : ''}${x.severity ? `[${x.severity}] ` : ''}${x.title}`;
  L.push(`## Nightly bug report: ${live ? 'LIVE' : 'DRY RUN (nothing was written to the tracker)'}`, '');
  L.push(`Run: ${ctx.runUrl} · commit \`${short(ctx.sha) || 'n/a'}\` · areas: ${areas.join(', ') || 'none'}${onlineChecked ? '' : live ? '' : ' · tracker not contacted (dedupe not previewed)'}`, '');
  L.push('| Filed | Updated | Closed | Skipped | Flaky (not filed) | Problems |', '|---|---|---|---|---|---|');
  L.push(`| ${live ? res.filed.length : `${res.wouldFile.length} would be`} | ${live ? res.updated.length : `${res.wouldUpdate.length} would be`} | ${live ? res.closed.length : `${res.wouldClose.length} would be`} | ${p.skipped.length} | ${p.flaky.length} | ${res.problems.length + unreadable.length + missingAreas.length} |`, '');
  const sect = (h, items, f = row) => { if (items.length) L.push(`### ${h}`, ...items.map(f), ''); };
  sect('Filed', res.filed); sect('Would file', res.wouldFile, (a) => row({ severity: a.fields.severity, title: a.fields.title }));
  sect('Updated (already open, seen again)', res.updated); sect('Would update', res.wouldUpdate, (a) => row({ key: a.task.key, title: a.task.title }));
  sect('Closed (passing again)', res.closed); sect('Would close', res.wouldClose, (a) => row({ key: a.task.key, title: a.task.title }));
  sect('Skipped', p.skipped, (s) => `- ${s.title}: ${s.reason}`);
  sect('Flaky: failed, then passed on retry. Not filed.', p.flaky, (f) => `- ${f.title}`);
  sect('Problems', [...res.problems, ...unreadable.map((u) => `result file could not be read: ${u}`), ...missingAreas.map((m) => `expected result "${m}" was not produced: its step may have crashed before writing it, so nothing is known about that check`)], (x) => `- ${x}`);
  if (!p.actions.length && !p.skipped.length && !p.flaky.length && !res.problems.length) L.push('No failing checks.', '');
  return L.join('\n');
}

// ---------- tracker client ----------
class ApiError extends Error { constructor(status, msg) { super(msg); this.status = status; } }
// Method + path allow-list. Wider than push-to-admin on purpose (bugs, versions), still no DELETE and no comment endpoints.
const ALLOWED = [
  ['POST', /^\/login$/], ['GET', /^\/projects$/], ['GET', /^\/projects\/\d+\/versions$/],
  ['GET', /^\/project-ideas\?project=\d+$/], ['POST', /^\/project-ideas$/], ['PUT', /^\/project-ideas\/\d+$/],
  ['GET', /^\/project-tasks\?project=\d+$/], ['POST', /^\/project-tasks$/], ['PUT', /^\/project-tasks\/\d+$/],
];
class Tracker {
  constructor({ base, user, password, fetchImpl = fetch }) {
    this.base = base.replace(/\/+$/, ''); this.user = user; this.password = password; this.fetch = fetchImpl; this.token = null;
    addSecret(password);
  }
  guard(method, p) {
    if (method === 'DELETE') throw new Error('DELETE is never used by this tool');
    if (!ALLOWED.some(([m, re]) => m === method && re.test(p))) throw new Error(`Not allowed: ${method} ${p}`);
  }
  static noRedirect(r) {
    if (r.status >= 300 && r.status < 400) throw new ApiError(r.status, `the server redirected to ${r.headers.get('location')}; set NINTH_BASE_URL to that host. Redirects are not followed so credentials never leave the configured host`);
  }
  async login() {
    this.guard('POST', '/login');
    const r = await this.fetch(`${this.base}/api/admin/login`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username: this.user, password: this.password }), redirect: 'manual', signal: AbortSignal.timeout(30000) });
    Tracker.noRedirect(r);
    const d = await r.json().catch(() => ({}));
    if (!r.ok || !d.token) throw new ApiError(r.status, `login failed: ${scrub(d.error || `HTTP ${r.status}`)}`);
    this.token = d.token; addSecret(d.token);
  }
  async request(method, p, body, retried = false) {
    this.guard(method, p);
    const r = await this.fetch(`${this.base}/api/admin${p}`, { method, headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${this.token}` }, body: body === undefined ? undefined : JSON.stringify(body), redirect: 'manual', signal: AbortSignal.timeout(30000) });
    Tracker.noRedirect(r);
    if (r.status === 401 && !retried) { await this.login(); return this.request(method, p, body, true); }
    const text = await r.text(); let data = null;
    try { data = text ? JSON.parse(text) : null; } catch { data = { error: text.slice(0, 200) }; }
    if (!r.ok) throw new ApiError(r.status, `${scrub((data && data.error) || `HTTP ${r.status}`)} (HTTP ${r.status})`);
    return data;
  }
}

module.exports = {
  AREAS, EXPECTED, EPIC_TITLES, EPIC_TEXT, LIMITS, ALLOWED, sevRank, addSecret, scrub, mk,
  parsePlaywright, parseJUnit, parseJUnitCases, parseK6, parseLighthouse, parsePnpmAudit, parsePipAudit, parseGitleaks, parseSarif, parseTrivy, parseZap,
  loadResults, runContext, bugFields, stepsFor, refreshedSteps, limitProblems, plan, execute, renderSummary, Tracker, ApiError,
};
