import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { expect, mockApi, test } from "./fixtures";
import { SCAN_ID } from "./scan-mocks";

const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"];
async function audit(page: Page, what: string) {
  const r = await new AxeBuilder({ page }).withTags(TAGS).exclude("[data-live-announcer]").analyze();
  expect(r.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.map((n) => n.target.join(" ")).join(" | ")})`), what).toEqual([]);
}

const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==", "base64");
const AI = { status: "pending", verdict: null, confidence: null, reason: null, suggestion: null, unavailable_reason: null };
const anomaly = (id: string, over: Record<string, unknown>) => ({
  id, type: "unnamed_control", title: "A control or image is spoken with no name", outcome: "needs_review", severity: "serious", sc: ["4.1.2"],
  xpath: "/html[1]/body[1]/main[1]/button[1]", step_index: 2, message: "A button is spoken with no name.", spoken: ["heading, Shop, level 1", "button"],
  shown: null, has_picture: false, page_id: "p1", url: "https://shop.example.com/", ai: AI, review: { status: "none", note: null }, ...over,
});

/** A scan with a screen reader reading: one problem the AI confirmed, two items waiting for a person, one dismissed. */
async function mockScreenReader(page: Page, opts: { readings?: boolean; decided?: { value: boolean } } = {}) {
  const state = opts.decided ?? { value: false };
  const items = () => [
    anomaly("a1", { outcome: "finding", ai: { status: "checked", verdict: "confirmed", confidence: 0.9, reason: "A person would hear only the word button.", suggestion: "Search", unavailable_reason: null }, has_picture: true }),
    anomaly("a2", state.value
      ? { type: "generic_name", title: "A link or button has a name that says little on its own", outcome: "dismissed", severity: "minor", sc: ["2.4.4"], message: 'The link is named "click here", which says little on its own.', review: { status: "dismissed", note: "Clear from the text around it." } }
      : { type: "generic_name", title: "A link or button has a name that says little on its own", severity: "minor", sc: ["2.4.4"], message: 'The link is named "click here", which says little on its own.', ai: { ...AI, status: "unavailable", unavailable_reason: "blocked_by_data_policy" } }),
    anomaly("a3", { type: "order_mismatch", title: "The spoken order differs from the visual order", severity: "moderate", sc: ["1.3.2", "2.4.3"], message: '"Second" is spoken after "First" but is shown above it.', ai: { ...AI, status: "checked", verdict: "unsure", confidence: 0.4, reason: "Cannot tell from the picture." }, review: { status: "needed", note: null } }),
    anomaly("a4", { outcome: "dismissed", xpath: "/html[1]/body[1]/footer[1]/a[1]", ai: { ...AI, status: "checked", verdict: "not_a_problem", confidence: 0.95, reason: "Decorative." } }),
  ];
  await page.route(`**/api/scans/${SCAN_ID}/readings`, (r) => r.fulfill({ json: opts.readings === false ? { pages: [] } : { pages: [
    { page_id: "p1", url: "https://shop.example.com/", status: "OK", error_code: null, steps: 6, truncated: false, reason: null, counts: {}, anomalies: 4, tier: 1, label: "automated screen reader simulation" },
  ] } }));
  await page.route(`**/api/scans/${SCAN_ID}/anomalies`, (r) => {
    const all = items();
    const counts: Record<string, number> = { finding: 0, needs_review: 0, dismissed: 0 };
    for (const a of all) counts[a.outcome as string] = (counts[a.outcome as string] ?? 0) + 1;
    return r.fulfill({ json: { counts, anomalies: all } });
  });
  await page.route(`**/api/scans/${SCAN_ID}/anomalies/*/picture`, (r) => r.fulfill({ status: 200, contentType: "image/png", body: PNG }));
  await page.route(`**/api/scans/${SCAN_ID}/anomalies/a2/review`, (r) => { state.value = true; return r.fulfill({ json: { decision: "dismissed", updated: 2 } }); });
  await page.route(`**/api/scans/${SCAN_ID}/pages/p1/reading`, (r) => r.fulfill({ json: {
    status: "OK", label: "automated screen reader simulation", step_count: 6, truncated: false, reason: null,
    steps: [
      { i: 0, phrase: "main", kind: "start" }, { i: 1, phrase: "heading, Shop, level 1", kind: "start" }, { i: 2, phrase: "button", kind: "start" },
      { i: 3, phrase: "Free delivery on orders over fifty pounds", kind: "text" }, { i: 4, phrase: "end of main", kind: "end" }, { i: 5, phrase: "end of document", kind: "end" },
    ],
  } }));
  await page.route(`**/api/scans/${SCAN_ID}/readings/export?*`, (r) => {
    const json = r.request().url().includes("format=json");
    return r.fulfill({ status: 200, contentType: json ? "application/json" : "text/plain", headers: { "content-disposition": `attachment; filename="screen-reader-log-11111111.${json ? "json" : "txt"}"` }, body: json ? "{}" : "SCREEN READER LOG" });
  });
}

for (const scheme of ["light", "dark"] as const) {
  test(`screen reader audit on the scan results: counts, problems, details, log (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "COMPANY_ADMIN");
    await mockScreenReader(page);
    await page.goto(`/workspace/scan?id=${SCAN_ID}`);
    await expect(page.getByRole("heading", { level: 2, name: "Screen reader audit" })).toBeVisible();
    await expect(page.getByText(/automated screen reader simulation read 1 of 1 page/)).toBeVisible();
    await expect(page.getByText(/not a test\s+with NVDA, JAWS, VoiceOver or TalkBack/)).toBeVisible();
    // Counts, then the list that waits for a person (the default view when there is any).
    await expect(page.getByText("Problems", { exact: true })).toBeVisible();
    const table = page.getByRole("table", { name: "Screen reader problems" });
    await expect(table.getByRole("row", { name: /name that says little/ })).toBeVisible();
    await expect(table.getByRole("row", { name: /spoken order differs/ })).toBeVisible();
    await expect(table.getByRole("row", { name: /spoken with no name/ })).toHaveCount(0);
    await audit(page, "screen reader panel");
    await page.getByRole("button", { name: /To review \(2\)/ }).click();
    await page.getByRole("option", { name: /Problems \(1\)/ }).click();
    await expect(table.getByRole("row", { name: /spoken with no name/ })).toBeVisible();

    // One problem in full: what the AI said, the picture, and the decision.
    await page.getByRole("button", { name: /Details for A control or image is spoken with no name/ }).click();
    const dialog = page.getByRole("dialog", { name: "A control or image is spoken with no name" });
    await expect(dialog.getByText("The AI check says a problem (90% sure).")).toBeVisible();
    await expect(dialog.getByText("A person would hear only the word button.")).toBeVisible();
    await expect(dialog.getByText("Suggested:")).toBeVisible();
    await expect(dialog.getByRole("img", { name: /The element on the page/ })).toBeVisible();
    await audit(page, "screen reader details");
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();

    // The log: what was spoken, in reading order, in a region the keyboard can scroll.
    const log = page.getByRole("region", { name: "What was spoken, step by step" });
    await expect(log.getByRole("listitem")).toHaveCount(6);
    await expect(log.getByText("heading, Shop, level 1")).toBeVisible();
    await log.focus();
    await expect(log).toBeFocused();
  });
}

