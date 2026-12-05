import type { Page } from "@playwright/test";
import type { Role } from "./fixtures";
import { vpatBody } from "./report-mocks";

export const PROJECT_ID = "44444444-aaaa-4bbb-8ccc-444444444444";
export const PARTNER_ID = "55555555-aaaa-4bbb-8ccc-555555555555";
export const PAGES_SCAN_ID = "88888888-aaaa-4bbb-8ccc-888888888888";
export const NEW_AUDIT_ID = "99999999-aaaa-4bbb-8ccc-999999999999";
export const PROJECT_VPAT_ID = "abababab-aaaa-4bbb-8ccc-abababababab";
export const ISSUE_ID = "cdcdcdcd-aaaa-4bbb-8ccc-cdcdcdcdcdcd";
export const ISSUE2_ID = "dededede-aaaa-4bbb-8ccc-dededededede";
export const DOCS_ID = "efefefef-aaaa-4bbb-8ccc-efefefefefef";
export const OLD_ID = "66666666-aaaa-4bbb-8ccc-666666666666";

const none = { attention: "none_yet", last_audit_id: null, last_audit_at: null, pages_audited: null, issues: { critical: 0, serious: 0, moderate: 0, minor: 0, total: 0 } };
const health = { attention: "critical", last_audit_id: "11111111-aaaa-4bbb-8ccc-111111111111", last_audit_at: "2026-11-27T01:00:00Z", pages_audited: 12, issues: { critical: 2, serious: 5, moderate: 1, minor: 0, total: 8 } };
const base = (id: string, name: string, over: object = {}) => ({
  id, name, slug: name.toLowerCase().replace(/\W+/g, "-"), type: "website", url: "https://example.com", host: "example.com", standards: ["WCAG_2_2_AA"],
  crawl_settings: { max_depth: 3, exclude: ["/admin/*"], politeness_delay_ms: 250 }, product_info: { name: "Example", version: "2.1" }, branding: {},
  has_logo: false, visibility: "organisation", archived: false, archived_at: null, created_at: "2026-11-20T00:00:00Z", updated_at: "2026-11-27T00:00:00Z",
  role: "manager", member_count: 0, audit_count: 2, health, ...over,
});


const BASE = "https://example.com";
interface PageFixture {
  id: string; url: string; title: string | null; section: string; template_key: string | null; state: string; excluded: boolean;
  excluded_by: string | null; removed_at: string | null; [k: string]: unknown;
}
const row = (id: string, path: string, title: string | null, over: object = {}): PageFixture => ({
  id, url: BASE + path, canonical_url: null, title, section: path.split("/")[1] ?? "", template_key: "t1", http_status: 200, error_code: null, error_detail: null,
  redirect_to: null, depth: 1, source: "link", state: "ok", excluded: false, excluded_by: null, first_seen: "2026-11-20T00:00:00Z", last_seen: "2026-11-27T00:00:00Z",
  removed_at: null, last_audited_at: null, last_issues: null, ...over,
});
export const PAGE_ROWS = [
  row("pg1", "/", "Home", { depth: 0, template_key: "t0", last_audited_at: "2026-11-27T01:00:00Z", last_issues: 8 }),
  row("pg2", "/about", "About us", { template_key: "t2" }),
  row("pg3", "/blog/one", "First post"),
  row("pg4", "/blog/two", "Second post"),
  row("pg5", "/old", null, { state: "redirect", http_status: 301, redirect_to: BASE + "/about", template_key: null }),
  row("pg6", "/missing", null, { state: "error", http_status: 404, error_code: "http_404", error_detail: "The site answered with HTTP 404.", template_key: null }),
  row("pg7", "/private/x", null, { state: "blocked", http_status: null, error_code: "robots", template_key: null }),
  row("pg8", "/extra", null, { state: "unchecked", http_status: null, source: "manual", template_key: null }),
];
const RUN = { id: "r1", status: "SUCCEEDED", max_pages: 50, max_depth: 3, verified: false, pages_found: 8, pages_new: 2, pages_removed: 1, pages_changed: 1, capped: false, sources: { link: 6, sitemap: 2 }, error_code: null, error_detail: null, created_at: "2026-11-27T01:00:00Z", started_at: "2026-11-27T01:00:00Z", finished_at: "2026-11-27T01:02:00Z" };
const DIFF = { new: [BASE + "/blog/two", BASE + "/extra"], removed: [BASE + "/gone"], changed: [{ url: BASE + "/about", what: ["title"] }], skipped_for_plan_cap: 0, sitemaps_read: 1, robots_blocked: 1, excluded_by_patterns: 0 };

