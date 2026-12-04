#!/usr/bin/env node
// Reads the result files the nightly jobs produce and files real failures as bugs in the 9th Direction tracker.
// Rules: see ~/.claude/CLAUDE.md "Release validation" and scripts/push-to-admin/README.md. No dependencies; Node 18+.
//
//   node report-test-bugs.js --input results --dry-run                 offline: prints what it would file, contacts nothing
//   node report-test-bugs.js --input results --dry-run --online        login + GETs only: also previews dedupe and closures
//   node report-test-bugs.js --input results --live                    files, updates and (if switched on) closes bugs
//   node report-test-bugs.js --ensure-epics [--live]                   creates the three "Nightly testing" epics if missing
'use strict';
const fs = require('fs');
const path = require('path');
const L = require('./report-lib');

const ROOT = path.resolve(__dirname, '..', '..');
const die = (msg, code = 1) => { console.error(msg); process.exit(code); };

function parseArgs(argv) {
  const a = { input: 'results', areas: L.AREAS, live: false, online: false, ensureEpics: false, fullRun: false, requireComplete: false, verbose: false, minSeverity: process.env.MIN_FILE_SEVERITY || 's3', maxNew: Number(process.env.MAX_NEW_BUGS || 10), projectKey: process.env.NINTH_PROJECT_KEY || 'A11Y', fixVersionId: process.env.NINTH_FIX_VERSION_ID || '' };
  for (let i = 0; i < argv.length; i++) {
    const x = argv[i]; const next = () => argv[++i];
    if (x === '--input') a.input = next();
    else if (x === '--areas') a.areas = String(next()).split(',').map((s) => s.trim()).filter(Boolean);
    else if (x === '--dry-run') a.live = false;
    else if (x === '--live') a.live = true;
    else if (x === '--online') a.online = true;
    else if (x === '--ensure-epics') a.ensureEpics = true;
    else if (x === '--full-run') a.fullRun = true;
    else if (x === '--require-complete') a.requireComplete = true;
    else if (x === '--verbose') a.verbose = true;
    else if (x === '--min-severity') a.minSeverity = next();
    else if (x === '--max-new') a.maxNew = Number(next());
    else if (x === '--project-key') a.projectKey = next();
    else if (x === '--fix-version-id') a.fixVersionId = next();
    else die(`Unknown argument: ${x}`);
  }
  const badArea = a.areas.filter((x) => !L.AREAS.includes(x));
  if (badArea.length) die(`Unknown area(s): ${badArea.join(', ')} (use ${L.AREAS.join(', ')})`);
  if (!/^s[1-4]$/.test(a.minSeverity)) die('--min-severity must be s1, s2, s3 or s4');
  if (!Number.isInteger(a.maxNew) || a.maxNew < 0) die('--max-new must be a whole number, 0 or more');
  if (a.fixVersionId && !/^\d+$/.test(String(a.fixVersionId))) die('The fix version id must be a number (NINTH_FIX_VERSION_ID)');
  return a;
}