test("a tester settles an item to review and sees what it changed", async ({ page }) => {
  await mockApi(page, "COMPANY_ADMIN");
  await mockScreenReader(page);
  await page.goto(`/workspace/scan?id=${SCAN_ID}`);
  await page.getByRole("button", { name: /Details for A link or button has a name that says little/ }).click();
  const dialog = page.getByRole("dialog", { name: "A link or button has a name that says little on its own" });
  await expect(dialog.getByText("Not checked by the AI: the organisation's data policy does not allow AI on page content.")).toBeVisible();
  await dialog.getByLabel("Note (optional)").fill("Clear from the text around it.");
  await dialog.getByRole("button", { name: "It is not a problem" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByRole("status").filter({ hasText: /Marked as not a problem/ })).toContainText("applies to the same problem on 2 pages");
  // The list reloaded: that item is gone from "To review".
  await expect(page.getByRole("table", { name: "Screen reader problems" }).getByRole("row", { name: /name that says little/ })).toHaveCount(0);
});

test("the log can be downloaded as text and as JSON", async ({ page }) => {
  await mockApi(page, "COMPANY_ADMIN");
  await mockScreenReader(page);
  await page.goto(`/workspace/scan?id=${SCAN_ID}`);
  for (const [label, file] of [["Download the log (text)", "screen-reader-log-11111111.txt"], ["Download the log (JSON)", "screen-reader-log-11111111.json"]] as const) {
    const [dl] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: label }).click()]);
    expect(dl.suggestedFilename()).toBe(file);
  }
  await expect(page.getByRole("status").filter({ hasText: /downloaded as a JSON file/ })).toBeVisible();
});

test("an audit without a screen reader reading shows no screen reader section", async ({ page }) => {
  await mockApi(page, "COMPANY_ADMIN");
  await mockScreenReader(page, { readings: false });
  await page.goto(`/workspace/scan?id=${SCAN_ID}`);
  await expect(page.getByRole("heading", { level: 2, name: "Findings" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Screen reader audit" })).toHaveCount(0);
});
