#!/usr/bin/env node
// Push the epics (## E<n>. headings) and tasks (| US-nnn | table rows) in docs/USER_STORIES.md
// into the 9th Direction admin project-management API. No dependencies; Node 18+.
// Usage: see README.md in this folder.
'use strict';
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');

const ROOT = path.resolve(__dirname, '..', '..');
const SOURCES = ['docs/USER_STORIES.md'];
const STATE_FILE = path.join(ROOT, '.push-state.json');
const LIMITS = { ideaText: 5000, draftTitle: 120, taskTitle: 300, taskNotes: 5000, blockedNote: 500, projectName: 200 };
// Story status in the md -> task status on the server.
const STATUS_MAP = { Done: 'done', Partly: 'in_progress', 'Not started': 'todo', Deferred: 'blocked', Later: 'todo', 'Slice 1 done': 'in_progress' };
// Priority is NOT in the md. It is derived from the plan's own signals (build order, the 2026-12-08 demo,
// "before the first paying customer", slice notes) and applies to open tasks only; done tasks keep the default.
const ids = (x) => new Set(x.trim().split(/\s+/).map((n) => `US-${n}`));
const HIGH = ids(`293 303 304  004 008 009 012 014  065 103 109 126 141 148 151 190 191 192 193 194 195 207 208 284 285
  087 202 203 204 205  331 332 333 334 335 337 338 340`);
const LOW = ids(`010 011 015 068 069 070 092 093 153 166 167 168 169 181 182 196 197 198 206 215 216 217 218 219 220
  231 232 233 234 236 250 251 252 253 254 260 261 262 263 264 265 266 321 322 323 346 347 348 349 358`);
const priorityFor = (id, status) => (status === 'done' ? undefined : HIGH.has(id) ? 'high' : LOW.has(id) ? 'low' : 'normal');
const ALLOWED_PATHS = ['/login', '/projects', '/project-ideas', '/project-tasks', '/project-assignees'];

// ---------- args ----------
function parseArgs(argv) {
  const a = { mode: null, verbose: false, epics: null, projectName: null, projectKey: null };
  for (let i = 0; i < argv.length; i++) {
    const x = argv[i];
    if (x === '--parse') a.mode = 'parse';
    else if (x === '--dry-run') a.mode = 'dry-run';
    else if (x === '--push') a.mode = 'push';
    else if (x === '--verbose') a.verbose = true;
    else if (x === '--epic') a.epics = String(argv[++i] || '').split(',').map((s) => s.trim().toUpperCase()).filter(Boolean);
    else if (x === '--project-name') a.projectName = argv[++i];
    else if (x === '--project-key') a.projectKey = argv[++i];
    else die(`Unknown argument: ${x}`);
  }
  if (!a.mode) die('Choose one of --parse, --dry-run or --push. See scripts/push-to-admin/README.md');
  return a;
}
function die(msg, code = 1) { console.error(msg); process.exit(code); }
const sha = (s) => crypto.createHash('sha256').update(JSON.stringify(s)).digest('hex').slice(0, 16);

// ---------- markdown parsing ----------
function splitRow(line) {
  const cells = []; let cur = '';
  for (let i = 1; i < line.length; i++) {
    const c = line[i];
    if (c === '\\' && line[i + 1] === '|') { cur += '|'; i++; }
    else if (c === '|') { cells.push(cur.trim()); cur = ''; }
    else cur += c;
  }
  return cells;
}

