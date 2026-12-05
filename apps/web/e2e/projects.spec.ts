import AxeBuilder from "@axe-core/playwright";
import { expect, mockApi, test } from "./fixtures";
import { DOCS_ID, ISSUE_ID, NEW_AUDIT_ID, PAGES_SCAN_ID, PARTNER_ID, PROJECT_ID, SHARE_TOKEN, mockProjects } from "./project-mocks";
import { SCAN_ID } from "./scan-mocks";

const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"];
async function audit(page: import("@playwright/test").Page, what: string) {
  const r = await new AxeBuilder({ page }).withTags(TAGS).exclude("[data-live-announcer]").analyze();
  expect(r.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.map((n) => n.target.join(" ")).join(" | ")})`), what).toEqual([]);
}

for (const scheme of ["light", "dark"] as const) {
  test(`projects: list with health summary, archived toggle, navigation entry (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "COMPANY_ADMIN");
    await page.goto("/workspace/projects");
    await expect(page.getByRole("heading", { level: 1, name: "Projects" })).toBeVisible();
    await expect(page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Projects" })).toHaveAttribute("aria-current", "page");
    await expect(page.getByRole("heading", { level: 2, name: "Main site" })).toBeVisible();
    await expect(page.getByText("Critical issues found")).toBeVisible();
    await expect(page.getByText("No audit yet")).toBeVisible();
    await expect(page.getByRole("link", { name: "Old blog" })).toHaveCount(0);
    await expect(page.getByRole("status").filter({ hasText: "2 projects." })).toBeVisible();
    await audit(page, "projects list");
    await page.getByText("Show archived projects").click();
    await expect(page.getByRole("link", { name: "Old blog" })).toBeVisible();
    await expect(page.getByRole("status").filter({ hasText: "3 projects." })).toBeVisible();
  });

  test(`projects: a project page with six tabs, overview and audits (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "COMPANY_ADMIN");
    await page.goto(`/workspace/projects/view?id=${PROJECT_ID}`);
    await expect(page.getByRole("heading", { level: 1, name: "Main site" })).toBeVisible();
    const tabs = page.getByRole("tablist", { name: "Project sections" }).getByRole("tab");
    await expect(tabs).toHaveText(["Overview", "Pages", "Audits", "Issues", "Reports", "Settings"]);
    await expect(page.getByText("Images need a text alternative")).toBeVisible();
    await expect(page.getByText("40 times on 12 pages")).toBeVisible();
    await expect(page.getByText(/not a statement of conformance/)).toBeVisible();
    await audit(page, "overview");
    await page.getByRole("tab", { name: "Audits" }).click();
    await expect(page.getByRole("row", { name: /example\.com\/pricing/ })).toBeVisible();
    // Failures and the rest are separate numbers: 37 failures, and 494 + 8 items that are not failures. 539 never appears as one figure.
    const done = page.getByRole("row", { name: /example\.com\/ Done/ });
    await expect(done).toContainText("37");
    await expect(done).toContainText("502");
    await expect(page.getByText("539")).toHaveCount(0);
    await audit(page, "audits");
    for (const [tab, text] of [["Issues", /Each problem on the site is listed once/]] as const) {
      await page.getByRole("tab", { name: tab }).click();
      await expect(page.getByText(text)).toBeVisible();
    }
    await page.goto(`/workspace/projects/view?id=${PROJECT_ID}&tab=settings`);
    await expect(page.getByRole("heading", { level: 2, name: "Site and verification" })).toBeVisible();
  });

  test(`projects: settings, verification, sharing, archive and activity (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "COMPANY_ADMIN");
    const m = await mockProjects(page, "COMPANY_ADMIN");
    await page.goto(`/workspace/projects/view?id=${PROJECT_ID}&tab=settings`);
    await expect(page.getByText("a11y-token").first()).toBeVisible();
    await audit(page, "settings");
    await page.getByRole("button", { name: "Check now" }).click();
    await expect(page.getByText("Verified (file)")).toBeVisible();
    expect(m.calls).toContain("verify");

    await page.getByLabel("Product name").fill("Example Web");
    await page.getByRole("button", { name: "Save settings" }).click();
    await expect(page.getByText("Project settings saved")).toBeVisible();
    expect(m.calls).toContain("patch");

    // Sharing: add a person, change nothing else, save.
    await page.getByRole("button", { name: /Select an item Person/ }).click();
    await page.getByRole("option", { name: "colleague@example.com" }).click();
    await page.getByRole("button", { name: "Add to list" }).click();
    await expect(page.getByRole("status").filter({ hasText: "colleague@example.com added to the list" })).toBeVisible();
    await expect(page.getByRole("row", { name: /colleague@example\.com/ })).toBeVisible();
    await page.getByRole("button", { name: "Save sharing" }).click();
    await expect(page.getByText("Sharing saved")).toBeVisible();
    expect(m.calls).toContain("members");

    await expect(page.getByText("changed who has access")).toBeVisible();
    await page.getByRole("button", { name: "Archive project" }).click();
    const dialog = page.getByRole("dialog", { name: "Archive Main site?" });
    await expect(dialog).toBeVisible();
    await audit(page, "archive dialog");
    await dialog.getByRole("button", { name: "Archive project" }).click();
    expect(m.calls).toContain("archive");
  });

  test(`projects: creating a project needs three fields (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "COMPANY_ADMIN");
    await page.goto("/workspace/projects/new");
    await expect(page.getByRole("heading", { level: 1, name: "New project" })).toBeVisible();
    await expect(page.getByRole("textbox")).toHaveCount(2);
    await audit(page, "new project");
    await page.getByLabel("Project name").fill("Docs site");
    await page.getByLabel("Site address").fill("ftp://example.com");
    await page.getByRole("button", { name: "Create project" }).click();
    await expect(page.getByRole("alert").or(page.getByText(/Only http and https/)).first()).toBeVisible();
    await page.getByLabel("Site address").fill("https://example.com");
    await page.getByRole("button", { name: "Create project" }).click();
    await expect(page).toHaveURL(/\/workspace\/projects\/view\?id=/);
  });
}

test("projects: members cannot create, change settings or archive", async ({ page }) => {
  await mockApi(page, "STANDARD_USER");
  await page.goto("/workspace/projects");
  await expect(page.getByRole("link", { name: "New project" })).toHaveCount(0);
  await expect(page.getByText(/Administrators create projects/)).toBeVisible();
  await page.goto("/workspace/projects/new");
  await expect(page.getByRole("heading", { level: 1, name: "You do not have access" })).toBeVisible();
  await page.goto(`/workspace/projects/view?id=${PROJECT_ID}&tab=settings`);
  await expect(page.getByText(/Only a manager of this project or an administrator can change these/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Archive project" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Save settings" })).toHaveCount(0);
});

test("projects: pages reflow at 320px without sideways scrolling of the page", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 800 });
  await mockApi(page, "COMPANY_ADMIN");
  for (const path of ["/workspace/projects", "/workspace/projects/new", `/workspace/projects/view?id=${PROJECT_ID}`, `/workspace/projects/view?id=${PROJECT_ID}&tab=settings`]) {
    await page.goto(path);
    await page.waitForLoadState("networkidle");
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    const wide = overflow > 0 ? await page.evaluate(() => {
      const clipped = (e: Element) => { for (let a = e.parentElement; a; a = a.parentElement) { const o = getComputedStyle(a).overflowX; if (o === "auto" || o === "scroll" || o === "hidden") return true; } return false; };
      return [...document.querySelectorAll("body *")].filter((e) => e.getBoundingClientRect().right > document.documentElement.clientWidth + 1 && !clipped(e)).slice(0, 6).map((e) => `${e.tagName}.${(e as HTMLElement).className.toString().slice(0, 60)}`);
    }) : [];
    expect(overflow, `${path}: ${wide.join(" | ")}`).toBeLessThanOrEqual(0);
  }
});

test("projects: targets are at least 24px and the tabs work with the keyboard", async ({ page }) => {
  await mockApi(page, "COMPANY_ADMIN");
  await page.goto(`/workspace/projects/view?id=${PROJECT_ID}`);
  await page.getByRole("tab", { name: "Overview" }).focus();
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "Audits" })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("tab", { name: "Audits" })).toBeFocused();
  for (const t of await page.getByRole("tab").all()) {
    const b = await t.boundingBox();
    expect(b!.height).toBeGreaterThanOrEqual(24);
    expect(b!.width).toBeGreaterThanOrEqual(24);
  }
});

test("quick check: Save to project after the results", async ({ page }) => {
  await mockApi(page, "COMPANY_ADMIN");
  const m = await mockProjects(page, "COMPANY_ADMIN");
  await page.goto(`/workspace/scan?id=${SCAN_ID}`);
  await expect(page.getByRole("heading", { level: 2, name: "Save to project" })).toBeVisible();
  await page.getByRole("button", { name: /Select an item Project/ }).click();
  await page.getByRole("option", { name: "Partner portal" }).click();
  await page.getByRole("button", { name: "Save to project" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Saved to Partner portal." })).toBeVisible();
  expect(m.calls).toContain(`save ${PARTNER_ID}`);
});

for (const scheme of ["light", "dark"] as const) {
  test(`pages: list, filters, template groups, find pages, add and exclude (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "COMPANY_ADMIN");
    const m = await mockProjects(page, "COMPANY_ADMIN");
    await page.goto(`/workspace/projects/view?id=${PROJECT_ID}&tab=pages`);
    await expect(page.getByRole("heading", { level: 2, name: "Find pages" })).toBeVisible();
    await expect(page.getByText(/It does not run any accessibility checks and uses no audit credits/)).toBeVisible();
    await expect(page.getByText(/Until you verify that you own example\.com/)).toBeVisible();
    await expect(page.getByText(/2 new, 1 gone from the site, 1 changed/)).toBeVisible();
    await expect(page.getByRole("row", { name: /First post/ })).toBeVisible();
    await expect(page.getByRole("row", { name: /Home.*8 issues/ })).toBeVisible();
    await expect(page.getByRole("row", { name: /Redirects to \/about/ })).toBeVisible();
    await expect(page.getByRole("row", { name: /The site answered with HTTP 404/ })).toBeVisible();
    await expect(page.getByRole("row", { name: /Blocked by robots\.txt/ })).toBeVisible();
    await expect(page.getByRole("status").filter({ hasText: "8 pages." })).toBeVisible();
    await audit(page, "pages tab");

    await page.getByText("What changed since the search before").click();
    await expect(page.getByRole("heading", { level: 3, name: "Gone from the site (1)" })).toBeVisible();
    await audit(page, "pages tab, changes open");

    // Search, a state filter and a template group narrow the list; the count is announced.
    await page.getByLabel("Search", { exact: true }).fill("blog");
    await expect(page.getByRole("status").filter({ hasText: "2 pages match." })).toBeVisible();
    await page.getByRole("button", { name: "Clear filters" }).click();
    await page.getByRole("button", { name: /All pages \(8\) Show/ }).click();
    await page.getByRole("option", { name: /Problems \(1\)/ }).click();
    await expect(page.getByRole("status").filter({ hasText: "1 page match." })).toBeVisible();
    await page.getByRole("button", { name: "Clear filters" }).click();
    await page.getByText(/Template groups \(2\)/).click();
    await page.getByRole("button", { name: /Show pages in group 1/ }).click();
    await expect(page.getByRole("status").filter({ hasText: /Showing the 2 pages of group 1/ })).toBeVisible();
    await audit(page, "pages tab, template groups");
    await page.getByRole("button", { name: "Show all templates" }).click();

    // Exclude by hand, with the page named for a screen reader.
    await page.getByRole("button", { name: "Exclude /about" }).click();
    await expect(page.getByRole("status").filter({ hasText: "/about is now excluded." })).toBeVisible();
    expect(m.pageMock.calls).toContain("exclude pg2 true");

    // Add pages: one is on the site, one is not.
    await page.getByLabel("Web addresses").fill("https://example.com/new\nhttps://other.example.org/x");
    await page.getByRole("button", { name: "Add pages" }).click();
    await expect(page.getByText(/1 added, 1 not added/)).toBeVisible();
    await expect(page.getByText(/That address is not on example\.com/)).toBeVisible();

    // Find pages: waits, announces progress, then reports.
    await page.getByRole("button", { name: "Find pages again" }).click();
    await expect(page.getByText("Looking for pages: 30 found so far.").first()).toBeVisible();
    await expect(page.getByText(/Last search:/)).toBeVisible();
    expect(m.pageMock.calls).toContain("find");
    await audit(page, "pages tab, after a search");
  });
}