/** Pages and discovery for a project: a stateful fake. */
export async function mockPages(page: Page, role: string) {
  const canRun = role === "COMPANY_ADMIN";
  const calls: string[] = [];
  const rows = PAGE_ROWS.map((r) => ({ ...r }));
  let phase: "idle" | "running" | "done" = "idle";
  let polls = 0;
  await page.route("**/api/projects/*/pages?*", (r) => {
    const q = new URL(r.request().url()).searchParams;
    calls.push("list " + q.toString());
    let list = rows.filter((x) => x.removed_at === null);
    const state = q.get("state");
    if (state && state !== "new") list = rows.filter((x) => x.state === state || (state === "excluded" && x.excluded));
    if (q.get("q")) list = list.filter((x) => (x.url + (x.title ?? "")).toLowerCase().includes(q.get("q")!.toLowerCase()));
    if (q.get("section") !== null) list = list.filter((x) => x.section === (q.get("section") === "(home)" ? "" : q.get("section")));
    if (q.get("template")) list = list.filter((x) => x.template_key === q.get("template"));
    const counts = { all: rows.length, ok: 0, redirect: 0, error: 0, blocked: 0, excluded: 0, removed: 0, unchecked: 0 } as Record<string, number>;
    for (const x of rows) counts[x.excluded ? "excluded" : x.state] = (counts[x.excluded ? "excluded" : x.state] ?? 0) + 1;
    return r.fulfill({ json: {
      total: list.length, pages: list, counts,
      sections: [{ section: "blog", pages: 2 }, { section: "", pages: 1 }, { section: "about", pages: 1 }],
      templates: [{ key: "t1", pages: 2, sample_url: BASE + "/blog/one", sample_title: "First post", sections: 1 }, { key: "t0", pages: 1, sample_url: BASE + "/", sample_title: "Home", sections: 1 }],
    } });
  });
  await page.route("**/api/projects/*/pages", (r) => {
    if (r.request().method() !== "POST") return r.fallback();
    const b = r.request().postDataJSON() as { urls: string[] };
    calls.push("add " + b.urls.join(","));
    const bad = b.urls.filter((u) => !u.startsWith(BASE));
    return r.fulfill({ json: { added: b.urls.length - bad.length, already_in_list: 0, rejected: bad.map((u) => ({ url: u, reason: "That address is not on example.com." })), rejected_count: bad.length, note: null } });
  });
  await page.route("**/api/projects/*/pages/import", (r) => { calls.push("import"); return r.fulfill({ json: { added: 2, already_in_list: 1, rejected: [], rejected_count: 0, note: null } }); });
  await page.route(/\/api\/projects\/[0-9a-f-]{36}\/pages\/pg\d$/, (r) => {
    const id = r.request().url().split("/").pop()!;
    const b = r.request().postDataJSON() as { excluded: boolean };
    const x = rows.find((y) => y.id === id)!;
    x.excluded = b.excluded; x.excluded_by = b.excluded ? "manual" : null; x.state = b.excluded ? "excluded" : "ok";
    calls.push(`exclude ${id} ${b.excluded}`);
    return r.fulfill({ json: { id, excluded: b.excluded } });
  });
  await page.route("**/api/projects/*/discovery", (r) => {
    if (r.request().method() === "POST") {
      if (!canRun) return r.fulfill({ status: 403, json: { detail: "You do not have the role this needs in this project." } });
      calls.push("find"); phase = "running"; polls = 0;
      return r.fulfill({ status: 202, json: { id: "r2", status: "QUEUED", max_pages: 50, verified: false } });
    }
    if (phase === "running") { polls += 1; if (polls > 1) phase = "done"; }
    const active = phase === "running" ? { ...RUN, id: "r2", status: "RUNNING", pages_found: 30, finished_at: null } : null;
    return r.fulfill({ json: { verified: false, active, last: { ...RUN, diff: DIFF }, history: [RUN] } });
  });
  return { calls, rows };
}


const AUDIT_PLAN = (ids: string[], over: object = {}) => ({
  pages: ids.length, credits: ids.length, max_per_audit: 100, can_start: true, note: "One credit is used for each page that is audited. A credit for a page that could not be audited is returned.",
  standards: ["WCAG_2_2_AA"], balance: { unlimited: false, limit: 100, used: 60, left: 40, left_after: 40 - ids.length }, skipped: [], skipped_count: 0, problems: [],
  page_list: ids.map((id) => ({ id, url: BASE + "/" + id, title: id })), ...over,
});
const SELECTED = [
  { url: BASE + "/", page_id: "a", state: "done", error_code: null, error_detail: null },
  { url: BASE + "/about", page_id: "b", state: "done", error_code: null, error_detail: null },
  { url: BASE + "/blog/one", page_id: null, state: "failed", error_code: "timeout", error_detail: "The page took too long to load." },
  { url: BASE + "/blog/two", page_id: null, state: "waiting", error_code: null, error_detail: null },
];
const pagesScan = (status: string, selected: object[]) => ({
  id: PAGES_SCAN_ID, url: BASE + "/", mode: "pages", max_pages: 4, standards: ["WCAG_2_2_AA"], status, error_code: null, error_detail: null,
  pages_scanned: 2, findings_count: 3, created_at: "2026-11-27T01:00:00Z", started_at: null, finished_at: null, project_id: PROJECT_ID,
  engine_versions: { axe: "4.14.1" }, rules_version: "2026-11-27.1", attempts: 1, pages: [], selected, parent_scan_id: null,
  credits_charged: status === "SUCCEEDED" ? 2 : null,
  by_kind: { violation: { critical: 1, serious: 1 } },
  summary: { standard: "WCAG_2_2_AA", label: "WCAG 2.2 Level AA", legal_status: "reference", citation: null, notes: null, automated_coverage: { tested: 30, total: 55 }, failed: ["1.1.1"], needs_review: [], no_issues_found: [], not_tested: [], review_status: "draft", disclaimer: "Automated tests cover only part of WCAG. This is not a statement of conformance." },
});

