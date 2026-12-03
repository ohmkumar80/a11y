import AxeBuilder from "@axe-core/playwright";
import { expect, mockApi, test } from "./fixtures";
import { PROJECT_ID, mockProjects } from "./project-mocks";
import { FINDING, FINDING2, SCAN_ID, mockFixApi, mockScanApi, FIX_READY } from "./scan-mocks";

const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"];
async function audit(page: import("@playwright/test").Page, what: string) {
  const r = await new AxeBuilder({ page }).withTags(TAGS).exclude("[data-live-announcer]").analyze();
  expect(r.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.map((n) => n.target.join(" ")).join(" | ")})`), what).toEqual([]);
}

const OTHER_ID = "77777777-aaaa-4bbb-8ccc-777777777777";
const PAGES = [
  { id: "p1", url: "https://example.com/", status: "OK", error_detail: null, title: "Home", screenshot: null },
  { id: "p2", url: "https://example.com/accessibility", status: "OK", error_detail: null, title: "Accessibility", screenshot: null },
];
const ON_P2 = { ...FINDING2, id: "f2", page: { id: "p2", url: "https://example.com/accessibility" } };
const audits = (extra: object[] = []) => ({ total: 2 + extra.length, scans: [
  { id: SCAN_ID, url: "https://example.com/", mode: "pages", max_pages: 2, standards: ["WCAG_2_2_AA"], status: "SUCCEEDED", error_code: null, error_detail: null, pages_scanned: 2, findings_count: 12, failures: 2, to_review: 10, best_practice: 0, created_at: "2026-11-27T01:00:00Z", started_at: null, finished_at: null, project_id: PROJECT_ID },
  { id: OTHER_ID, url: "https://example.com/", mode: "pages", max_pages: 5, standards: ["WCAG_2_2_AA"], status: "SUCCEEDED", error_code: null, error_detail: null, pages_scanned: 5, findings_count: 30, failures: 7, to_review: 20, best_practice: 3, created_at: "2026-11-20T01:00:00Z", started_at: null, finished_at: null, project_id: PROJECT_ID },
  ...extra,
] });

/** An audit of two chosen pages in a project, with one problem on each page. The calls the page makes to the findings list are recorded. */
async function setup(page: import("@playwright/test").Page) {
  await mockApi(page, "COMPANY_ADMIN");
  await mockProjects(page, "COMPANY_ADMIN");
  await mockScanApi(page);
  await mockFixApi(page, FIX_READY);
  const asked: string[] = [];
  const detail = (r: import("@playwright/test").Route) => r.fulfill({ json: {
    id: SCAN_ID, url: "https://example.com/", mode: "pages", max_pages: 2, standards: ["WCAG_2_2_AA"], status: "SUCCEEDED", error_code: null, error_detail: null, pages_scanned: 2, findings_count: 12,
    created_at: "2026-11-27T01:00:00Z", started_at: null, finished_at: null, project_id: PROJECT_ID, engine_versions: { axe: "4.14.1" }, rules_version: "2026-11-27.1", attempts: 1, pages: PAGES,
    by_kind: { violation: { critical: 1, serious: 1 } }, selected: null, parent_scan_id: null, credits_charged: 2,
    summary: { standard: "WCAG_2_2_AA", label: "WCAG 2.2 Level AA", legal_status: "reference", citation: null, notes: null, automated_coverage: { tested: 30, total: 55 }, failed: ["1.1.1"], needs_review: [], no_issues_found: [], not_tested: [], review_status: "draft", disclaimer: "Automated tests cover only part of WCAG." },
  } });
  await page.route(`**/api/scans/${SCAN_ID}`, detail);
  await page.route(`**/api/scans/${SCAN_ID}?*`, detail);
  await page.route(`**/api/scans/${SCAN_ID}/findings?*`, (r) => {
    const q = new URL(r.request().url()).searchParams;
    asked.push(q.get("page_id") ?? "all");
    const all = [FINDING, ON_P2].filter((f) => !q.get("page_id") || f.page.id === q.get("page_id"));
    return r.fulfill({ json: { total: all.length, findings: all } });
  });
  await page.route("**/api/projects/*/audits?*", (r) => r.fulfill({ json: audits() }));
  // The other audit, opened when the person switches to it.
  await page.route(new RegExp(`/api/scans/${OTHER_ID}(\\?.*)?$`), (r) => r.fulfill({ status: 404, json: { detail: "Not part of this test." } }));
  await page.route(`**/api/scans/${OTHER_ID}/**`, (r) => r.fulfill({ status: 404, json: { detail: "Not part of this test." } }));
  return asked;
}

for (const scheme of ["light", "dark"] as const) {
  test(`scan results: each finding names its page and can be filtered by page (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    const asked = await setup(page);
    await page.goto(`/workspace/scan?id=${SCAN_ID}`);
    const table = page.getByRole("table", { name: "Findings" });
    await expect(table.getByRole("columnheader", { name: "Page" })).toBeVisible();
    await expect(table.getByRole("row", { name: /Images need a text alternative.*\//  })).toBeVisible();
    await expect(table.getByRole("row", { name: /Buttons need a name.*\/accessibility/ })).toBeVisible();
    await audit(page, "results with a page column");

    await page.getByRole("button", { name: /All pages Page/ }).click();
    await page.getByRole("option", { name: "/accessibility" }).click();
    await expect(table.getByRole("row", { name: /Buttons need a name/ })).toBeVisible();
    await expect(table.getByRole("row", { name: /Images need a text alternative/ })).toHaveCount(0);
    expect(asked.at(-1)).toBe("p2");
    // The workbench link keeps the page that was chosen.
    await expect(page.getByRole("link", { name: "Open the Fix Workbench" })).toHaveAttribute("href", new RegExp(`id=${SCAN_ID}&page=p2`));
  });

  test(`fix workbench: says which project and audit it is for, and can switch audit or page (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    const asked = await setup(page);
    await page.goto(`/workspace/scan/workbench?id=${SCAN_ID}`);
    await expect(page.getByRole("link", { name: "Main site" })).toBeVisible();
    await expect(page.getByText("2 chosen pages, started 27 November 2026.")).toBeVisible();
    await expect(page.getByRole("button", { name: /Audit$/ })).toBeVisible();
    await audit(page, "workbench with its project and audit");

    await page.getByRole("button", { name: /All pages Page/ }).click();
    await page.getByRole("option", { name: "/accessibility" }).click();
    await expect(page.getByText("1 problem.")).toBeVisible();
    expect(asked.at(-1)).toBe("p2");
    await expect(page.getByRole("button", { name: /Buttons need a name/ })).toBeVisible();

    // Switching the audit opens the workbench for that audit.
    await page.getByRole("button", { name: /Audit$/ }).click();
    await page.getByRole("option", { name: /20 November 2026/ }).click();
    await expect(page).toHaveURL(new RegExp(`workbench\\?id=${OTHER_ID}`));
  });
}

test("a project's audits list links each finished audit to its workbench", async ({ page }) => {
  await setup(page);
  await page.goto(`/workspace/projects/view?id=${PROJECT_ID}&tab=audits`);
  const link = page.getByRole("link", { name: /Fix Workbench for the audit started 27 November 2026/ });
  await expect(link).toHaveAttribute("href", `/workspace/scan/workbench?id=${SCAN_ID}`);
});

test("fix workbench: switch to another project and open its latest audit", async ({ page }) => {
  await setup(page);
  const proj = (id: string, name: string, last: string) => ({
    id, name, slug: name.toLowerCase().replace(/\W+/g, "-"), type: "website", url: "https://example.com", host: "example.com", standards: ["WCAG_2_2_AA"], crawl_settings: {}, product_info: {}, branding: {},
    has_logo: false, visibility: "organisation", archived: false, archived_at: null, created_at: "2026-11-20T00:00:00Z", updated_at: "2026-11-27T00:00:00Z", role: "manager", member_count: 0, audit_count: 2,
    health: { attention: "critical", last_audit_id: last, last_audit_at: "2026-11-27T01:00:00Z", pages_audited: 5, issues: { critical: 1, serious: 1, moderate: 0, minor: 0, total: 2 } },
  });
  await page.route("**/api/projects?*", (r) => r.fulfill({ json: { can_create: true, projects: [proj(PROJECT_ID, "Main site", SCAN_ID), proj("aaaaaaaa-aaaa-4bbb-8ccc-aaaaaaaaaaaa", "Orjur", OTHER_ID)] } }));
  await page.goto(`/workspace/scan/workbench?id=${SCAN_ID}`);
  await page.getByRole("button", { name: /Main site Project/ }).click();
  await page.getByRole("option", { name: "Orjur" }).click();
  await expect(page).toHaveURL(new RegExp(`workbench\\?id=${OTHER_ID}`));
});