test("pages: members who only read see the list and no actions", async ({ page }) => {
  await mockApi(page, "STANDARD_USER");
  await page.goto(`/workspace/projects/view?id=${PROJECT_ID}&tab=pages`);
  await expect(page.getByRole("row", { name: /First post/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /Find pages/ })).toHaveCount(0);
  await expect(page.getByText(/Contributors and managers can look for pages/)).toBeVisible();
  await expect(page.getByRole("button", { name: /^Exclude/ })).toHaveCount(0);
  await expect(page.getByRole("heading", { level: 2, name: "Add pages" })).toHaveCount(0);
});

test("pages: keyboard only, and the tab reflows at 320px", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 800 });
  await mockApi(page, "COMPANY_ADMIN");
  const m = await mockProjects(page, "COMPANY_ADMIN");
  await page.goto(`/workspace/projects/view?id=${PROJECT_ID}&tab=pages`);
  await expect(page.getByRole("row", { name: /First post/ })).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  // An Exclude button can be reached with Tab and pressed with Enter.
  const btn = page.getByRole("button", { name: "Exclude /blog/one" });
  await btn.focus();
  await expect(btn).toBeFocused();
  await page.keyboard.press("Enter");
  await expect.poll(() => m.pageMock.calls.includes("exclude pg3 true")).toBe(true);
  for (const b of await page.getByRole("button", { name: /^(Exclude|Include|Find pages)/ }).all()) {
    const box = await b.boundingBox();
    expect(box!.height).toBeGreaterThanOrEqual(24);
    expect(box!.width).toBeGreaterThanOrEqual(24);
  }
});