/** Choosing pages and auditing them: a fake of the select, preview and start calls, and of one audit of chosen pages. */
export async function mockAudits(page: Page) {
  const calls: string[] = [];
  let mode: "running" | "done" = "done";
  await page.route("**/api/projects/*/pages/select?*", (r) => {
    const q = new URL(r.request().url()).searchParams;
    calls.push("select " + q.toString());
    const one = q.get("one_per_template") === "true";
    const ids = one ? ["pg1", "pg2", "pg3"] : ["pg1", "pg2", "pg3", "pg4", "pg8"];
    return r.fulfill({ json: { ids, count: ids.length, matching: ids.length, not_auditable: one ? 0 : 3, without_known_template: one ? 1 : 0, max_per_audit: 100, over_audit_limit: false } });
  });
  await page.route("**/api/projects/*/audits/preview", (r) => {
    const b = r.request().postDataJSON() as { page_ids: string[] };
    calls.push("preview " + b.page_ids.length);
    const tooMany = b.page_ids.length > 50;
    return r.fulfill({ json: AUDIT_PLAN(b.page_ids, tooMany ? { can_start: false, problems: [{ code: "not_enough_credits", detail: `This needs ${b.page_ids.length} credits and you have 40 left this month.` }] } : b.page_ids.length === 2 ? { skipped_count: 1, skipped: [{ id: "x", url: BASE + "/old", reason: "It redirects. Audit the page it leads to." }] } : {}) });
  });
  await page.route("**/api/projects/*/audits", (r) => {
    if (r.request().method() !== "POST") return r.fallback();
    const b = r.request().postDataJSON() as { page_ids: string[] };
    calls.push("start " + b.page_ids.length);
    return r.fulfill({ status: 202, json: { id: NEW_AUDIT_ID, status: "QUEUED", pages: b.page_ids.length, credits_reserved: b.page_ids.length } });
  });
  await page.route(new RegExp(`/api/scans/${PAGES_SCAN_ID}$`), (r) => r.fulfill({ json: mode === "running" ? pagesScan("RUNNING", SELECTED) : pagesScan("SUCCEEDED", SELECTED.map((x) => (x.state === "waiting" ? { ...x, state: "not_reached", error_detail: "The audit ended before this page was reached." } : x))) }));
  await page.route(new RegExp(`/api/scans/${PAGES_SCAN_ID}\\?`), (r) => r.fulfill({ json: pagesScan("SUCCEEDED", SELECTED.map((x) => (x.state === "waiting" ? { ...x, state: "not_reached", error_detail: "The audit ended before this page was reached." } : x))) }));
  const fresh = () => ({ ...pagesScan("RUNNING", SELECTED.map((x) => ({ ...x, state: "waiting", error_code: null, error_detail: null }))), id: NEW_AUDIT_ID, credits_charged: null });
  await page.route(new RegExp(`/api/scans/${NEW_AUDIT_ID}(\\?.*)?$`), (r) => r.fulfill({ json: fresh() }));
  await page.route(`**/api/scans/${NEW_AUDIT_ID}/findings?*`, (r) => r.fulfill({ json: { total: 0, findings: [] } }));
  await page.route(`**/api/scans/${PAGES_SCAN_ID}/reports`, (r) => r.fulfill({ json: [] }));
  await page.route(`**/api/scans/${PAGES_SCAN_ID}/findings?*`, (r) => r.fulfill({ json: { total: 0, findings: [] } }));
  await page.route(`**/api/scans/${PAGES_SCAN_ID}/failed-pages`, (r) => r.fulfill({ json: { ...AUDIT_PLAN(["a", "b"]), pages: 2, credits: 2, page_list: [{ url: BASE + "/blog/one", title: null }, { url: BASE + "/blog/two", title: null }] } }));
  await page.route(`**/api/scans/${PAGES_SCAN_ID}/rerun`, (r) => { calls.push("rerun"); return r.fulfill({ status: 202, json: { id: NEW_AUDIT_ID, status: "QUEUED", pages: 2, credits_reserved: 2 } }); });
  return { calls, setMode: (m: "running" | "done") => { mode = m; } };
}


const projectReport = (id: string, kind: string, status: string, over: object = {}) => ({
  id, scan_id: null, project_id: PROJECT_ID, kind, standard: "WCAG_2_2_AA", status, error_code: null, error_detail: null, size_bytes: 120_000,
  template_version: "project_report@v1+abc12345", validation: status === "READY" ? { gate: "veraPDF PDF/UA-1", passed: true } : {},
  created_at: "2026-11-27T01:00:00Z", finished_at: null, vpat_id: null,
  scope: { mode: "latest", days: 30, results: 12, audits: 3, pages_found: 40, first_at: "2026-11-01T00:00:00Z", last_at: "2026-11-26T00:00:00Z", stale: 2 }, ...over,
});

/** Project reports and the project VPAT: a stateful fake. */
export async function mockProjectReports(page: Page, role: string) {
  const calls: string[] = [];
  const admin = role === "COMPANY_ADMIN";
  const reports = [projectReport("pr1", "project_pdf", "READY"), projectReport("pr2", "project_docx", "RUNNING", { validation: {} })];
  const projectVpat = () => ({ ...vpatBody("DRAFT"), id: PROJECT_VPAT_ID, scan_id: null, project_id: PROJECT_ID, evidence: { pages: 12, audits: 3 } });
  await page.route("**/api/projects/*/reports/preview", (r) => {
    const b = r.request().postDataJSON() as { mode: string; days?: number; page_ids?: string[] };
    calls.push(`preview ${b.mode}`);
    if (b.mode === "pages" && !(b.page_ids ?? []).length) return r.fulfill({ status: 422, json: { detail: "Choose pages on the Pages tab first.", code: "no_pages_chosen" } });
    if (b.mode === "audit") return r.fulfill({ json: { mode: "audit", days: null, pages_found: 40, results: 4, audits: 1, first_at: "2026-11-27T01:00:00Z", last_at: "2026-11-27T01:05:00Z", stale: 0 } });
    return r.fulfill({ json: { mode: b.mode, days: b.days ?? 30, pages_found: 40, results: b.mode === "pages" ? (b.page_ids ?? []).length : 12, audits: 3, first_at: "2026-11-01T00:00:00Z", last_at: "2026-11-26T00:00:00Z", stale: 2 } });
  });
  await page.route(/\/api\/projects\/[0-9a-f-]{36}\/reports$/, (r) => {
    if (r.request().method() === "POST") {
      const b = r.request().postDataJSON() as { kind: string; standard: string; scope: { mode: string } };
      calls.push(`create ${b.kind} ${b.scope.mode}`);
      reports.unshift(projectReport(`pr${reports.length + 1}`, b.kind, "QUEUED", { validation: {} }));
      return r.fulfill({ status: 202, json: { id: "pr-new", status: "QUEUED", reused: false } });
    }
    return r.fulfill({ json: reports });
  });
  await page.route("**/api/reports/pr1/download", (r) => { calls.push("download"); return r.fulfill({ status: 200, body: "%PDF-1.7 fake", headers: { "content-type": "application/pdf", "content-disposition": 'attachment; filename="a11y-project-example.com-2026-11-27.pdf"' } }); });
  await page.route("**/api/projects/*/vpats", (r) => r.fulfill(admin ? { json: [{ id: PROJECT_VPAT_ID, standard: "WCAG_2_2_AA", edition: "WCAG", status: "DRAFT", updated_at: "2026-11-27T10:00:00Z", pages: 12, audits: 3 }] } : { status: 403, json: { detail: "Administrator access required" } }));
  await page.route("**/api/projects/*/vpat", (r) => {
    const b = r.request().postDataJSON() as { rebuild?: boolean };
    calls.push(b.rebuild ? "vpat rebuild" : "vpat open");
    return r.fulfill({ status: 201, json: { id: PROJECT_VPAT_ID, pages: 12, audits: 3 } });
  });
  await page.route(`**/api/vpats/${PROJECT_VPAT_ID}`, (r) => r.fulfill({ json: projectVpat() }));
  await page.route(`**/api/vpats/${PROJECT_VPAT_ID}/export`, (r) => r.fulfill({ status: 202, json: { id: "r-new", status: "QUEUED", reused: false } }));
  return { calls };
}