function parseFile(rel) {
  const lines = fs.readFileSync(path.join(ROOT, rel), 'utf8').split(/\r?\n/);
  const epics = []; const problems = []; let epic = null;
  lines.forEach((line, idx) => {
    const where = `${rel}:${idx + 1}`;
    const h = /^## (E\d+)\. (.+?)\s*$/.exec(line);
    if (h) { epic = { code: h[1], heading: `${h[1]}. ${h[2]}`, prose: [], tasks: [], line: idx + 1 }; epics.push(epic); return; }
    if (/^## /.test(line)) { epic = null; return; } // a non-epic section such as "## Summary"
    if (!epic) return;
    if (/^\| US-\d+ /.test(line)) {
      const c = splitRow(line);
      if (c.length !== 7) { problems.push(`${where}: expected 7 columns, found ${c.length}`); return; }
      const [id, persona, want, so, stage, status, notes] = c;
      if (!(status in STATUS_MAP)) { problems.push(`${where}: unknown status "${status}" for ${id}`); return; }
      epic.tasks.push({ id, persona, want, so, stage, mdStatus: status, mdNotes: notes, line: idx + 1 });
    } else if (line.trim() && !/^\|/.test(line) && !/^---/.test(line)) epic.prose.push(line.trim());
  });
  return { file: rel, epics, problems };
}

function buildItems(parsed) {
  const out = [];
  for (const f of parsed) for (const e of f.epics) {
    const tasks = e.tasks.map((t) => {
      const status = STATUS_MAP[t.mdStatus];
      const notes = [`So that: ${t.so}`, `Stage: ${t.stage}`, `Status in ${f.file}: ${t.mdStatus}`, t.mdNotes && `Notes: ${t.mdNotes}`, `Source: ${f.file}, ${e.heading}`].filter(Boolean).join('\n');
      return { id: t.id, priority: priorityFor(t.id, status), title: `${t.id}: As a ${t.persona}, I want ${t.want}`, notes, status, blockedNote: status === 'blocked' ? `Deferred. ${t.mdNotes || ''}`.trim() : undefined };
    });
    const rawText = [e.heading, '', `Source: ${f.file}`, ...(e.prose.length ? ['', ...e.prose] : []), '', `Stories (${tasks.length}):`,
      ...e.tasks.map((t) => `- ${t.id} [${t.mdStatus}]: ${t.want}`)].join('\n');
    const aiDraft = { title: e.heading, problem: '', outcome: '', scope: e.tasks.map((t) => `${t.id}: ${t.want}`), risks: [], openQuestions: [] };
    out.push({ file: f.file, code: e.code, heading: e.heading, prose: e.prose, rawText, aiDraft, tasks });
  }
  return out;
}

function checkLimits(items) {
  const bad = [];
  for (const e of items) {
    if (e.rawText.length > LIMITS.ideaText) bad.push(`${e.code} epic text is ${e.rawText.length} chars (limit ${LIMITS.ideaText})`);
    if (e.aiDraft.title.length > LIMITS.draftTitle) bad.push(`${e.code} epic title is ${e.aiDraft.title.length} chars (limit ${LIMITS.draftTitle})`);
    for (const t of e.tasks) {
      if (t.title.length > LIMITS.taskTitle) bad.push(`${t.id} title is ${t.title.length} chars (limit ${LIMITS.taskTitle})`);
      if (t.notes.length > LIMITS.taskNotes) bad.push(`${t.id} notes are ${t.notes.length} chars (limit ${LIMITS.taskNotes})`);
      if (t.blockedNote && t.blockedNote.length > LIMITS.blockedNote) bad.push(`${t.id} blockedNote is ${t.blockedNote.length} chars (limit ${LIMITS.blockedNote})`);
    }
  }
  return bad;
}

function printStructure(items, problems) {
  const total = items.reduce((n, e) => n + e.tasks.length, 0);
  console.log(`Parsed ${items.length} epics, ${total} tasks from ${SOURCES.join(', ')}\n`);
  for (const e of items) {
    const by = {}; e.tasks.forEach((t) => { by[t.status] = (by[t.status] || 0) + 1; });
    console.log(`${e.heading}\n    tasks: ${e.tasks.length}  (${Object.entries(by).map(([k, v]) => `${k} ${v}`).join(', ')})  epic text: ${e.rawText.length} chars${e.prose.length ? `  prose lines: ${e.prose.length}` : ''}`);
    if (e.tasks.length) console.log(`    first: ${e.tasks[0].id}   last: ${e.tasks[e.tasks.length - 1].id}`);
  }
  console.log('\nFields found per task: ID, persona (As a), I want, So that, Stage, Status, Notes.');
  console.log('Fields NOT in the md (so never sent): priority, dueDate, estimateMins, assignee; epic problem/outcome/risks/openQuestions.');
  if (problems.length) console.log(`\nParse problems:\n  ${problems.join('\n  ')}`);
}

// ---------- env + state ----------
function loadEnv() {
  const file = path.join(ROOT, '.env');
  const env = {};
  if (fs.existsSync(file)) for (const raw of fs.readFileSync(file, 'utf8').split(/\r?\n/)) {
    const m = /^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$/.exec(raw);
    if (!m || m[1].startsWith('#')) continue;
    env[m[1]] = m[2].replace(/^(['"])(.*)\1$/, '$2');
  }
  for (const k of ['NINTH_BASE_URL', 'NINTH_USER', 'NINTH_PASSWORD']) if (process.env[k]) env[k] = process.env[k];
  return env;
}
function loadState(base, projectName) {
  try {
    const s = JSON.parse(fs.readFileSync(STATE_FILE, 'utf8'));
    if (s.baseUrl === base && s.projectName === projectName) return s;
    console.warn('Ignoring .push-state.json: it was written for a different server or project name.');
  } catch { /* none yet */ }
  return { version: 1, baseUrl: base, projectName, project: null, epics: {} };
}
function saveState(state) {
  const tmp = `${STATE_FILE}.tmp`;
  fs.writeFileSync(tmp, JSON.stringify(state, null, 2));
  fs.renameSync(tmp, STATE_FILE);
}

// ---------- API ----------
class ApiError extends Error { constructor(status, msg) { super(msg); this.status = status; } }
let BASE = ''; let token = null; let creds = null;

function noRedirect(r) {
  if (r.status >= 300 && r.status < 400) throw new ApiError(r.status, `server redirects to ${r.headers.get('location')}; set NINTH_BASE_URL to that host (redirects are not followed so credentials never leave the configured host)`);
}
async function login() {
  const r = await fetch(`${BASE}/api/admin/login`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username: creds.user, password: creds.password }), redirect: 'manual', signal: AbortSignal.timeout(30000) });
  noRedirect(r);
  const d = await r.json().catch(() => ({}));
  if (!r.ok || !d.token) throw new ApiError(r.status, `login failed: ${d.error || `HTTP ${r.status}`}`);
  token = d.token;
}
async function api(method, p, body, retried = false) {
  if (method === 'DELETE') throw new Error('DELETE is never used by this script');
  if (!ALLOWED_PATHS.some((a) => p === a || p.startsWith(`${a}/`) || p.startsWith(`${a}?`))) throw new Error(`Path not allowed: ${p}`);
  const r = await fetch(`${BASE}/api/admin${p}`, { method, headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` }, body: body === undefined ? undefined : JSON.stringify(body), redirect: 'manual', signal: AbortSignal.timeout(30000) });
  noRedirect(r);
  if (r.status === 401 && !retried) { await login(); return api(method, p, body, true); }
  const text = await r.text(); let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = { error: text.slice(0, 200) }; }
  if (!r.ok) throw new ApiError(r.status, (data && data.error) || `HTTP ${r.status}`);
  return data;
}
const asList = (r, ...names) => (Array.isArray(r) ? r : names.map((n) => r && r[n]).find(Array.isArray) || []);
const asOne = (r, ...names) => (r && r.id ? r : names.map((n) => r && r[n]).find((x) => x && x.id) || null);
const errText = (e) => (e instanceof ApiError ? `${e.message} (HTTP ${e.status})` : e.message);

// ---------- main flow ----------
async function main() {
  const args = parseArgs(process.argv.slice(2));
  const parsed = SOURCES.map(parseFile);
  const problems = parsed.flatMap((p) => p.problems);
  let items = buildItems(parsed);
  if (args.epics) {
    const unknown = args.epics.filter((c) => !items.some((e) => e.code === c));
    if (unknown.length) die(`Unknown epic code(s): ${unknown.join(', ')}`);
    items = items.filter((e) => args.epics.includes(e.code));
  }
  if (args.mode === 'parse') { printStructure(items, problems); process.exit(problems.length || checkLimits(items).length ? 2 : 0); }
  if (problems.length) die(`Parse problems, nothing sent:\n  ${problems.join('\n  ')}`, 2);
  const over = checkLimits(items);
  if (over.length) die(`Text over the server limits, nothing sent (not truncating):\n  ${over.join('\n  ')}`, 2);

  const env = loadEnv();
  const missing = ['NINTH_BASE_URL', 'NINTH_USER', 'NINTH_PASSWORD'].filter((k) => !env[k]);
  if (missing.length) die(`Missing in .env: ${missing.join(', ')}`);
  if (!args.projectName) die('Pass --project-name "<name>" (and --project-key KEY if the project must be created).');
  if (args.projectName.length > LIMITS.projectName) die('Project name is over 200 chars.');
  if (args.projectKey && !/^[A-Z][A-Z0-9]{1,5}$/.test(args.projectKey)) die('Project key must be 2-6 chars, A-Z0-9, starting with a letter.');
  BASE = env.NINTH_BASE_URL.replace(/\/+$/, '');
  creds = { user: env.NINTH_USER, password: env.NINTH_PASSWORD };
  const dry = args.mode === 'dry-run';
  console.log(`${dry ? 'DRY RUN (login and GETs only; no writes)' : 'PUSH'} -> ${BASE}  project "${args.projectName}"`);
  await login();
  const state = loadState(BASE, args.projectName);
  const sum = { epics: { created: 0, updated: 0, skipped: 0, failed: 0 }, tasks: { created: 0, updated: 0, skipped: 0, failed: 0 } };
  const failures = []; const keys = [];
  const save = () => { if (!dry) saveState(state); };
  const vlog = (s) => { if (args.verbose || !dry) console.log(s); };

  // Project: match by name, else create.
  const projects = asList(await api('GET', '/projects'), 'projects', 'items');
  let project = projects.find((p) => String(p.name).trim().toLowerCase() === args.projectName.trim().toLowerCase());
  if (project) console.log(`Project found: ${project.name} [${project.key}] id=${project.id}`);
  else if (dry) { console.log(`Project "${args.projectName}" does not exist: would create it${args.projectKey ? ` with key ${args.projectKey}` : ' (server picks the key)'}`); project = { id: null, key: args.projectKey || '(new)' }; }
  else {
    const body = { name: args.projectName }; if (args.projectKey) body.key = args.projectKey;
    project = asOne(await api('POST', '/projects', body), 'project');
    if (!project) die('Project created but the response had no id; stopping so nothing is duplicated.');
    console.log(`Project created: ${project.name} [${project.key}] id=${project.id}`);
  }
  state.project = { id: project.id, key: project.key }; save();
  const serverIdeas = project.id ? asList(await api('GET', `/project-ideas?project=${project.id}`), 'ideas', 'items') : [];

  for (const e of items) {
    const es = (state.epics[e.heading] ||= { file: e.file, tasks: {} });
    console.log(`\n${e.heading}`);
    let idea = serverIdeas.find((i) => i.id === es.ideaId) || serverIdeas.find((i) => (i.aiDraft && i.aiDraft.title === e.heading) || String(i.rawText || '').split('\n')[0].trim() === e.heading);
    const draftHash = sha(e.aiDraft); const rawHash = sha(e.rawText);
    try {
      if (!idea) {
        console.log(`  ${dry ? 'would create' : 'creating'} epic`);
        if (!dry) {
          idea = asOne(await api('POST', '/project-ideas', { rawText: e.rawText, projectId: project.id }), 'idea');
          if (!idea) throw new Error('create returned no id; stopping so nothing is duplicated');
          es.ideaId = idea.id; es.rawHash = rawHash; save();
          await api('PUT', `/project-ideas/${idea.id}`, { aiDraft: e.aiDraft });
          es.draftHash = draftHash; save();
        } else idea = { id: null };
        sum.epics.created++;
      } else {
        es.ideaId = idea.id;
        const textDiff = idea.rawText !== undefined ? idea.rawText !== e.rawText : es.rawHash !== rawHash;
        const draftDiff = idea.aiDraft ? sha(idea.aiDraft) !== draftHash && es.draftHash !== draftHash : es.draftHash !== draftHash;
        if (textDiff || draftDiff) {
          console.log(`  ${dry ? 'would update' : 'updating'} epic`);
          if (!dry) { await api('PUT', `/project-ideas/${idea.id}`, { rawText: e.rawText, aiDraft: e.aiDraft }); es.rawHash = rawHash; es.draftHash = draftHash; save(); }
          sum.epics.updated++;
        } else { console.log('  epic up to date'); sum.epics.skipped++; if (!dry) { es.rawHash = rawHash; es.draftHash = draftHash; save(); } }
      }
    } catch (err) {
      console.log(`  FAILED epic: ${errText(err)}`); sum.epics.failed++; failures.push(`${e.code}: ${errText(err)}`);
      if (!idea || !idea.id) { console.log('  skipping its tasks'); sum.tasks.skipped += e.tasks.length; continue; }
    }

    // Tasks
    let existing = idea && idea.id ? asList(await api('GET', `/project-tasks?idea=${idea.id}`), 'tasks', 'items') : [];
    const find = (id) => existing.find((t) => t.title === `${id}` || String(t.title).startsWith(`${id}:`));
    const toBulk = []; const toPost = [];
    for (const t of e.tasks) {
      const ts = (es.tasks[t.id] ||= {});
      const hit = (ts.taskId && existing.find((x) => x.id === ts.taskId)) || find(t.id);
      if (!hit) { (t.status === 'todo' && (!t.priority || t.priority === 'normal') ? toBulk : toPost).push(t); continue; }
      ts.taskId = hit.id; ts.key = hit.key;
      const patch = {};
      if (hit.title !== t.title) patch.title = t.title;
      if (hit.notes !== undefined && (hit.notes || '') !== t.notes) patch.notes = t.notes;
      if (hit.status !== t.status) patch.status = t.status;
      if (t.priority && hit.priority !== t.priority) patch.priority = t.priority;
      if (t.blockedNote && hit.status === 'blocked' && (hit.blockedNote || '') !== t.blockedNote) patch.blockedNote = t.blockedNote;
      if (patch.status === 'blocked' && t.blockedNote) patch.blockedNote = t.blockedNote;
      if (!Object.keys(patch).length) { vlog(`  = ${t.id} ${hit.key || ''} up to date`); sum.tasks.skipped++; continue; }
      vlog(`  ~ ${t.id} ${hit.key || ''} ${dry ? 'would update' : 'updating'}: ${Object.keys(patch).join(', ')}`);
      if (dry) { sum.tasks.updated++; continue; }
      try { await api('PUT', `/project-tasks/${hit.id}`, patch); sum.tasks.updated++; keys.push(`${t.id} -> ${hit.key} (updated)`); save(); }
      catch (err) { console.log(`  FAILED ${t.id}: ${errText(err)}`); sum.tasks.failed++; failures.push(`${t.id}: ${errText(err)}`); }
    }
    if (dry) {
      toBulk.concat(toPost).forEach((t) => vlog(`  + ${t.id} would create (${t.status})`));
      sum.tasks.created += toBulk.length + toPost.length;
    } else {
      // Plain todo tasks go through the bulk endpoint, 20 at a time; ids are read back by listing the idea's tasks.
      for (let i = 0; i < toBulk.length; i += 20) {
        const batch = toBulk.slice(i, i + 20);
        try {
          await api('POST', `/project-ideas/${idea.id}/tasks/bulk`, { tasks: batch.map((t) => ({ title: t.title, notes: t.notes })) });
          existing = asList(await api('GET', `/project-tasks?idea=${idea.id}`), 'tasks', 'items');
          for (const t of batch) {
            const hit = find(t.id);
            if (!hit) throw new Error(`bulk created tasks but ${t.id} was not found afterwards; stopping so nothing is duplicated`);
            es.tasks[t.id] = { taskId: hit.id, key: hit.key }; keys.push(`${t.id} -> ${hit.key} (created)`); sum.tasks.created++;
          }
          save();
        } catch (err) {
          console.log(`  FAILED bulk batch starting ${batch[0].id}: ${errText(err)}`); sum.tasks.failed += batch.length; failures.push(`${batch[0].id}..${batch[batch.length - 1].id}: ${errText(err)}`);
        }
      }
      for (const t of toPost) {
        try {
          const made = asOne(await api('POST', '/project-tasks', { ideaId: idea.id, title: t.title, notes: t.notes, ...(t.priority && { priority: t.priority }) }), 'task');
          if (!made) throw new Error('create returned no id; stopping so nothing is duplicated');
          es.tasks[t.id] = { taskId: made.id, key: made.key }; save();
          const put = { status: t.status }; if (t.blockedNote) put.blockedNote = t.blockedNote;
          await api('PUT', `/project-tasks/${made.id}`, put);
          keys.push(`${t.id} -> ${made.key} (created)`); sum.tasks.created++;
          vlog(`  + ${t.id} ${made.key} created (${t.status})`);
        } catch (err) { console.log(`  FAILED ${t.id}: ${errText(err)}`); sum.tasks.failed++; failures.push(`${t.id}: ${errText(err)}`); }
      }
    }
    const done = e.tasks.length;
    console.log(`  tasks: ${done} in md`);
  }

  console.log(`\n=== ${dry ? 'Dry run' : 'Push'} summary, project ${project.key} ===`);
  for (const k of ['epics', 'tasks']) console.log(`${k}: created ${sum[k].created}, updated ${sum[k].updated}, skipped ${sum[k].skipped}, failed ${sum[k].failed}`);
  if (keys.length) console.log(`\nTask keys:\n  ${keys.join('\n  ')}`);
  if (failures.length) { console.log(`\nFailures:\n  ${failures.join('\n  ')}`); process.exit(3); }
}

main().catch((e) => { console.error(`Stopped: ${errText(e)}`); process.exit(1); });