// --- slice C: choosing pages and auditing them -------------------------------------------------------------------------------------

/** Click the visible box of a checkbox whose label is only for assistive technology. */
const tick = (page: import("@playwright/test").Page, name: string) => page.locator("label", { has: page.getByRole("checkbox", { name }) }).click();

for (const scheme of ["light", "dark"] as const) {
  test(`audit pages: choose, hear the count, review the cost, start (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "COMPANY_ADMIN");
    const m = await mockProjects(page, "COMPANY_ADMIN");
    await page.goto(`/workspace/projects/view?id=${PROJECT_ID}&tab=pages`);
    await expect(page.getByRole("row", { name: /First post/ })).toBeVisible();
    const count = page.getByRole("status").filter({ hasText: /selected|cleared/ });

    // Pages that cannot be audited cannot be chosen, and say why in their name.
    await expect(page.getByRole("checkbox", { name: /cannot be audited: Redirects to \/about/ })).toBeDisabled();
    await expect(page.getByRole("checkbox", { name: /cannot be audited: The site answered with HTTP 404/ })).toBeDisabled();

    await tick(page, "Select First post");
    await expect(count).toHaveText("1 page selected.");
    await expect(page.getByRole("region", { name: "Chosen pages" })).toContainText("1 page chosen");
    await tick(page, "Select Second post");
    await expect(count).toHaveText("2 pages selected.");
    await tick(page, "Select every page shown that can be audited");
    await expect(count).toContainText("pages on this page of the list selected.");
    await tick(page, "Select every page shown that can be audited");
    await expect(count).toHaveText("0 pages selected.");
    await expect(page.getByRole("region", { name: "Chosen pages" })).toHaveCount(0);

    await page.getByRole("button", { name: "One page per template" }).click();
    await expect(count).toContainText("3 pages selected, one for each layout.");
    await expect(count).toContainText("1 were left out because their layout is not known yet");
    await page.getByRole("button", { name: /^Select all that match/ }).click();
    await expect(count).toContainText("5 pages selected.");
    expect(m.auditMock.calls.some((c) => c.startsWith("select ") && c.includes("one_per_template=true"))).toBe(true);
    await audit(page, "pages tab with a selection");

    await page.getByRole("button", { name: "Review cost and audit" }).click();
    const dialog = page.getByRole("dialog", { name: "Audit the chosen pages" });
    await expect(dialog).toBeVisible();
    await expect(dialog.getByText("Pages to audit")).toBeVisible();
    await expect(dialog.locator("dd").nth(0)).toHaveText("5");
    await expect(dialog.getByText("Credits left this month")).toBeVisible();
    await expect(dialog.getByText("Left after this audit")).toBeVisible();
    await expect(dialog.getByText(/A credit for a page that could not be audited is returned/)).toBeVisible();
    await audit(page, "cost preview");
    await dialog.getByRole("button", { name: "Start audit of 5 pages" }).click();
    await expect(page).toHaveURL(new RegExp(`/workspace/scan\\?id=${NEW_AUDIT_ID}`));
    expect(m.auditMock.calls).toContain("start 5");
  });

  test(`audit pages: a problem in the preview stops the start, and says what to do (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "COMPANY_ADMIN");
    await mockProjects(page, "COMPANY_ADMIN");
    await page.route("**/api/projects/*/audits/preview", (r) => r.fulfill({ json: {
      pages: 5, credits: 5, max_per_audit: 100, can_start: false, note: "One credit is used for each page that is audited. A credit for a page that could not be audited is returned.", standards: ["WCAG_2_2_AA"],
      balance: { unlimited: false, limit: 10, used: 8, left: 2, left_after: 0 }, skipped: [], skipped_count: 0,
      problems: [{ code: "not_enough_credits", detail: "This needs 5 credits and you have 2 left this month." }], page_list: [],
    } }));
    await page.goto(`/workspace/projects/view?id=${PROJECT_ID}&tab=pages`);
    await page.getByRole("button", { name: /^Select all that match/ }).click();
    await page.getByRole("button", { name: "Review cost and audit" }).click();
    const dialog = page.getByRole("dialog", { name: "Audit the chosen pages" });
    await expect(dialog.getByRole("alert")).toContainText("This needs 5 credits and you have 2 left this month.");
    await expect(dialog.getByRole("link", { name: "See your plan" })).toBeVisible();
    await expect(dialog.getByRole("button", { name: /Start audit of/ })).toBeDisabled();
    await audit(page, "cost preview with a problem");
  });

  test(`audit pages: per-page progress, credits and re-running pages without a result (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "COMPANY_ADMIN");
    const m = await mockProjects(page, "COMPANY_ADMIN");
    await page.goto(`/workspace/scan?id=${PAGES_SCAN_ID}`);
    await expect(page.getByText("4 chosen pages")).toBeVisible();
    await expect(page.getByRole("link", { name: "Main site" }).first()).toBeVisible();
    await expect(page.getByRole("heading", { level: 2, name: "Pages in this audit" })).toBeVisible();
    await expect(page.getByText("2 of 4 pages audited, 2 without a result.")).toBeVisible();
    await expect(page.getByRole("row", { name: /blog\/one.*Could not be audited.*took too long/ })).toBeVisible();
    await expect(page.getByRole("row", { name: /blog\/two.*Not reached/ })).toBeVisible();
    await expect(page.getByText(/2 used for the pages that were audited; 2 returned/)).toBeVisible();
    await audit(page, "audit of chosen pages");
    await page.getByRole("button", { name: "Re-run these 2 pages" }).click();
    const dialog = page.getByRole("dialog", { name: "Re-run the pages without a result" });
    await expect(dialog.getByText("Credits needed")).toBeVisible();
    await audit(page, "re-run preview");
    await dialog.getByRole("button", { name: "Start the re-run" }).click();
    await expect(page).toHaveURL(new RegExp(`/workspace/scan\\?id=${NEW_AUDIT_ID}`));
    expect(m.auditMock.calls).toContain("rerun");
  });
}

test("audit pages: a running audit shows how far it got and announces progress", async ({ page }) => {
  await mockApi(page, "COMPANY_ADMIN");
  const m = await mockProjects(page, "COMPANY_ADMIN");
  m.auditMock.setMode("running");
  await page.goto(`/workspace/scan?id=${PAGES_SCAN_ID}`);
  await expect(page.getByRole("progressbar", { name: "Audit progress" })).toHaveAttribute("aria-valuetext", "3 of 4 pages done");
  await expect(page.getByRole("row", { name: /blog\/two.*Waiting/ })).toBeVisible();
  await expect(page.getByRole("status").filter({ hasText: /Scanning: 3 of 4 pages done/ })).toBeVisible();
});

test("audit pages: choosing pages works by keyboard alone, and the action bar never covers the focused row", async ({ page }) => {
  await page.setViewportSize({ width: 800, height: 420 });
  await mockApi(page, "COMPANY_ADMIN");
  await mockProjects(page, "COMPANY_ADMIN");
  await page.goto(`/workspace/projects/view?id=${PROJECT_ID}&tab=pages`);
  const first = page.getByRole("checkbox", { name: "Select Home" });
  await first.focus();
  await page.keyboard.press("Space");
  await expect(page.getByRole("status").filter({ hasText: "1 page selected." })).toBeVisible();
  // Tab through every row: whichever control has focus is never behind the action bar (SC 2.4.11).
  const bar = page.getByRole("region", { name: "Chosen pages" });
  await expect(bar).toBeVisible();
  for (let i = 0; i < 40; i++) {
    await page.keyboard.press("Tab");
    const covered = await page.evaluate(() => {
      const el = document.activeElement as HTMLElement | null;
      const barEl = document.querySelector('[aria-label="Chosen pages"]') as HTMLElement | null;
      if (!el || el === document.body || !barEl || barEl.contains(el)) return null; // focus left the page (the browser's own controls): nothing to cover
      const a = el.getBoundingClientRect();
      const b = barEl.getBoundingClientRect();
      return a.height > 0 && a.bottom > b.top && a.top < b.bottom ? `${el.tagName} "${(el.getAttribute("aria-label") || el.textContent || "").trim().slice(0, 50)}" bottom ${Math.round(a.bottom)} bar top ${Math.round(b.top)}` : null;
    });
    expect(covered, `step ${i}`).toBeNull();
  }
});

test("audit pages: viewers see no checkboxes or audit actions", async ({ page }) => {
  await mockApi(page, "STANDARD_USER");
  await page.goto(`/workspace/projects/view?id=${PROJECT_ID}&tab=pages`);
  await expect(page.getByRole("row", { name: /First post/ })).toBeVisible();
  await expect(page.getByRole("checkbox")).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Select all that match|One page per template/ })).toHaveCount(0);
});

// --- slice D: one report for an audit, and one VPAT for the project --------------------------------------------------------------------
for (const scheme of ["light", "dark"] as const) {
  test(`reports: choose what to cover, see it before creating, create and download (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "COMPANY_ADMIN");
    const m = await mockProjects(page, "COMPANY_ADMIN");
    await page.goto(`/workspace/projects/view?id=${PROJECT_ID}&tab=reports`);
    await expect(page.getByRole("heading", { level: 2, name: "Create a report" })).toBeVisible();
    await expect(page.getByText(/never claims that a site conforms/)).toBeVisible();
    // The scope is described before anything is created: pages, audits, dates and stale results.
    const note = page.getByRole("status").filter({ hasText: /This report would cover/ });
    await expect(note).toContainText("12 pages from 3 audits");
    await expect(note).toContainText("2 results are older than 30 days and will be marked as stale");
    await expect(note).toContainText("The project lists 40 pages; the others are not covered");
    await audit(page, "reports tab");
    await page.getByLabel("Mark results older than this as stale").fill("7");
    await expect.poll(() => m.reportMock.calls.filter((c) => c === "preview latest").length).toBeGreaterThan(1);
    await page.getByRole("button", { name: /Create Project report \(PDF\)/ }).click();
    await expect(page.getByText("Report requested")).toBeVisible();
    expect(m.reportMock.calls).toContain("create project_pdf latest");
    await expect(page.getByRole("row", { name: /Project report \(PDF\).*12 pages, audited .* 2 stale.*Passed \(veraPDF PDF\/UA-1\)/ })).toBeVisible();
    await page.getByRole("button", { name: /Download Project report \(PDF\)/ }).first().click();
    await expect.poll(() => m.reportMock.calls.includes("download")).toBe(true);
    await audit(page, "reports tab with reports");
  });

  test(`reports: one audit, and the pages chosen on the Pages tab (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "COMPANY_ADMIN");
    const m = await mockProjects(page, "COMPANY_ADMIN");
    await page.goto(`/workspace/projects/view?id=${PROJECT_ID}&tab=reports`);
    await page.getByRole("button", { name: /What should it cover/ }).click();
    await page.getByRole("option", { name: /^The pages chosen on the Pages tab \(0\)/ }).click();
    await expect(page.getByText("Choose pages on the Pages tab first.").first()).toBeVisible();
    await expect(page.getByRole("button", { name: /Create Project report \(PDF\)/ })).toBeDisabled();
    await page.getByRole("button", { name: /What should it cover/ }).click();
    await page.getByRole("option", { name: "One audit" }).click();
    await expect(page.getByRole("status").filter({ hasText: /4 pages from 1 audit/ })).toBeVisible();
    await expect(page.getByLabel("Mark results older than this as stale")).toHaveCount(0); // a single audit has no stale results
    await page.getByRole("button", { name: /Create Project report \(Word\)/ }).click();
    await expect.poll(() => m.reportMock.calls.includes("create project_docx audit")).toBe(true);
  });

  test(`project VPAT: open the draft, see where it came from, rebuild with a warning (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "COMPANY_ADMIN");
    const m = await mockProjects(page, "COMPANY_ADMIN");
    await page.goto(`/workspace/projects/view?id=${PROJECT_ID}&tab=reports`);
    await expect(page.getByRole("heading", { level: 2, name: "Accessibility Conformance Report (VPAT)" })).toBeVisible();
    await expect(page.getByRole("link", { name: /WCAG edition, WCAG 2 2 AA/ })).toBeVisible();
    await page.getByRole("button", { name: "Open the project VPAT draft" }).click();
    await expect(page).toHaveURL(/\/workspace\/vpat\?id=abababab/);
    expect(m.reportMock.calls).toContain("vpat open");
    await expect(page.getByText(/the latest result of 12 audited pages in 3 audits/)).toBeVisible();
    await audit(page, "project VPAT");
    await page.getByRole("button", { name: "Rebuild from the latest results" }).click();
    const dialog = page.getByRole("dialog", { name: "Rebuild from the latest results?" });
    await expect(dialog.getByText(/replaces the drafted rows, including your edits/)).toBeVisible();
    await audit(page, "rebuild warning");
    await dialog.getByRole("button", { name: "Replace the draft" }).click();
    await expect(page.getByText("VPAT rebuilt")).toBeVisible();
    expect(m.reportMock.calls).toContain("vpat rebuild");
  });
}