/** Issues of a project: a stateful fake of list, detail, status, assignment and comments. */
export async function mockIssues(page: Page, role: string) {
  const calls: string[] = [];
  interface MockIssue {
    id: string; rule: string; title: string; criteria: string[]; severity: string; status: string; status_note: string | null;
    assignee: { id: string; email: string } | null; first_seen_at: string; last_seen_at: string; fixed_at: string | null;
    pages_now: number; pages_ever: number; first_audit_id: string; last_audit_id: string;
  }
  const mkIssue = (id: string, over: Partial<MockIssue> = {}): MockIssue => ({
    id, rule: "image-alt", title: "Images need a text alternative", criteria: ["WCAG 1.1.1"], severity: "critical", status: "open", status_note: null, assignee: null,
    first_seen_at: "2026-11-10T00:00:00Z", last_seen_at: "2026-11-26T00:00:00Z", fixed_at: null, pages_now: 12, pages_ever: 14, first_audit_id: "a0", last_audit_id: "a1", ...over,
  });
  const issues = [
    mkIssue(ISSUE_ID),
    mkIssue(ISSUE2_ID, { rule: "button-name", title: "Buttons need a name", severity: "serious", pages_now: 3, pages_ever: 3, assignee: { id: "33333333-3333-4333-8333-333333333333", email: "member@example.com" } }),
    mkIssue("fixed1", { rule: "html-has-lang", title: "The page language is missing", severity: "serious", status: "fixed", pages_now: 0, pages_ever: 2, fixed_at: "2026-11-26T00:00:00Z" }),
  ];
  const events: Record<string, Array<Record<string, unknown>>> = {
    [ISSUE_ID]: [
      { id: "e3", kind: "comment", actor: "member@example.com", audit_id: null, detail: { body: "Looking at the logo first." }, at: "2026-11-27T09:00:00Z" },
      { id: "e1", kind: "detected", actor: null, audit_id: "a0", detail: { pages: 12 }, at: "2026-11-10T01:00:00Z" },
    ],
  };
  const detail = (i: MockIssue) => ({
    ...i,
    pages: [{ url: BASE + "/", found: true, first_seen_at: i.first_seen_at, last_seen_at: i.last_seen_at }, { url: BASE + "/about", found: true, first_seen_at: i.first_seen_at, last_seen_at: i.last_seen_at }, { url: BASE + "/old", found: false, first_seen_at: i.first_seen_at, last_seen_at: i.last_seen_at }],
    events: events[i.id] ?? [{ id: "e0", kind: "detected", actor: null, audit_id: "a0", detail: { pages: i.pages_ever }, at: "2026-11-10T01:00:00Z" }],
    example: { html: '<img src="logo.png">', css: "img.logo", message: "Element does not have an alt attribute", url: BASE + "/", scan_id: "11111111-aaaa-4bbb-8ccc-111111111111", finding_id: "f1" },
    fix: i.id === ISSUE_ID ? { id: "fx1", fixed_html: '<img src="logo.png" alt="Example logo">', original_html: '<img src="logo.png">', explanation: "Added a short description.", made_at: "2026-11-20T00:00:00Z", scan_id: "11111111-aaaa-4bbb-8ccc-111111111111", finding_id: "f1", reused: false } : null,
    guidance: { summary: "Every image that carries information needs a short text description.", steps: ["Decide whether the image carries information.", "Write what it conveys in a short phrase."], draft: true },
  });
  await page.route("**/api/projects/*/issues?*", (r) => {
    const q = new URL(r.request().url()).searchParams;
    calls.push("list " + q.toString());
    let list = issues;
    const st = q.get("status");
    if (st === "active") list = list.filter((x) => x.status === "open");
    else if (st && st !== "all") list = list.filter((x) => x.status === st);
    if (q.get("severity")) list = list.filter((x) => x.severity === q.get("severity"));
    if (q.get("assignee") === "none") list = list.filter((x) => !x.assignee);
    if (q.get("q")) list = list.filter((x) => x.title.toLowerCase().includes(q.get("q")!.toLowerCase()));
    const n = (s: string) => issues.filter((x) => x.status === s).length;
    return r.fulfill({ json: { total: list.length, issues: list, counts: { open: n("open"), fixed: n("fixed"), ignored: 0, accepted_risk: 0, all: issues.length, mine: 1 }, last_audit: { detected: 1, resolved: 1, reopened: 0 } } });
  });
  await page.route("**/api/projects/*/assignees", (r) => r.fulfill({ json: { people: [{ id: "11111111-1111-4111-8111-111111111111", email: "company_admin@example.com" }, { id: "33333333-3333-4333-8333-333333333333", email: "member@example.com" }] } }));
  await page.route(/\/api\/projects\/[0-9a-f-]{36}\/issues\/[0-9a-z-]+$/, (r) => {
    const id = r.request().url().split("/").pop()!;
    const i = issues.find((x) => x.id === id);
    if (!i) return r.fulfill({ status: 404, json: { detail: "We could not find that issue." } });
    if (r.request().method() === "PATCH") {
      const b = r.request().postDataJSON() as { status?: string; note?: string; assignee_id?: string | null };
      if ((b.status === "ignored" || b.status === "accepted_risk") && (b.note ?? "").trim().length < 5) return r.fulfill({ status: 422, json: { detail: "Say why, in a few words. The reason is kept with the issue.", field: "note", code: "reason_required" } });
      calls.push("patch " + JSON.stringify(b));
      if (b.status) { i.status = b.status; i.status_note = b.note ?? null; (events[id] ??= []).unshift({ id: "s" + calls.length, kind: "status", actor: "company_admin@example.com", audit_id: null, detail: { from: "open", to: b.status, note: b.note ?? "" }, at: "2026-11-28T10:00:00Z" }); }
      if ("assignee_id" in b) { i.assignee = b.assignee_id ? { id: b.assignee_id, email: "member@example.com" } : null; (events[id] ??= []).unshift({ id: "a" + calls.length, kind: "assigned", actor: "company_admin@example.com", audit_id: null, detail: { to: i.assignee?.email ?? null }, at: "2026-11-28T10:01:00Z" }); }
    }
    return r.fulfill({ json: detail(i) });
  });
  await page.route(/\/api\/projects\/[0-9a-f-]{36}\/issues\/[0-9a-z-]+\/comments$/, (r) => {
    const id = r.request().url().split("/").slice(-2, -1)[0]!;
    const b = r.request().postDataJSON() as { body: string };
    calls.push("comment " + b.body);
    (events[id] ??= []).unshift({ id: "c" + calls.length, kind: "comment", actor: role === "COMPANY_ADMIN" ? "company_admin@example.com" : "standard_user@example.com", audit_id: null, detail: { body: b.body }, at: "2026-11-28T11:00:00Z" });
    return r.fulfill({ status: 201, json: { ok: true } });
  });
  return { calls, issues };
}


