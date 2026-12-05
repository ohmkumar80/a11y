import AxeBuilder from "@axe-core/playwright";
import { expect, mockApi, test } from "./fixtures";
import { PROJECT_ID, mockLogin, mockProjects } from "./project-mocks";

const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"];
async function audit(page: import("@playwright/test").Page, what: string) {
  const r = await new AxeBuilder({ page }).withTags(TAGS).exclude("[data-live-announcer]").analyze();
  expect(r.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.map((n) => n.target.join(" ")).join(" | ")})`), what).toEqual([]);
}
const SETTINGS = `/workspace/projects/view?id=${PROJECT_ID}&tab=settings`;
const PASSWORD = "correct horse battery";

for (const scheme of ["light", "dark"] as const) {
  test(`signed-in audits: save a login, test it, see the result in words (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "COMPANY_ADMIN");
    await mockProjects(page, "COMPANY_ADMIN");
    const m = await mockLogin(page, "none"); // registered last: wins over the default one
    await page.goto(SETTINGS);
    const section = page.getByRole("region", { name: "Signed-in audits" });
    await expect(section.getByRole("heading", { level: 2, name: "Signed-in audits" })).toBeVisible();
    await expect(section.getByText("Use a test account that holds no real personal data.")).toBeVisible();
    await expect(section.getByLabel("Sign-in page address")).toHaveValue("https://example.com/login");
    await audit(page, "login section, nothing saved");

    await section.getByLabel("Test account username or email").fill("qa.tester@example.com");
    await section.getByLabel("Test account password").fill("a-test-account-password");
    await section.getByRole("button", { name: "Save login" }).click();
    await expect(page.getByRole("alert").filter({ hasText: "That password is not right" })).toBeVisible(); // the person's password is needed
    await section.getByLabel("Your password").fill(PASSWORD);
    await section.getByRole("button", { name: "Save login" }).click();
    await expect(section.getByText("Saved account: qa•••@example.com.")).toBeVisible();
    await expect(section.getByRole("status").filter({ hasText: "Not tested yet" })).toBeVisible();
    // the password is never put back in the page
    await expect(section.getByLabel("Test account password")).toHaveValue("");
    expect(JSON.stringify(await page.content())).not.toContain("a-test-account-password");
    expect(m.bodies.at(-1)).toMatchObject({ username: "qa.tester@example.com", password: "a-test-account-password", current_password: PASSWORD });
    await audit(page, "login saved");

    await section.getByRole("button", { name: "Test sign-in" }).click();
    await expect(section.getByRole("status").filter({ hasText: "Testing now" })).toBeVisible();
    await expect(section.getByRole("status").filter({ hasText: "Working: the last test or audit signed in." })).toBeVisible({ timeout: 15000 });
    await expect(section.getByText(/landed on \/account/)).toBeVisible();
    await expect(page.getByText("Sign-in works.")).toBeAttached(); // said aloud for screen readers
    expect(m.calls).toEqual(expect.arrayContaining(["save", "test"]));
    await audit(page, "login working");
  });

  test(`signed-in audits: a paused login says why, can be switched off and removed (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "COMPANY_ADMIN");
    await mockProjects(page, "COMPANY_ADMIN");
    const m = await mockLogin(page, "paused");
    await page.goto(SETTINGS);
    const section = page.getByRole("region", { name: "Signed-in audits" });
    await expect(section.getByRole("status").filter({ hasText: "Paused: signing in failed three times in a row" })).toBeVisible();
    await expect(section.getByText(/did not accept the username and password/)).toBeVisible();
    await audit(page, "paused login");
    await section.getByRole("button", { name: "Switch off" }).click();
    await expect.poll(() => m.calls.includes("switch")).toBe(true);

    await section.getByRole("button", { name: "Remove login" }).click();
    const dialog = page.getByRole("dialog", { name: "Remove the saved login?" });
    await dialog.getByLabel("Your password").fill("wrong");
    await dialog.getByRole("button", { name: "Remove login" }).click();
    await expect(dialog.getByRole("alert")).toContainText("That password is not right.");
    await dialog.getByLabel("Your password").fill(PASSWORD);
    await dialog.getByRole("button", { name: "Remove login" }).click();
    await expect(dialog).toBeHidden();
    await expect(section.getByText("Saved account:")).toHaveCount(0);
    expect(m.calls).toContain("remove");
  });

  test(`signed-in audits: the audit dialog says it signs in and lets the person audit as a visitor (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "COMPANY_ADMIN");
    const pm = await mockProjects(page, "COMPANY_ADMIN");
    const started: Array<Record<string, unknown>> = [];
    for (const outlook of ["ready", "paused"] as const) {
      await page.route("**/api/projects/*/audits/preview", (r) => r.fulfill({ json: {
        pages: 2, credits: 2, max_per_audit: 100, can_start: true, note: "One credit is used for each page that is audited.", standards: ["WCAG_2_2_AA"],
        balance: { unlimited: true, limit: null, used: 0, left: null, left_after: null }, skipped: [], skipped_count: 0, problems: [], page_list: [], sign_in: outlook,
      } }));
      await page.route("**/api/projects/*/audits", (r) => {
        if (r.request().method() !== "POST") return r.fallback();
        started.push(r.request().postDataJSON() as Record<string, unknown>);
        return r.fulfill({ status: 202, json: { id: "99999999-aaaa-4bbb-8ccc-999999999999", status: "QUEUED", pages: 2, credits_reserved: 2 } });
      });
      await page.goto(`/workspace/projects/view?id=${PROJECT_ID}&tab=pages`);
      await page.getByRole("button", { name: /^Select all that match/ }).click();
      await page.getByRole("button", { name: "Review cost and audit" }).click();
      const dialog = page.getByRole("dialog", { name: "Audit the chosen pages" });
      const start = dialog.getByRole("button", { name: /Start audit of/ });
      if (outlook === "ready") {
        await expect(dialog.getByText("Signed in.")).toBeVisible();
        await audit(page, "dialog, signed in");
        await start.click();
        await expect.poll(() => started.length).toBe(1);
        expect(started[0]).toMatchObject({ signed_in: true });
      } else {
        await expect(dialog.getByRole("alert")).toContainText("login is paused");
        await expect(start).toBeDisabled(); // it never quietly audits as a visitor
        await dialog.getByText("Audit as a visitor instead (do not sign in)").click();
        await expect(start).toBeEnabled();
        await start.click();
        await expect.poll(() => started.length).toBe(2);
        expect(started[1]).toMatchObject({ signed_in: false });
      }
    }
    expect(pm.calls).toBeDefined();
  });
}
