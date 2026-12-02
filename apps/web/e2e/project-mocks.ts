import type { Page } from "@playwright/test";
import type { Role } from "./fixtures";
import { vpatBody } from "./report-mocks";

export const PROJECT_ID = "44444444-aaaa-4bbb-8ccc-444444444444";
export const PARTNER_ID = "55555555-aaaa-4bbb-8ccc-555555555555";
export const PAGES_SCAN_ID = "88888888-aaaa-4bbb-8ccc-888888888888";
export const NEW_AUDIT_ID = "99999999-aaaa-4bbb-8ccc-999999999999";
export const PROJECT_VPAT_ID = "abababab-aaaa-4bbb-8ccc-abababababab";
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
  } }));
  await page.route("**/api/projects/*/audits?*", (r) => r.fulfill({ json: { total: 2, scans: [
    { id: "11111111-aaaa-4bbb-8ccc-111111111111", url: "https://example.com/", mode: "single", max_pages: 1, standards: ["WCAG_2_2_AA"], status: "SUCCEEDED", error_code: null, error_detail: null, pages_scanned: 1, findings_count: 539, failures: 37, to_review: 494, best_practice: 8, created_at: "2026-11-27T01:00:00Z", started_at: null, finished_at: null, project_id: PROJECT_ID },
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
  return { calls, projects, pageMock, auditMock, reportMock };
}