export const SHARE_TOKEN = "a11yshare_22222222222242228222222222222222_0123456789abcdefghijklmnopqrstuvwxyzABCDEF";

/** Share links: creating and withdrawing them, and what the public page shows. */
export async function mockShare(page: Page) {
  const calls: string[] = [];
  const links = [{ id: "l1", label: "Acme auditors", state: "active", created_at: "2026-11-20T00:00:00Z", expires_at: "2026-12-20T00:00:00Z", last_used_at: "2026-11-25T00:00:00Z", use_count: 3, created_by: "company_admin@example.com" }];
  await page.route(/\/api\/projects\/[0-9a-f-]{36}\/share-links$/, (r) => {
    if (r.request().method() === "POST") {
      const b = r.request().postDataJSON() as { label: string; days: number };
      calls.push(`create ${b.label} ${b.days}`);
      links.unshift({ id: "l" + (links.length + 1), label: b.label, state: "active", created_at: "2026-11-28T00:00:00Z", expires_at: "2026-12-28T00:00:00Z", last_used_at: null as unknown as string, use_count: 0, created_by: "company_admin@example.com" });
      return r.fulfill({ status: 201, json: { id: "lnew", token: SHARE_TOKEN, path: `/share#${SHARE_TOKEN}`, expires_at: "2026-12-28T00:00:00Z", notice: "Copy the link now. It cannot be shown again; if you lose it, withdraw it and make a new one." } });
    }
    return r.fulfill({ json: { max_days: 90, max_active: 10, links } });
  });
  await page.route(/\/api\/projects\/[0-9a-f-]{36}\/share-links\/[0-9a-z]+$/, (r) => {
    const id = r.request().url().split("/").pop()!;
    calls.push("withdraw " + id);
    const l = links.find((x) => x.id === id);
    if (l) l.state = "revoked";
    return r.fulfill({ status: 204, body: "" });
  });
  await page.route("**/api/share/*", (r) => {
    if (r.request().url().includes("invalid")) return r.fulfill({ status: 404, json: { detail: "This link is not valid, has expired or was withdrawn." } });
    return r.fulfill({ json: {
      project: { name: "Main site", url: "https://example.com", archived: false, organisation: "Acme Ltd" },
      link: { label: "Acme auditors", expires_at: "2026-12-20T00:00:00Z" },
      last_audit: { finished_at: "2026-11-27T01:00:00Z", pages: 12 },
      issue_counts: { open: 2, fixed: 1, ignored: 0, accepted_risk: 1, open_by_severity: { critical: 1, serious: 1, moderate: 0, minor: 0 } },
      issues: [
        { title: "Images need a text alternative", rule: "image-alt", criteria: ["WCAG 1.1.1"], severity: "critical", status: "open", pages_now: 12, first_seen_at: "2026-11-10T00:00:00Z", last_seen_at: "2026-11-26T00:00:00Z" },
        { title: "Buttons need a name", rule: "button-name", criteria: ["WCAG 4.1.2"], severity: "serious", status: "accepted_risk", pages_now: 3, first_seen_at: "2026-11-10T00:00:00Z", last_seen_at: "2026-11-26T00:00:00Z" },
      ],
      reports: [{ id: "pr1", kind: "project_pdf", standard: "WCAG_2_2_AA", created_at: "2026-11-27T01:00:00Z", size_bytes: 120000, pages: 12 }],
      screen_reader: {
        label: "automated screen reader simulation", pages_read: 11, pages_failed: 1, pages_cut_short: 0, problems: 3,
        note: "Made by a virtual screen reader that follows the page's accessibility information, with an AI check on the doubtful items. It is not a test with NVDA, JAWS, VoiceOver or TalkBack. Only problems that were confirmed are listed.",
        by_kind: [
          { title: "A control or image is spoken with no name", severity: "serious", criteria: ["WCAG 4.1.2"], places: 2, pages: 7, page_urls: ["https://example.com/", "https://example.com/shop"], pages_more: 5 },
          { title: "The spoken order differs from the visual order", severity: "moderate", criteria: ["WCAG 1.3.2", "WCAG 2.4.3"], places: 1, pages: 1, page_urls: ["https://example.com/checkout"], pages_more: 0 },
        ],
      },
      disclaimer: "Automated tests cover only part of WCAG. This is not a statement of conformance.",
    } });
  });
  await page.route("**/api/share/*/reports/*", (r) => { calls.push("share download"); return r.fulfill({ status: 200, body: "%PDF-1.7 fake", headers: { "content-type": "application/pdf", "content-disposition": 'attachment; filename="a11y-example.com-2026-11-27.pdf"' } }); });
  return { calls, links };
}


