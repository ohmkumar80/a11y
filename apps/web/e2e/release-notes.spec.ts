import AxeBuilder from "@axe-core/playwright";
import { expect, mockApi, test } from "./fixtures";

const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"];

for (const scheme of ["light", "dark"] as const) {
  test(`release notes are readable by anyone, with real structure (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "ANON");
    await page.goto("/release-notes");
    await expect(page).toHaveTitle(/Release notes/);
    await expect(page.getByRole("heading", { level: 1, name: "Release notes" })).toBeVisible(); // the only h1
    await expect(page.getByRole("heading", { level: 2, name: "Stage 0 Foundations" })).toBeVisible();
    await expect(page.getByRole("heading", { level: 3, name: "Included" })).toBeVisible();
    await expect(page.getByRole("heading", { level: 3, name: "Known gaps, moved to the next release" })).toBeVisible();
    await expect(page.getByRole("heading", { level: 3, name: "Not yet verified" })).toBeVisible();
    await expect(page.locator("time")).toHaveAttribute("datetime", "2026-12-04");
    await expect(page.getByText("4 December 2026")).toBeVisible();
    await expect(page.getByText("not a production release")).toBeVisible(); // said in words
    const r = await new AxeBuilder({ page }).withTags(TAGS).exclude("[data-live-announcer]").analyze();
    expect(r.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);
  });
}

test("the footer links to the release notes", async ({ page }) => {
  await mockApi(page, "ANON");
  await page.goto("/help");
  await page.getByRole("navigation", { name: "Footer" }).getByRole("link", { name: "Release notes" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Release notes" })).toBeFocused();
});