// In CI the three NINTH_* values come from the environment only. Locally they may come from the gitignored .env.
function loadCreds() {
  const env = {};
  const file = path.join(ROOT, '.env');
  if (!process.env.GITHUB_ACTIONS && fs.existsSync(file)) for (const raw of fs.readFileSync(file, 'utf8').split(/\r?\n/)) {
    const m = /^\s*(?:export\s+)?(NINTH_[A-Z_]+)\s*=\s*(.*?)\s*$/.exec(raw); if (m) env[m[1]] = m[2].replace(/^(['"])(.*)\1$/, '$2');
  }
  for (const k of ['NINTH_BASE_URL', 'NINTH_USER', 'NINTH_PASSWORD']) if (process.env[k]) env[k] = process.env[k];
  const missing = ['NINTH_BASE_URL', 'NINTH_USER', 'NINTH_PASSWORD'].filter((k) => !env[k]);
  if (missing.length) die(`Missing: ${missing.join(', ')} (GitHub Secrets in CI, the gitignored .env locally)`);
  return env;
}

const asList = (r, ...names) => (Array.isArray(r) ? r : names.map((n) => r && r[n]).find(Array.isArray) || []);
const firstLine = (i) => String(i.rawText || '').split('\n')[0].trim();
const epicIdsFrom = (ideas) => Object.fromEntries(L.AREAS.map((area) => { const i = ideas.find((x) => firstLine(x) === L.EPIC_TITLES[area] || (x.aiDraft && x.aiDraft.title === L.EPIC_TITLES[area])); return [area, i ? i.id : null]; }));

async function connect(args) {
  const env = loadCreds();
  const tracker = new L.Tracker({ base: env.NINTH_BASE_URL, user: env.NINTH_USER, password: env.NINTH_PASSWORD });
  await tracker.login();
  const projects = asList(await tracker.request('GET', '/projects'), 'projects', 'items');
  const project = projects.find((p) => p.key === args.projectKey);
  if (!project) die(`Project with key ${args.projectKey} was not found.`);
  return { tracker, project, user: env.NINTH_USER, host: new URL(env.NINTH_BASE_URL).host };
}

async function ensureEpics(args) {
  const { tracker, project, host } = await connect(args);
  console.log(`${args.live ? 'LIVE' : 'DRY RUN'}: ensure the nightly epics in project ${project.key} on ${host}`);
  const ideas = asList(await tracker.request('GET', `/project-ideas?project=${project.id}`), 'ideas', 'items');
  const ids = epicIdsFrom(ideas);
  for (const area of L.AREAS) {
    const title = L.EPIC_TITLES[area];
    if (ids[area]) {
      const idea = ideas.find((x) => x.id === ids[area]);
      if (idea.status === 'accepted') { console.log(`  exists (idea ${ids[area]}): ${title}`); continue; }
      console.log(`  exists (idea ${ids[area]}) but its status is "${idea.status}", so it is not on the board as an epic: ${args.live ? 'accepting it' : 'would accept it'}`);
      if (args.live) try { await tracker.request('PUT', `/project-ideas/${idea.id}`, { status: 'accepted' }); } catch (e) { console.log(`  FAILED: ${e.message}`); process.exitCode = 3; }
      continue;
    }
    if (!args.live) { console.log(`  would create: ${title}`); continue; }
    const rawText = `${title}\n\n${L.EPIC_TEXT[area]}\n\nBugs here are filed by scripts/push-to-admin/report-test-bugs.js. Their titles start with "[auto]".`;
    if (rawText.length > L.LIMITS.ideaText || title.length > L.LIMITS.draftTitle) die(`Epic text for ${area} is over the server limits; nothing sent.`, 2);
    try {
      const made = await tracker.request('POST', '/project-ideas', { rawText, projectId: project.id });
      const idea = made && (made.id ? made : made.idea);
      if (!idea || !idea.id) throw new Error('create returned no id; stopping so nothing is duplicated');
      // status "accepted" is what makes an idea show as an epic on the board; a new idea stays in the inbox.
      await tracker.request('PUT', `/project-ideas/${idea.id}`, { aiDraft: { title, problem: '', outcome: '', scope: [], risks: [], openQuestions: [] }, status: 'accepted' });
      console.log(`  created (idea ${idea.id}): ${title}`);
    } catch (e) { console.log(`  FAILED: ${title}: ${e.message}`); process.exitCode = 3; }
  }
}

function describeAction(a) {
  const f = a.fields || {};
  if (a.kind === 'create') return [`CREATE [${f.severity}] ${f.title}`, `    epic idea: ${a.epicId ?? '(resolved online)'}   fixVersionId: ${f.fixVersionId}   foundIn: ${f.foundIn || '(none)'}`, `    environment: ${f.environment}`, `    title ${f.title.length}/${L.LIMITS.taskTitle} chars · steps ${f.stepsToReproduce.length}/${L.LIMITS.stepsToReproduce} chars`, ...f.stepsToReproduce.split('\n').map((l) => `      | ${l}`)].join('\n');
  if (a.kind === 'update') return `UPDATE ${a.task.key} (open, same title): replace the "Seen on / Last seen" line in its steps\n      | ${f.stepsToReproduce.split('\n').filter((l) => /^Seen on/.test(l)).join('\n      | ')}`;
  if (a.kind === 'close') return `CLOSE ${a.task.key} -> done: ${a.task.title}`;
  return `${a.kind.toUpperCase()}: ${a.title}`;
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  if (args.ensureEpics) return ensureEpics(args);

  const { sources, unreadable } = L.loadResults(path.resolve(args.input));
  const missingAreas = args.requireComplete ? args.areas.flatMap((a) => L.EXPECTED[a]).filter((src) => !sources.some((s) => s.source === src)) : [];
  const ctx = L.runContext();
  const online = args.live || args.online;
  let tracker = null; let existing = []; let epicIds = null; let user = ''; let fixVersionId = args.fixVersionId;
  const problemsEarly = [];
  console.log(`${args.live ? 'LIVE' : 'DRY RUN'}${online ? '' : ' (offline: the tracker is not contacted)'} · results: ${path.resolve(args.input)} · sources read: ${sources.map((s) => s.source).join(', ') || 'none'}`);

  if (online) {
    const c = await connect(args); tracker = c.tracker; user = c.user;
    console.log(`Tracker: ${c.host}, project ${c.project.key}`);
    epicIds = epicIdsFrom(asList(await tracker.request('GET', `/project-ideas?project=${c.project.id}`), 'ideas', 'items'));
    existing = asList(await tracker.request('GET', `/project-tasks?project=${c.project.id}`), 'tasks', 'items');
    if (fixVersionId) {
      const versions = asList(await tracker.request('GET', `/projects/${c.project.id}/versions`), 'versions', 'items');
      if (!versions.some((v) => String(v.id) === String(fixVersionId))) { problemsEarly.push(`fix version id ${fixVersionId} does not exist in project ${c.project.key}; no new bugs are filed`); fixVersionId = ''; }
    }
  }
  const opts = { minSeverity: args.minSeverity, maxNew: args.maxNew, fixVersionId, autoClose: process.env.AUTO_CLOSE_BUGS === 'true', fullRun: args.fullRun, user };
  const p = L.plan({ sources: sources.filter((s) => args.areas.includes(s.area)), existing, opts, ctx, epicIds });
  const res = await L.execute(p, tracker, { live: args.live });
  res.problems.unshift(...problemsEarly);

  for (const a of p.actions) console.log(`\n${describeAction(a)}`);
  const summary = L.renderSummary({ live: args.live, ctx, areas: args.areas, p, res, unreadable, missingAreas, onlineChecked: online });
  console.log(`\n${'-'.repeat(60)}\n${summary}`);
  if (process.env.GITHUB_STEP_SUMMARY) fs.appendFileSync(process.env.GITHUB_STEP_SUMMARY, `${summary}\n`);
  if (args.live && (res.problems.length || unreadable.length || missingAreas.length)) process.exitCode = 3;
}

main().catch((e) => { console.error(`Stopped: ${L.scrub(e.message)}`); process.exit(1); });