/** The test-account login of a project (ADR 0036): a stateful fake. It never sends a username or password back, like the real thing. */
export async function mockLogin(page: Page, start: "none" | "working" | "paused" = "none") {
  const calls: string[] = [];
  const bodies: Array<Record<string, unknown>> = [];
  let polls = 0;
  const base = { login_url: "https://example.com/login", username_hint: "qa•••@example.com", username_selector: null, password_selector: null, submit_selector: null, success_selector: null, screenshots: false, enabled: true, consecutive_failures: 0, testing: false, usable: true, paused: false, last_test_at: null, last_test_ok: null, last_test_code: null, last_test_detail: null, last_landed_path: null, last_used_at: null, message: null };
  let login: Record<string, unknown> | null = start === "none" ? null
    : start === "working" ? { ...base, status: "WORKING", last_test_ok: true, last_test_at: "2026-12-03T09:00:00Z", last_landed_path: "/account" }
    : { ...base, status: "FAILING", consecutive_failures: 3, usable: false, paused: true, last_test_ok: false, last_test_code: "login_rejected", last_test_at: "2026-12-03T09:00:00Z", message: "The site did not accept the username and password, or the page still looks like a sign-in page afterwards." };
  await page.route(/\/api\/projects\/[0-9a-f-]{36}\/login$/, (r) => {
    const m = r.request().method();
    if (m === "PUT") {
      const b = r.request().postDataJSON() as Record<string, unknown>;
      bodies.push(b); calls.push("save");
      if (b.current_password !== "correct horse battery") return r.fulfill({ status: 422, json: { detail: "That password is not right.", field: "current_password" } });
      login = { ...base, ...(login ?? {}), login_url: b.login_url, screenshots: b.screenshots, enabled: b.enabled, status: "UNTESTED", last_test_ok: null, message: null };
      return r.fulfill({ json: { login } });
    }
    if (m === "PATCH") { calls.push("switch"); login = { ...login!, enabled: (r.request().postDataJSON() as { enabled: boolean }).enabled }; return r.fulfill({ json: { login } }); }
    if (login && login.testing && ++polls >= 2) login = { ...login, testing: false, status: "WORKING", last_test_ok: true, last_test_at: "2026-12-04T09:00:00Z", last_landed_path: "/account" };
    return r.fulfill({ json: { login, site: "example.com", domain_verified: true, lock_after: 3 } });
  });
  await page.route(/\/api\/projects\/[0-9a-f-]{36}\/login\/test$/, (r) => { calls.push("test"); polls = 0; login = { ...login!, testing: true }; return r.fulfill({ status: 202, json: { testing: true, site: "example.com" } }); });
  await page.route(/\/api\/projects\/[0-9a-f-]{36}\/login\/remove$/, (r) => {
    const b = r.request().postDataJSON() as { current_password: string };
    if (b.current_password !== "correct horse battery") return r.fulfill({ status: 422, json: { detail: "That password is not right.", field: "current_password" } });
    calls.push("remove"); login = null; return r.fulfill({ json: { removed: true } });
  });
  return { calls, bodies };
}


/** Scheduled audits: a stateful fake of the list, create, switch, remove and run-now calls. */
export async function mockSchedules(page: Page, role: string) {
  const calls: string[] = [];
  const schedules: Array<Record<string, unknown>> = [
    { id: "s1", name: "Key pages every week", frequency: "weekly", pages: 5, enabled: true, created_by: "company_admin@example.com", next_run_at: "2026-12-04T03:00:00Z", last_run_at: "2026-11-27T03:00:00Z", last_error: null, runs: 4, standards: ["WCAG_2_2_AA"],
      last_audit: { id: "11111111-aaaa-4bbb-8ccc-111111111111", status: "SUCCEEDED", finished_at: "2026-11-27T03:05:00Z", pages_audited: 5, pages_chosen: 5 }, changes: { new: 2, no_longer_found: 3, found_again: 1 } },
    { id: "s2", name: "Pricing monthly", frequency: "monthly", pages: 2, enabled: true, created_by: "member@example.com", next_run_at: "2026-12-15T03:00:00Z", last_run_at: "2026-11-15T03:00:00Z", last_error: "It needs 2 credits and you have 0 left this month.", runs: 1, standards: ["WCAG_2_2_AA"], last_audit: null, changes: null },
  ];
  await page.route(/\/api\/projects\/[0-9a-f-]{36}\/schedules$/, (r) => {
    if (r.request().method() === "POST") {
      const b = r.request().postDataJSON() as { name: string; frequency: string; page_ids: string[]; first_run_at?: string };
      calls.push(`create ${b.name} ${b.frequency} ${b.page_ids.length}${b.first_run_at ? " " + b.first_run_at : ""}`);
      schedules.push({ id: "s" + (schedules.length + 1), name: b.name, frequency: b.frequency, pages: b.page_ids.length, enabled: true, created_by: "company_admin@example.com", next_run_at: "2026-12-03T04:00:00Z", last_run_at: null, last_error: null, runs: 0, standards: ["WCAG_2_2_AA"], last_audit: null, changes: null });
      return r.fulfill({ status: 201, json: { id: "snew", pages: b.page_ids.length, pages_left_out: 0, next_run_at: "2026-12-03T04:00:00Z" } });
    }
    return r.fulfill({ json: { schedules } });
  });
  await page.route(/\/api\/projects\/[0-9a-f-]{36}\/schedules\/[0-9a-z]+(\/run)?$/, (r) => {
    const parts = r.request().url().split("/");
    const run = parts[parts.length - 1] === "run";
    const id = run ? parts[parts.length - 2]! : parts[parts.length - 1]!;
    const sch = schedules.find((x) => x.id === id);
    if (run) { calls.push("run " + id); return r.fulfill({ status: 202, json: { id: "scan-x", status: "QUEUED" } }); }
    if (r.request().method() === "DELETE") { calls.push("delete " + id); schedules.splice(schedules.indexOf(sch!), 1); return r.fulfill({ status: 204, body: "" }); }
    const b = r.request().postDataJSON() as { enabled?: boolean };
    calls.push(`patch ${id} ${JSON.stringify(b)}`);
    if (sch && b.enabled !== undefined) sch.enabled = b.enabled;
    return r.fulfill({ json: { schedules } });
  });
  return { calls, schedules, role };
}