test("reports: a viewer reads and downloads reports but cannot create them, and has no VPAT section", async ({ page }) => {
  await mockApi(page, "STANDARD_USER");
  await page.goto(`/workspace/projects/view?id=${PROJECT_ID}&tab=reports`);
  await expect(page.getByText(/Contributors and managers can create reports/)).toBeVisible();
  await expect(page.getByRole("row", { name: /Project report \(PDF\)/ })).toBeVisible();
  for (const b of await page.getByRole("button", { name: /Create Project report/ }).all()) await expect(b).toBeDisabled();
  await expect(page.getByRole("heading", { name: "Accessibility Conformance Report (VPAT)" })).toHaveCount(0);
});

test("reports: the Reports tab reflows at 320px and its buttons are large enough", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 800 });
  await mockApi(page, "COMPANY_ADMIN");
  await page.goto(`/workspace/projects/view?id=${PROJECT_ID}&tab=reports`);
  await expect(page.getByRole("row", { name: /Project report \(PDF\)/ })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
  for (const b of await page.getByRole("button", { name: /^(Create|Download|Open the project)/ }).all()) {
    const box = await b.boundingBox();
    expect(box!.height).toBeGreaterThanOrEqual(24);
    expect(box!.width).toBeGreaterThanOrEqual(24);
  }
});


