import AxeBuilder from "@axe-core/playwright";
import { AI_READY, PPTX_FIX_STATE, WORD_FIX_STATE, docState, resetDocs } from "./document-mocks";
import { expect, mockApi, test } from "./fixtures";

const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"];
async function audit(page: import("@playwright/test").Page, what: string) {
  const r = await new AxeBuilder({ page }).withTags(TAGS).exclude("[data-live-announcer]").analyze();
  expect(r.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.map((n) => n.target.join(" ")).join(" | ")})`), what).toEqual([]);
}
test.beforeEach(() => resetDocs());

for (const scheme of ["light", "dark"] as const) {
  test(`a Word file: images named by place, headings, table header rows and the AI panel, all labelled (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "COMPANY_ADMIN");
    docState.fixState = WORD_FIX_STATE;
    await page.goto("/workspace/documents/fix?doc=d4");
    await expect(page.getByRole("heading", { level: 2, name: "Fix with AI" })).toBeVisible();
    await expect(page.getByText(/Nothing changes in your file until you build the fixed copy/)).toBeVisible();
    await expect(page.getByRole("textbox", { name: "Alternative text for image 1" })).toBeVisible();
    await expect(page.getByText("Now: “Picture 3”, which is a label, not a description.")).toBeVisible();
    await expect(page.getByRole("button", { name: /Level of the heading “Next steps”/ })).toContainText("Level 3");
    await expect(page.getByText(/may change to match that style/)).toBeVisible();
    await expect(page.getByRole("group", { name: "Table header rows" })).toBeVisible();
    await expect(page.getByRole("checkbox", { name: /Use the first row as the header row: Table 1, starting “Region”/ })).not.toBeChecked();
    await audit(page, "word fix page");
  });

  test(`a PowerPoint file: a title field for each untitled slide, never for a titled one (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "COMPANY_ADMIN");
    docState.fixState = PPTX_FIX_STATE;
    await page.goto("/workspace/documents/fix?doc=d5");
    await expect(page.getByRole("textbox", { name: "Title for slide 3" })).toBeVisible();
    await expect(page.getByRole("textbox", { name: "Title for slide 4" })).toBeVisible();
    await expect(page.getByRole("textbox", { name: "Title for slide 5" })).toHaveCount(0);
    await expect(page.getByText("Text on the slide: “Quarterly revenue by region”")).toBeVisible();
    await expect(page.getByText("This slide has no text.")).toBeVisible();
    await expect(page.getByRole("textbox", { name: "Alternative text for slide 3: picture 2" })).toBeVisible();
    await expect(page.getByRole("group", { name: /Headings/ })).toHaveCount(0);
    await audit(page, "powerpoint fix page");
  });
}

test("AI drafts fill the form, are marked as drafts in words, and nothing is built or saved until the person builds", async ({ page }) => {
  await mockApi(page, "COMPANY_ADMIN");
  docState.fixState = WORD_FIX_STATE;
  await page.goto("/workspace/documents/fix?doc=d4");
  await page.getByRole("button", { name: "Suggest fixes with AI" }).click();
  await expect.poll(() => docState.aiStarts).toBe(1);
  await expect(page.getByText(/AI is reading your document/)).toBeVisible();
  await expect(page.getByText(/AI drafted 5 changes/)).toBeVisible({ timeout: 15_000 });

  await expect(page.getByLabel("Title")).toHaveValue("Minutes of the board meeting");
  await expect(page.getByText(/AI draft\. Not set\./)).toBeVisible();
  const img = page.getByRole("textbox", { name: "Alternative text for image 1" });
  await expect(img).toHaveValue("A bar chart of revenue by region");
  await expect(page.getByText(/AI draft, written from looking at the picture/)).toBeVisible();
  await expect(page.getByRole("button", { name: /Level of the heading “Next steps”/ })).toContainText("Level 2");
  await expect(page.getByText(/Suggested: this level follows the one before it/)).toBeVisible();
  await expect(page.getByRole("checkbox", { name: /Use the first row as the header row/ })).toBeChecked();
  await expect(page.getByText("Suggested because this table has no header row. Untick it if its first row is data.")).toBeVisible();
  // what AI could not do is said plainly, with where
  await expect(page.getByRole("heading", { level: 3, name: "Things AI could not do" })).toBeVisible();
  await expect(page.getByText(/Image 2: The words around this image do not say what it shows/)).toBeVisible();
  expect(docState.fixSaved).toEqual([]); // drafting saved nothing and built nothing
  expect(docState.fixBuilds).toBe(0);

  // typing over a draft takes it over: it is no longer called an AI draft
  await img.fill("My own words");
  await expect(page.getByText(/AI draft, written from looking at the picture/)).toHaveCount(0);

  await page.getByRole("button", { name: "Save for later" }).click();
  await expect(page.getByText("Your changes are saved.")).toBeVisible();
  expect(docState.fixSaved.at(-1)).toEqual({
    title: "Minutes of the board meeting", language: "en-GB", alt: { "img:1": "My own words" }, heading_levels: { "p:5": 2 }, table_headers: ["tbl:1"],
  });
  await audit(page, "after AI drafts");
});

test("AI never overwrites what the person already wrote", async ({ page }) => {
  await mockApi(page, "COMPANY_ADMIN");
  docState.fixState = WORD_FIX_STATE;
  await page.goto("/workspace/documents/fix?doc=d4");
  await page.getByLabel("Title").fill("My own title");
  await page.getByRole("textbox", { name: "Alternative text for image 1" }).fill("Mine");
  await page.getByRole("button", { name: "Suggest fixes with AI" }).click();
  await expect(page.getByText(/AI drafted 3 changes/)).toBeVisible({ timeout: 15_000 });
  await expect(page.getByLabel("Title")).toHaveValue("My own title");
  await expect(page.getByRole("textbox", { name: "Alternative text for image 1" })).toHaveValue("Mine");
});

test("PowerPoint slide titles drafted by AI go to the slide fields", async ({ page }) => {
  await mockApi(page, "COMPANY_ADMIN");
  docState.fixState = PPTX_FIX_STATE;
  await page.goto("/workspace/documents/fix?doc=d5");
  // the shared mock answers with Word suggestions, so give it a slide answer to finish with
  docState.aiReady = { ...AI_READY, id: "ai2", result: { ...AI_READY.result, title: null, language: null, alt: {}, heading_levels: {}, table_headers: [], slide_titles: { "sl:3": "Quarterly revenue by region" }, skipped: [{ id: "sl:4", why: "Slide 4 has no text to base a title on. Write one yourself." }] } };
  await page.getByRole("button", { name: "Suggest fixes with AI" }).click();
  await expect(page.getByText(/AI drafted 1 change\./)).toBeVisible({ timeout: 15_000 });
  await expect(page.getByRole("textbox", { name: "Title for slide 3" })).toHaveValue("Quarterly revenue by region");
  await expect(page.getByRole("textbox", { name: "Title for slide 4" })).toHaveValue("");
  await expect(page.getByText("Slide 4 has no text to base a title on. Write one yourself.")).toBeVisible();
});

test("when the data policy blocks AI the page says so, in the policy's words, and offers no button", async ({ page }) => {
  await mockApi(page, "COMPANY_ADMIN");
  docState.fixState = { ...WORD_FIX_STATE, ai: { available: false, why: "Your data policy does not let AI read your documents. An administrator can change this on the data policy page.", policy_blocked: true } };
  docState.aiAvailability = { available: false, why: "Your data policy does not let AI read your documents.", policy_blocked: true };
  await page.goto("/workspace/documents/fix?doc=d4");
  await expect(page.getByText(/Your data policy does not let AI read your documents/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Suggest fixes with AI" })).toHaveCount(0);
  // the manual fix still works
  await expect(page.getByRole("button", { name: "Build the fixed copy" })).toBeVisible();
  await audit(page, "policy blocked");
});

test("a failed AI run says why and the form is untouched", async ({ page }) => {
  await mockApi(page, "COMPANY_ADMIN");
  docState.fixState = WORD_FIX_STATE;
  await page.goto("/workspace/documents/fix?doc=d4");
  await page.getByRole("button", { name: "Suggest fixes with AI" }).click();
  docState.aiRun = { id: "ai1", status: "FAILED", result: {}, error_code: "budget_exceeded", error_detail: "This organisation's AI budget for the month is used up, so no more drafts can be made." };
  await expect(page.getByRole("alert").filter({ hasText: "AI budget for the month is used up" })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByLabel("Title")).toHaveValue("");
});

test("a refused start (already running) is shown as an alert", async ({ page }) => {
  await mockApi(page, "COMPANY_ADMIN");
  docState.fixState = WORD_FIX_STATE;
  docState.aiStartError = { status: 409, json: { detail: "Suggestions are already being made for this document.", code: "ai_running" } };
  await page.goto("/workspace/documents/fix?doc=d4");
  await page.getByRole("button", { name: "Suggest fixes with AI" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "already being made" })).toBeVisible();
});

test("a person's own PDF page and the reviewer page are unchanged: no AI panel when the page was given none", async ({ page }) => {
  await mockApi(page, "COMPANY_ADMIN");
  await page.goto("/workspace/documents/fix?doc=d1");
  await expect(page.getByRole("heading", { name: "Fix with AI" })).toHaveCount(0);
  await expect(page.getByRole("group", { name: "Table header rows" })).toHaveCount(0);
});