const DOC = (id: string, filename: string, status: string, audited: boolean) => ({
  id, filename, kind: "pdf", size_bytes: 2_411_724, status, reject_detail: null, page_count: status === "CLEAN" ? 12 : null,
  created_at: "2026-11-28T08:00:00Z", expires_at: "2026-12-28T08:00:00Z", ready: status === "CLEAN", derived_from: null, latest_review: null,
  latest_audit: audited ? { id: "a1", document_id: id, standard: "PDF_UA_1", status: "SUCCEEDED", pages: 12, error_code: null, error_detail: null, created_at: "2026-11-28T09:00:00Z", finished_at: "2026-11-28T09:00:20Z",
    summary: { standard: "PDF/UA-1", verdict: "problems_found", findings: 3, by_severity: { critical: 1, serious: 1, moderate: 1, minor: 0 }, needs_a_person: 1, rules_passed: 90, rules_failed: 3, caveat: "Automated checks find only part of what makes a PDF accessible.", facts: { pages: 12 } } } : null,
});

/** A project for documents: its page, its documents and an upload. */
export async function mockDocumentsProject(page: Page, role: string) {
  const calls: string[] = [];
  const admin = role === "COMPANY_ADMIN";
  const project = {
    id: DOCS_ID, name: "Policies", slug: "policies", type: "documents", url: null, host: null, standards: ["WCAG_2_2_AA"], crawl_settings: {}, product_info: {}, branding: {},
    has_logo: false, visibility: "organisation", archived: false, archived_at: null, created_at: "2026-11-20T00:00:00Z", updated_at: "2026-11-27T00:00:00Z",
    role: admin ? "manager" : "viewer", member_count: 0, audit_count: 0, document_count: 2, health: { attention: "none_yet", last_audit_id: null, last_audit_at: null, pages_audited: null, issues: { critical: 0, serious: 0, moderate: 0, minor: 0, total: 0 } },
  };
  const docs = [DOC("d1", "handbook.pdf", "CLEAN", true), DOC("d2", "policy.pdf", "CLEAN", false)];
  await page.route(new RegExp(`/api/projects/${DOCS_ID}$`), (r) => r.fulfill({ json: project }));
  await page.route(new RegExp(`/api/projects/${DOCS_ID}/documents(\\?.*)?$`), (r) => {
    if (r.request().method() === "POST") {
      const name = new URL(r.request().url()).searchParams.get("filename") ?? "x.pdf";
      calls.push("upload " + name);
      docs.push(DOC("d" + (docs.length + 1), name, "UPLOADED", false));
      return r.fulfill({ status: 202, json: DOC("dnew", name, "UPLOADED", false) });
    }
    return r.fulfill({ json: { type: "documents", documents: docs, counts: { total: docs.length, ready: docs.filter((d) => d.ready).length, audited: docs.filter((d) => d.latest_audit).length, rejected: 0 } } });
  });
  await page.route("**/api/projects", (r) => {
    if (r.request().method() !== "POST") return r.fallback();
    const b = r.request().postDataJSON() as { type?: string; url?: string };
    calls.push(`create ${b.type} ${b.url ?? "no-url"}`);
    if (b.type === "documents") return r.fulfill({ status: 201, json: { id: DOCS_ID, slug: "policies" } });
    return r.fallback();
  });
  return { calls };
}

