import AxeBuilder from "@axe-core/playwright";
import { DOCX_DETAIL, PPTX_DETAIL, docState, resetDocs } from "./document-mocks";
import { expect, mockApi, test } from "./fixtures";

const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"];
async function audit(page: import("@playwright/test").Page, what: string) {
  const r = await new AxeBuilder({ page }).withTags(TAGS).exclude("[data-live-announcer]").analyze();
  expect(r.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.map((n) => n.target.join(" ")).join(" | ")})`), what).toEqual([]);
}
test.beforeEach(() => resetDocs());

test("Word and PowerPoint files that are ready can be checked, by keyboard", async ({ page }) => {
  await mockApi(page, "COMPANY_ADMIN");
  await page.goto("/workspace/documents");
  const table = page.getByRole("table", { name: "Your documents" });
  for (const name of ["minutes.docx", "deck.pptx"]) await expect(table.getByRole("button", { name: `Check accessibility ${name}` })).toBeVisible();
  await expect(table.getByRole("row", { name: /board-pack.docx/ }).getByRole("button", { name: /Check accessibility/ })).toHaveCount(0); // failed upload
  const btn = table.getByRole("button", { name: "Check accessibility deck.pptx" });
  await page.getByLabel("File").focus();
  for (let i = 0; i < 20 && !(await btn.evaluate((el) => el === document.activeElement)); i++) await page.keyboard.press("Tab");
  await expect(btn).toBeFocused();
  await page.keyboard.press("Enter");
  await expect.poll(() => docState.auditsStarted).toEqual(["d5"]);
});

for (const scheme of ["light", "dark"] as const) {
  test(`Word results: its own standard, estimated pages, plain steps in Word's menus, no PDF-only actions (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "COMPANY_ADMIN");
    docState.auditDetail = DOCX_DETAIL;
    await page.goto("/workspace/documents/audit?doc=d4&audit=a1");
    await expect(page.getByText("accessibility checks for Word documents, based on WCAG")).toBeVisible();
    await expect(page.getByText("3 pages (estimated from the text) ·")).toBeVisible();
    await expect(page.getByRole("heading", { level: 2, name: "3 things to fix" })).toBeVisible();
    const facts = page.getByRole("region", { name: "3 things to fix" });
    await expect(facts).toContainText("Title in the file's properties");
    await expect(facts).toContainText("1180 (about 3 pages, estimated from the text)");
    const alt = page.getByRole("article").filter({ hasText: "Images have no alternative text" });
    await expect(alt).toContainText("Needs a person");
    await expect(alt).toContainText("How to fix it: Right-click the image and choose View Alt Text");
    await alt.getByText("Where it was found").click();
    await expect(alt.getByText("Image 2 (near “Revenue grew”)")).toBeVisible();
    await expect(page.getByText(/Open the file in Word and follow the steps under each problem/)).toBeVisible();
    // Word files can be fixed here (ADR 0026); a person's review is still PDF-only
    await expect(page.getByRole("link", { name: "Fix problems in this document" })).toHaveAttribute("href", "/workspace/documents/fix?doc=d4");
    await expect(page.getByText(/You can ask AI to draft the fixes for you/)).toBeVisible();
    await expect(page.getByRole("heading", { name: "Ask a person to check this" })).toHaveCount(0);
    await audit(page, "word results");
  });

  test(`PowerPoint results: slides, not pages, and the slide numbers are said in words (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "COMPANY_ADMIN");
    docState.auditDetail = PPTX_DETAIL;
    await page.goto("/workspace/documents/audit?doc=d5&audit=a1");
    await expect(page.getByText("accessibility checks for PowerPoint presentations, based on WCAG")).toBeVisible();
    await expect(page.getByText("12 slides ·")).toBeVisible();
    const noTitle = page.getByRole("article").filter({ hasText: "Slides have no title" });
    await expect(noTitle).toContainText("2 places · Slides 3, 4");
    await expect(page.getByRole("article").filter({ hasText: "Charts and diagrams" })).toContainText("Slide 7");
    await expect(page.getByRole("region", { name: "3 things to fix" })).toContainText("Slides with no title");
    await expect(page.getByText(/PowerPoint's own Accessibility Checker/)).toBeVisible();
    await audit(page, "powerpoint results");
  });
}