// --- slice E: issues that last ---------------------------------------------------------------------------------------------------------
for (const scheme of ["light", "dark"] as const) {
  test(`issues: list, filters, and what the latest audit changed (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "COMPANY_ADMIN");
    await mockProjects(page, "COMPANY_ADMIN");
    await page.goto(`/workspace/projects/view?id=${PROJECT_ID}&tab=issues`);
    await expect(page.getByRole("heading", { level: 2, name: "Issues" })).toBeVisible();
    await expect(page.getByText("In the latest audit: 1 new, 1 no longer found, 0 found again.")).toBeVisible();
    await expect(page.getByRole("status").filter({ hasText: "2 issues." })).toBeVisible(); // open ones by default
    await expect(page.getByRole("row", { name: /Buttons need a name.*Serious.*Open.*member@example\.com/ })).toBeVisible();
    await audit(page, "issues list");
    await page.getByRole("button", { name: /Open \(2\) Show/ }).click();
    await page.getByRole("option", { name: /Fixed \(1\)/ }).click();
    await expect(page.getByRole("row", { name: /The page language is missing.*Fixed/ })).toBeVisible();
    await page.getByLabel("Search", { exact: true }).fill("nothing like this");
    await expect(page.getByRole("status").filter({ hasText: "No issues match." })).toBeVisible();
  });

  test(`issues: open one, set a status with a reason, assign it, and comment (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "COMPANY_ADMIN");
    const m = await mockProjects(page, "COMPANY_ADMIN");
    await page.goto(`/workspace/projects/view?id=${PROJECT_ID}&tab=issues`);
    await page.getByRole("button", { name: /Images need a text alternative \(open the issue\)/ }).click();
    const h = page.getByRole("heading", { level: 2, name: "Images need a text alternative" });
    await expect(h).toBeFocused(); // focus moves to the issue so a screen reader hears where it is
    await expect(page.getByText("12 of 14 pages it has ever been found on")).toBeVisible();
    await expect(page.getByText("A fix was already worked out")).toBeVisible();
    await expect(page.getByText(/costs no credit/)).toBeVisible();
    await expect(page.getByText("Looking at the logo first.")).toBeVisible();
    await audit(page, "issue detail");

    await page.getByRole("button", { name: /Open Status/ }).click();
    await page.getByRole("option", { name: "Accepted risk" }).click();
    await page.getByRole("button", { name: "Save status" }).click();
    await expect(page.getByRole("alert").or(page.getByText("Say why, in a few words")).first()).toBeVisible();
    await page.getByLabel("Why (required)").fill("Decorative logo; the owner agreed");
    await page.getByRole("button", { name: "Save status" }).click();
    await expect(page.getByRole("status").filter({ hasText: "Status changed to Accepted risk." })).toBeVisible();
    await expect(page.getByText("Reason: Decorative logo; the owner agreed").first()).toBeVisible();

    await page.getByRole("button", { name: /Nobody Assigned to/ }).click();
    await page.getByRole("option", { name: "member@example.com" }).click();
    await page.getByRole("button", { name: "Save assignment" }).click();
    await expect(page.getByRole("status").filter({ hasText: /Assigned\. They are told/ })).toBeVisible();

    await page.getByLabel("Add a comment").fill("I will fix this in the next release.");
    await page.getByRole("button", { name: "Add comment" }).click();
    await expect(page.getByText("I will fix this in the next release.")).toBeVisible();
    expect(m.issueMock.calls.some((c) => c.startsWith("comment "))).toBe(true);
    await audit(page, "issue detail after changes");

    await page.getByRole("button", { name: "Back to all issues" }).click();
    await expect(page.getByRole("heading", { level: 3, name: "Issue list" })).toBeFocused();
  });
}

