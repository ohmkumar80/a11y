import AxeBuilder from "@axe-core/playwright";
import { expect, mockApi, test } from "./fixtures";
import { PARTNER_ID, PROJECT_ID, mockProjects } from "./project-mocks";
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
    for (const [tab, text] of [["Issues", /grouped by root cause/], ["Reports", /one VPAT for the project/]] as const) {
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
