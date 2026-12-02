import type { Page } from "@playwright/test";
import type { Role } from "./fixtures";

export const PROJECT_ID = "44444444-aaaa-4bbb-8ccc-444444444444";
export const PARTNER_ID = "55555555-aaaa-4bbb-8ccc-555555555555";
export const OLD_ID = "66666666-aaaa-4bbb-8ccc-666666666666";

const none = { attention: "none_yet", last_audit_id: null, last_audit_at: null, pages_audited: null, issues: { critical: 0, serious: 0, moderate: 0, minor: 0, total: 0 } };
const health = { attention: "critical", last_audit_id: "11111111-aaaa-4bbb-8ccc-111111111111", last_audit_at: "2026-11-27T01:00:00Z", pages_audited: 12, issues: { critical: 2, serious: 5, moderate: 1, minor: 0, total: 8 } };
const base = (id: string, name: string, over: object = {}) => ({
  id, name, slug: name.toLowerCase().replace(/\W+/g, "-"), type: "website", url: "https://example.com", host: "example.com", standards: ["WCAG_2_2_AA"],
  crawl_settings: { max_depth: 3, exclude: ["/admin/*"], politeness_delay_ms: 250 }, product_info: { name: "Example", version: "2.1" }, branding: {},
  has_logo: false, visibility: "organisation", archived: false, archived_at: null, created_at: "2026-11-20T00:00:00Z", updated_at: "2026-11-27T00:00:00Z",
  role: "manager", member_count: 0, audit_count: 2, health, ...over,
});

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
    { id: "11111111-aaaa-4bbb-8ccc-111111111111", url: "https://example.com/", mode: "single", max_pages: 1, standards: ["WCAG_2_2_AA"], status: "SUCCEEDED", error_code: null, error_detail: null, pages_scanned: 1, findings_count: 8, created_at: "2026-11-27T01:00:00Z", started_at: null, finished_at: null, project_id: PROJECT_ID },
    { id: "22222222-aaaa-4bbb-8ccc-222222222222", url: "https://example.com/pricing", mode: "single", max_pages: 1, standards: ["WCAG_2_2_AA"], status: "RUNNING", error_code: null, error_detail: null, pages_scanned: 0, findings_count: 0, created_at: "2026-11-28T01:00:00Z", started_at: null, finished_at: null, project_id: PROJECT_ID },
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
  return { calls, projects };
}