test("issues: a link from a notification opens the issue", async ({ page }) => {
  await mockApi(page, "COMPANY_ADMIN");
  await page.goto(`/workspace/projects/view?id=${PROJECT_ID}&issue=${ISSUE_ID}`);
  await expect(page.getByRole("heading", { level: 2, name: "Images need a text alternative" })).toBeVisible();
  await expect(page.getByRole("tab", { name: "Issues" })).toHaveAttribute("aria-selected", "true");
});

test("issues: a viewer reads the issue and its history but cannot change anything", async ({ page }) => {
  await mockApi(page, "STANDARD_USER");
  await page.goto(`/workspace/projects/view?id=${PROJECT_ID}&issue=${ISSUE_ID}`);
  await expect(page.getByText("Looking at the logo first.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Save status" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Save assignment" })).toHaveCount(0);
  await expect(page.getByLabel("Add a comment")).toHaveCount(0);
});

test("issues: the list and an issue reflow at 320px", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 800 });
  await mockApi(page, "COMPANY_ADMIN");
  await page.goto(`/workspace/projects/view?id=${PROJECT_ID}&tab=issues`);
  await expect(page.getByRole("row", { name: /Buttons need a name/ })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
  await page.goto(`/workspace/projects/view?id=${PROJECT_ID}&issue=${ISSUE_ID}`);
  await expect(page.getByRole("heading", { level: 2, name: "Images need a text alternative" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
});


// --- slice E: share links ------------------------------------------------------------------------------------------------------------------
for (const scheme of ["light", "dark"] as const) {
  test(`share links: make one, copy it once, see it listed, withdraw it (${scheme})`, async ({ page, context }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "COMPANY_ADMIN");
    const m = await mockProjects(page, "COMPANY_ADMIN");
    await page.goto(`/workspace/projects/view?id=${PROJECT_ID}&tab=settings`);
    await expect(page.getByRole("heading", { level: 2, name: "Share links" })).toBeVisible();
    await expect(page.getByRole("row", { name: /Acme auditors.*Active.*3 times/ })).toBeVisible();
    await page.getByLabel("Who is it for?").fill("Client reviewer");
    await page.getByRole("button", { name: "Create link" }).click();
    const h = page.getByRole("heading", { level: 3, name: "Your new link: copy it now" });
    await expect(h).toBeFocused();
    await expect(page.getByText(`/share#${SHARE_TOKEN}`)).toBeVisible();
    await audit(page, "share link created");
    await page.getByRole("button", { name: "Copy link" }).click();
    await expect(page.getByRole("status").filter({ hasText: "Link copied." })).toBeVisible();
    expect(await page.evaluate(() => navigator.clipboard.readText())).toContain(`/share#${SHARE_TOKEN}`);
    await page.getByRole("button", { name: "I have copied it" }).click();
    await expect(page.getByText(SHARE_TOKEN)).toHaveCount(0); // never shown again
    await expect(page.getByRole("row", { name: /Client reviewer.*Active/ })).toBeVisible();
    await page.getByRole("button", { name: "Withdraw the link for Client reviewer" }).click();
    await expect(page.getByRole("status").filter({ hasText: "The link for Client reviewer was withdrawn. It stopped working at once." })).toBeVisible();
    await expect(page.getByRole("row", { name: /Client reviewer.*Withdrawn/ })).toBeVisible();
    expect(m.shareMock.calls).toEqual(expect.arrayContaining(["create Client reviewer 30", expect.stringMatching(/^withdraw /)]));
  });

  test(`share page: a read-only view with the summary, the issues and the reports (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "ANON");
    const m = await mockProjects(page, "ANON");
    await page.goto(`/share#${SHARE_TOKEN}`);
    await expect(page.getByRole("heading", { level: 1, name: "Main site" })).toBeVisible();
    await expect(page.getByText(/shared by Acme Ltd\. This is a read-only view\. It stops working on/)).toBeVisible();
    await expect(page.getByText("The latest audit finished on 27 November 2026 and covered 12 pages.")).toBeVisible();
    await expect(page.getByText("Open issues by severity: 1 critical, 1 serious, 0 moderate, 0 minor.")).toBeVisible();
    await expect(page.getByRole("row", { name: /Buttons need a name.*Serious.*Accepted risk/ })).toBeVisible();
    await expect(page.getByText(/not a statement of conformance/)).toBeVisible();
    // The screen reader audit: confirmed problems only, said to be a simulation.
    await expect(page.getByRole("heading", { level: 2, name: "Screen reader audit" })).toBeVisible();
    await expect(page.getByText(/This is an automated screen reader simulation, from the latest audit\./)).toBeVisible();
    await expect(page.getByText(/not a test with NVDA, JAWS, VoiceOver or TalkBack/)).toBeVisible();
    await expect(page.getByText(/3 screen reader problems were confirmed\. The simulation read 11 of 12 pages; 1 page could not be read\./)).toBeVisible();
    const sr = page.getByRole("table", { name: "Confirmed screen reader problems" });
    await expect(sr.getByRole("row", { name: /spoken with no name.*Serious.*WCAG 4\.1\.2.*2.*7/ })).toBeVisible();
    await expect(sr.getByText("and 5 more")).toBeVisible();
    await expect(sr.getByRole("row", { name: /spoken order differs.*Moderate.*WCAG 1\.3\.2, WCAG 2\.4\.3/ })).toBeVisible();
    // Nothing that could change anything, and nothing about people.
    await expect(page.getByRole("button", { name: /Save|Assign|Comment|Withdraw|Create/ })).toHaveCount(0);
    await expect(page.getByText(/@example\.com/)).toHaveCount(0);
    await audit(page, "share page");
    await page.getByRole("button", { name: /Download Project report \(PDF\)/ }).click();
    await expect.poll(() => m.shareMock.calls.includes("share download")).toBe(true);
    await expect(page.getByRole("status").filter({ hasText: "Project report (PDF) downloaded." })).toBeVisible();
  });
}

test("share page: a link that is wrong, expired or withdrawn says so, and an address without a code explains", async ({ page }) => {
  await mockApi(page, "ANON");
  await page.goto("/share#invalid-token");
  await expect(page.getByText(/This link is not valid, has expired or was withdrawn\. Ask the person who sent it for a new link\./)).toBeVisible();
  await page.goto("/share");
  await expect(page.getByText(/This address has no link code in it/)).toBeVisible();
});

test("share links: only managers see the section, and the share page reflows at 320px", async ({ page }) => {
  await mockApi(page, "STANDARD_USER");
  await page.goto(`/workspace/projects/view?id=${PROJECT_ID}&tab=settings`);
  await expect(page.getByRole("heading", { level: 2, name: "Site and verification" })).toBeVisible();
  await expect(page.getByRole("heading", { level: 2, name: "Share links" })).toHaveCount(0);
  await page.setViewportSize({ width: 320, height: 800 });
  await page.goto(`/share#${SHARE_TOKEN}`);
  await expect(page.getByRole("row", { name: /Images need a text alternative/ })).toBeVisible();
  await expect(page.getByRole("row", { name: /spoken with no name/ })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
});

test("share page: no screen reader section when the latest audit has no screen reader reading", async ({ page }) => {
  await mockApi(page, "ANON");
  await mockProjects(page, "ANON");
  await page.route("**/api/share/*", (r) => r.fulfill({ json: {
    project: { name: "Main site", url: "https://example.com", archived: false, organisation: null },
    link: { label: "Acme auditors", expires_at: "2026-12-20T00:00:00Z" },
    last_audit: { finished_at: "2026-11-27T01:00:00Z", pages: 12 },
    issue_counts: { open: 0, fixed: 0, ignored: 0, accepted_risk: 0, open_by_severity: { critical: 0, serious: 0, moderate: 0, minor: 0 } },
    issues: [], reports: [], screen_reader: null, disclaimer: "Automated tests cover only part of WCAG. This is not a statement of conformance.",
  } }));
  await page.goto(`/share#${SHARE_TOKEN}`);
  await expect(page.getByRole("heading", { level: 2, name: "Issues" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Screen reader audit" })).toHaveCount(0);
});


// --- the screen reader audit on the project screens (ADR 0037, US-408 and US-409) --------------------------------------------------------
for (const scheme of ["light", "dark"] as const) {
  test(`project: the overview and the list of audits show the screen reader results (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "COMPANY_ADMIN");
    await mockProjects(page, "COMPANY_ADMIN");
    await page.goto(`/workspace/projects/view?id=${PROJECT_ID}&tab=overview`);
    await expect(page.getByRole("heading", { level: 2, name: "Screen reader audit in the last audit" })).toBeVisible();
    await expect(page.getByText(/This is an automated screen reader simulation: a virtual screen reader read the pages/)).toBeVisible();
    await expect(page.getByText(/not a test with NVDA, JAWS, VoiceOver or TalkBack/)).toBeVisible();
    await expect(page.getByText(/3 screen reader problems are confirmed\. 2 items wait for a person to decide\. 1 item was settled as not a problem\. It read 11 of 12 pages; 1 page could not be read\./)).toBeVisible();
    const table = page.getByRole("table", { name: "Confirmed screen reader problems in the last audit" });
    await expect(table.getByRole("row", { name: /Serious.*spoken with no name.*WCAG 4\.1\.2.*2 places on 7 pages/ })).toBeVisible();
    await expect(page.getByRole("link", { name: "Open the audit's results to decide the items that wait" })).toHaveAttribute("href", /\/workspace\/scan\?id=11111111-aaaa-4bbb-8ccc-111111111111/);
    await audit(page, "overview with the screen reader section");

    await page.getByRole("tab", { name: "Audits" }).click();
    const audits = page.getByRole("table", { name: /Audits in .*, newest first/ });
    await expect(audits.getByRole("columnheader", { name: "Screen reader simulation" })).toBeVisible();
    await expect(audits.getByRole("row", { name: /https:\/\/example\.com\/ .*3 problems, 2 to review.*1 page not read/ })).toBeVisible();
    await expect(audits.getByRole("row", { name: /pricing.*Not available.*Not available/ })).toBeVisible(); // a running audit has no reading yet
    await audit(page, "audits with the screen reader column");
  });
}

test("project: no screen reader section or column when the audits have no reading", async ({ page }) => {
  await mockApi(page, "COMPANY_ADMIN");
  await mockProjects(page, "COMPANY_ADMIN");
  await page.route("**/api/projects/*/overview", (r) => r.fulfill({ json: {
    role: "manager", health: { attention: "none_yet", last_audit_id: null, last_audit_at: null, pages_audited: null, issues: { critical: 0, serious: 0, moderate: 0, minor: 0, total: 0 } }, disclaimer: "Automated tests cover only part of WCAG. This is not a statement of conformance.",
    trend: [], top_issues: [], next_step: { code: "first_audit", text: "Find your site's pages." }, screen_reader: null,
  } }));
  await page.route("**/api/projects/*/audits?*", (r) => r.fulfill({ json: { total: 1, scans: [
    { id: "33333333-aaaa-4bbb-8ccc-333333333333", url: "https://example.com/", mode: "single", max_pages: 1, standards: ["WCAG_2_2_AA"], status: "SUCCEEDED", error_code: null, error_detail: null, pages_scanned: 1, findings_count: 1, failures: 1, to_review: 0, best_practice: 0, screen_reader: null, created_at: "2026-11-27T01:00:00Z", started_at: null, finished_at: null, project_id: PROJECT_ID },
  ] } }));
  await page.goto(`/workspace/projects/view?id=${PROJECT_ID}&tab=overview`);
  await expect(page.getByRole("heading", { level: 2, name: "What to do next" })).toBeVisible();
  await expect(page.getByRole("heading", { name: /Screen reader audit/ })).toHaveCount(0);
  await page.getByRole("tab", { name: "Audits" }).click();
  await expect(page.getByRole("row", { name: /https:\/\/example\.com\// })).toBeVisible();
  await expect(page.getByRole("columnheader", { name: "Screen reader simulation" })).toHaveCount(0);
});

// --- slice E: scheduled audits ---------------------------------------------------------------------------------------------------------
for (const scheme of ["light", "dark"] as const) {
  test(`schedules: see what the last run changed, run now, switch off, remove, and make one from the chosen pages (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "COMPANY_ADMIN");
    const m = await mockProjects(page, "COMPANY_ADMIN");
    await page.goto(`/workspace/projects/view?id=${PROJECT_ID}&tab=audits`);
    await expect(page.getByRole("heading", { level: 2, name: "Scheduled audits" })).toBeVisible();
    await expect(page.getByRole("row", { name: /Key pages every week.*Every week, 5 pages.*2 new, 3 no longer found, 1 found again/ })).toBeVisible();
    await expect(page.getByRole("row", { name: /Pricing monthly.*Skipped: It needs 2 credits and you have 0 left this month\./ })).toBeVisible();
    await audit(page, "schedules");

    await page.getByRole("button", { name: "Run now Key pages every week" }).click();
    await expect(page.getByRole("status").filter({ hasText: "An audit of Key pages every week was started." })).toBeVisible();
    await page.getByRole("button", { name: "Switch off Key pages every week" }).click();
    await expect(page.getByRole("status").filter({ hasText: "Key pages every week is switched off." })).toBeVisible();
    await expect(page.getByRole("row", { name: /Key pages every week.*Switched off/ })).toBeVisible();
    await page.getByRole("button", { name: "Remove Pricing monthly" }).click();
    await expect(page.getByRole("status").filter({ hasText: "Pricing monthly was removed." })).toBeVisible();
    expect(m.scheduleMock.calls).toEqual(expect.arrayContaining(["run s1", 'patch s1 {"enabled":false}', "delete s2"]));

    // Nothing chosen yet: the form says so and cannot be sent. Choose pages on the Pages tab, then come back.
    await expect(page.getByRole("button", { name: "Create schedule" })).toBeDisabled();
    await page.getByRole("tab", { name: "Pages" }).click();
    await page.getByRole("button", { name: "One page per template" }).click();
    await expect(page.getByRole("status").filter({ hasText: /3 pages selected/ })).toBeVisible();
    await page.getByRole("tab", { name: "Audits" }).click();
    await expect(page.getByText("3 pages are chosen.")).toBeVisible();
    await page.getByLabel("Name", { exact: true }).fill("Templates monthly");
    await page.getByRole("button", { name: /How often/ }).click();
    await page.getByRole("option", { name: "Every month" }).click();
    await page.getByRole("button", { name: "Create schedule" }).click();
    await expect(page.getByRole("status").filter({ hasText: "Schedule created." })).toBeVisible();
    expect(m.scheduleMock.calls).toContain("create Templates monthly monthly 3");
    await expect(page.getByRole("row", { name: /Templates monthly.*Every month, 3 pages/ })).toBeVisible();
    await audit(page, "schedules after changes");
  });
}

test("schedules: a viewer reads them and cannot change or add any", async ({ page }) => {
  await mockApi(page, "STANDARD_USER");
  await page.goto(`/workspace/projects/view?id=${PROJECT_ID}&tab=audits`);
  await expect(page.getByRole("row", { name: /Key pages every week/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /^(Run now|Switch off|Remove|Create schedule)/ })).toHaveCount(0);
});

test("schedules: the Audits tab reflows at 320px", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 800 });
  await mockApi(page, "COMPANY_ADMIN");
  await page.goto(`/workspace/projects/view?id=${PROJECT_ID}&tab=audits`);
  await expect(page.getByRole("row", { name: /Key pages every week/ })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
  for (const b of await page.getByRole("button", { name: /^(Run now|Switch off|Remove|Create schedule)/ }).all()) {
    const box = await b.boundingBox();
    expect(box!.height).toBeGreaterThanOrEqual(24);
  }
});


// --- slice E: projects that hold documents ------------------------------------------------------------------------------------------------
for (const scheme of ["light", "dark"] as const) {
  test(`documents project: create without an address, then upload and see the documents (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "COMPANY_ADMIN");
    const m = await mockProjects(page, "COMPANY_ADMIN");
    await page.goto("/workspace/projects/new");
    await page.getByLabel("Project name").fill("Policies");
    await expect(page.getByLabel("Site address")).toBeVisible();
    await page.getByRole("button", { name: /A website What is it for/ }).click();
    await page.getByRole("option", { name: "Documents" }).click();
    await expect(page.getByLabel("Site address")).toHaveCount(0);
    await expect(page.getByText(/needs no site address/)).toBeVisible();
    await audit(page, "new documents project");
    await page.getByRole("button", { name: "Create project" }).click();
    await expect(page).toHaveURL(new RegExp(`/workspace/projects/view\\?id=${DOCS_ID}`));
    expect(m.docsMock.calls).toContain("create documents no-url");
    // Only the tabs that apply to documents.
    await expect(page.getByRole("tablist", { name: "Project sections" }).getByRole("tab")).toHaveText(["Overview", "Documents", "Settings"]);
    await expect(page.getByText("A project for documents")).toBeVisible();
    await expect(page.getByRole("status").or(page.getByText("Documents")).first()).toBeVisible();
    await expect(page.getByText("Add your first document").or(page.getByText(/Some documents have not been checked yet/))).toBeVisible();
    await audit(page, "documents overview");
    await page.getByRole("tab", { name: "Documents" }).click();
    await expect(page.getByRole("heading", { level: 2, name: "Documents in this project" })).toBeVisible();
    await expect(page.getByRole("row", { name: /handbook\.pdf/ })).toBeVisible();
    await expect(page.getByRole("row", { name: /policy\.pdf/ })).toBeVisible();
    await audit(page, "documents tab");
    await page.getByLabel(/Choose a file|File/).first().setInputFiles({ name: "new-policy.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.7") });
    await page.getByRole("button", { name: /^Upload/ }).click();
    await expect.poll(() => m.docsMock.calls.includes("upload new-policy.pdf")).toBe(true);
  });
}

test("documents project: settings hold only what applies, and a viewer cannot upload", async ({ page }) => {
  await mockApi(page, "STANDARD_USER");
  await page.goto(`/workspace/projects/view?id=${DOCS_ID}&tab=settings`);
  await expect(page.getByRole("heading", { level: 2, name: "Project details" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Site and verification" })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Share links" })).toHaveCount(0);
  await page.goto(`/workspace/projects/view?id=${DOCS_ID}&tab=documents`);
  await expect(page.getByText(/Contributors and managers can add documents/)).toBeVisible();
  await expect(page.getByRole("row", { name: /handbook\.pdf/ })).toBeVisible();
});