/** A stateful fake of /projects. The signed-in role decides what the list says you can do. */
export async function mockProjects(page: Page, role: Exclude<Role, "ANON" | "SUPER_ADMIN" | "REVIEWER"> | string = "COMPANY_ADMIN") {
  const admin = role === "COMPANY_ADMIN";
  const mine = (r: string) => (admin ? "manager" : r);
  const projects = [
    base(PROJECT_ID, "Main site", { role: mine("viewer") }),
    base(PARTNER_ID, "Partner portal", { visibility: "members", member_count: 2, audit_count: 0, health: none, role: mine("contributor"), url: "https://partners.example.com", host: "partners.example.com" }),
    base(OLD_ID, "Old blog", { archived: true, archived_at: "2026-11-25T00:00:00Z", role: mine("viewer"), url: "https://blog.example.com", host: "blog.example.com" }),
  ];
  const calls: string[] = [];
  const members = [{ user_id: "33333333-3333-4333-8333-333333333333", email: "member@example.com", role: "contributor" }];
  const people = [{ user_id: "11111111-1111-4111-8111-111111111111", email: "company_admin@example.com", admin: true }, { user_id: "33333333-3333-4333-8333-333333333333", email: "member@example.com", admin: false }, { user_id: "77777777-3333-4333-8333-333333333333", email: "colleague@example.com", admin: false }];
  let domainVerified = false;

  await page.route("**/api/projects?*", (r) => {
    const a = new URL(r.request().url()).searchParams.get("archived");
    const list = projects.filter((p) => (a === "all" ? true : a === "yes" ? p.archived : !p.archived));
    return r.fulfill({ json: { can_create: admin, projects: list } });
  });
  await page.route("**/api/projects", (r) => {
    if (r.request().method() !== "POST") return r.fallback();
    const b = r.request().postDataJSON() as { name: string; url: string };
    if (!/^https?:\/\//.test(b.url)) return r.fulfill({ status: 422, json: { detail: "Only http and https addresses can be scanned.", field: "url", code: "invalid_scheme" } });
    calls.push(`create ${b.name}`);
    return r.fulfill({ status: 201, json: { id: PROJECT_ID, slug: "x" } });
  });
  await page.route(/\/api\/projects\/[0-9a-f-]{36}$/, (r) => {
    const id = r.request().url().split("/").pop()!;
    const p = projects.find((x) => x.id === id) ?? projects[0]!;
    if (r.request().method() === "PATCH") { calls.push("patch"); Object.assign(p, r.request().postDataJSON(), { updated_at: new Date().toISOString() }); }
    return r.fulfill({ json: p });
  });
  await page.route("**/api/projects/*/overview", (r) => r.fulfill({ json: {
    role: "manager", health, disclaimer: "Automated tests cover only part of WCAG. This is not a statement of conformance.",
    trend: [{ audit_id: "a0", finished_at: "2026-11-20T01:00:00Z", pages: 10, violations: 12 }, { audit_id: "a1", finished_at: "2026-11-27T01:00:00Z", pages: 12, violations: 8 }],
    top_issues: [{ cluster_key: "k1", rule: "image-alt", title: "Images need a text alternative", occurrences: 40, pages: 12, severity: "critical" }, { cluster_key: "k2", rule: "button-name", title: "Buttons need a name", occurrences: 6, pages: 3, severity: "serious" }],
    next_step: { code: "verify_domain", text: "Confirm that you own example.com. After that, larger crawls of this site are allowed." },
    screen_reader: {
      audit_id: "11111111-aaaa-4bbb-8ccc-111111111111", label: "automated screen reader simulation", pages_read: 11, pages_failed: 1, pages_cut_short: 0,
      counts: { problems: 3, to_review: 2, dismissed: 1 },
      by_kind: [
        { title: "A control or image is spoken with no name", severity: "serious", criteria: ["WCAG 4.1.2"], places: 2, pages: 7 },
        { title: "The spoken order differs from the visual order", severity: "moderate", criteria: ["WCAG 1.3.2", "WCAG 2.4.3"], places: 1, pages: 1 },
      ],
    },
  } }));
  await page.route("**/api/projects/*/audits?*", (r) => r.fulfill({ json: { total: 2, scans: [
    { id: "11111111-aaaa-4bbb-8ccc-111111111111", url: "https://example.com/", mode: "single", max_pages: 1, standards: ["WCAG_2_2_AA"], status: "SUCCEEDED", error_code: null, error_detail: null, pages_scanned: 1, findings_count: 539, failures: 37, to_review: 494, best_practice: 8, screen_reader: { problems: 3, to_review: 2, pages_failed: 1 }, created_at: "2026-11-27T01:00:00Z", started_at: null, finished_at: null, project_id: PROJECT_ID },
    { id: "22222222-aaaa-4bbb-8ccc-222222222222", url: "https://example.com/pricing", mode: "single", max_pages: 1, standards: ["WCAG_2_2_AA"], status: "RUNNING", error_code: null, error_detail: null, pages_scanned: 0, findings_count: 0, failures: 0, to_review: 0, best_practice: 0, created_at: "2026-11-28T01:00:00Z", started_at: null, finished_at: null, project_id: PROJECT_ID },
  ] } }));
  await page.route("**/api/projects/*/members", (r) => {
    if (r.request().method() === "PUT") {
      calls.push("members");
      const b = r.request().postDataJSON() as { members: Array<{ user_id: string; role: string }> };
      members.splice(0, members.length, ...b.members.map((m) => ({ ...m, email: people.find((p) => p.user_id === m.user_id)!.email })));
    }
    return r.fulfill({ json: { visibility: "organisation", members, people: admin ? people : [] } });
  });
  await page.route("**/api/projects/*/domain", (r) => r.fulfill({ json: domainVerified
    ? { host: "example.com", registered: true, verified: true, method: "file", can_verify: admin, domain_id: admin ? "d1" : null }
    : { host: "example.com", registered: true, verified: false, can_verify: admin, domain_id: admin ? "d1" : null,
        instructions: { file: { url: "https://example.com/.well-known/a11y-verification.txt", content: "a11y-token" }, meta: { tag: '<meta name="a11y-verification" content="a11y-token">' } } } }));
  await page.route("**/api/domains/*/verify", (r) => { domainVerified = true; calls.push("verify"); return r.fulfill({ json: { id: "d1", verified: true } }); });
  await page.route("**/api/projects/*/activity*", (r) => r.fulfill({ json: { events: [
    { id: "e2", action: "project.members", actor: "company_admin@example.com", detail: {}, at: "2026-11-27T10:00:00Z" },
    { id: "e1", action: "project.create", actor: "company_admin@example.com", detail: {}, at: "2026-11-20T09:00:00Z" },
  ] } }));
  await page.route("**/api/projects/*/archive", (r) => { calls.push("archive"); projects[0]!.archived = true; return r.fulfill({ json: projects[0] }); });
  await page.route("**/api/projects/*/restore", (r) => { calls.push("restore"); projects[0]!.archived = false; return r.fulfill({ json: projects[0] }); });
  await page.route("**/api/projects/*/logo", (r) => { calls.push(`logo ${r.request().method()}`); return r.fulfill({ status: 204, body: "" }); });
  // "Save to project" after a quick check.
  await page.route(/\/api\/scans\/[0-9a-f-]{36}$/, (r) => {
    if (r.request().method() !== "PATCH") return r.fallback();
    calls.push(`save ${(r.request().postDataJSON() as { project_id: string }).project_id}`);
    return r.fulfill({ json: { id: "x", project_id: PARTNER_ID } });
  });
  const pageMock = await mockPages(page, role);
  const auditMock = await mockAudits(page);
  const reportMock = await mockProjectReports(page, role);
  const issueMock = await mockIssues(page, role);
  const shareMock = await mockShare(page);
  const scheduleMock = await mockSchedules(page, role);
  const docsMock = await mockDocumentsProject(page, role);
  const loginMock = await mockLogin(page);
  return { calls, projects, pageMock, auditMock, reportMock, issueMock, shareMock, scheduleMock, docsMock, loginMock };
}
