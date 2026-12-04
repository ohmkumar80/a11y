import AxeBuilder from "@axe-core/playwright";
import { expect, mockApi, test } from "./fixtures";
import { costs, resetCosts, resetTools, tools } from "./tools-mocks";

const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"];
async function audit(page: import("@playwright/test").Page, what: string) {
  const r = await new AxeBuilder({ page }).withTags(TAGS).exclude("[data-live-announcer]").analyze();
  expect(r.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.map((n) => n.target.join(" ")).join(" | ")})`), what).toEqual([]);
}
test.beforeEach(() => resetTools());

for (const scheme of ["light", "dark"] as const) {
  test(`the hub shows ten tools; unavailable ones say why in words (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "COMPANY_ADMIN");
    await page.goto("/workspace/tools");
    await expect(page.getByRole("heading", { level: 1, name: "AI tools" })).toBeVisible();
    await expect(page.getByRole("heading", { level: 2 })).toHaveCount(10);
    await expect(page.getByText("4 of 10 tools are available on your plan.")).toBeVisible();
    // available tools are links; the rest are not
    await expect(page.getByRole("link", { name: "Writing Studio" })).toHaveAttribute("href", "/workspace/tools/run?tool=text");
    await expect(page.getByRole("link", { name: "Quiz Builder" })).toHaveCount(0);
    await expect(page.getByText("Not part of your plan.").first()).toBeVisible();
    await expect(page.getByText("Coming soon.", { exact: false }).first()).toBeVisible();
    await expect(page.getByText("Not set up yet.", { exact: false }).first()).toBeVisible();
    await expect(page.getByText("12 of 200 runs used this month")).toBeVisible();
    // it is in the navigation
    await expect(page.getByRole("link", { name: "AI tools" }).first()).toBeVisible();
    await audit(page, "tools hub");
  });
}

test("running a tool sends the choices, moves focus to the result and offers to copy it", async ({ page }) => {
  await mockApi(page, "COMPANY_ADMIN");
  await page.goto("/workspace/tools/run?tool=text");
  await expect(page.getByRole("heading", { level: 1, name: "Writing Studio" })).toBeVisible();
  await page.getByLabel("What should it say?").fill("A note that school reopens on Monday");
  await page.getByRole("button", { name: "Tone" }).click();
  await page.getByRole("option", { name: "Friendly" }).click();
  await page.getByRole("button", { name: "Generate text" }).click();
  const heading = page.getByRole("heading", { name: "Result", exact: true });
  await expect(heading).toBeFocused();
  await expect(page.getByText("Dear parents, school reopens on Monday.").first()).toBeVisible();
  expect(tools.posts.at(-1)).toMatchObject({ tool: "text", inputs: { prompt: "A note that school reopens on Monday", tone: "friendly", length: "medium" } });
  await expect(page.getByRole("button", { name: "Copy to clipboard" })).toBeVisible();
  await expect(page.getByText(/AI can be wrong/)).toBeVisible();
  // the run appears in recent results
  await expect(page.getByRole("heading", { name: "Recent results" })).toBeVisible();
  await audit(page, "tool result");
});

test("a refused input is explained next to its field", async ({ page }) => {
  tools.nextError = { status: 422, json: { detail: "String should have at least 2 characters", field: "target_language", code: "invalid_input" } };
  await mockApi(page, "COMPANY_ADMIN");
  await page.goto("/workspace/tools/run?tool=translations");
  await page.getByLabel("Text to translate").fill("Hello");
  await page.getByLabel("Translate into").fill("F");
  await page.getByRole("button", { name: "Translate" }).click();
  await expect(page.getByText("String should have at least 2 characters").first()).toBeVisible();
  await expect(page.getByRole("heading", { name: "Result", exact: true })).toHaveCount(0);
});

test("assessment questions are shown with their answers and the reminder to check them", async ({ page }) => {
  tools.nextOutput = {
    title: "Plants", dropped: 1, requested: 3, note: "Check every question and answer against your material before you use it.",
    questions: [{ type: "multiple_choice", question: "What do plants need to make food?", options: ["Light", "Sand", "Glass"], answer: "Light", explanation: "They use light." }, { type: "true_false", question: "Plants need light.", options: [], answer: "True", explanation: "" }],
  };
  tools.cards = tools.cards.map((c) => (c.id === "assessments" ? { ...c, available: true, reason: null, message: "" } : c));
  await mockApi(page, "COMPANY_ADMIN");
  await page.goto("/workspace/tools/run?tool=assessments");
  await page.getByLabel("Your material").fill("Plants use light to make food.");
  await page.getByLabel("How many questions").fill("3");
  await page.getByText("True or false").click();
  await page.getByRole("button", { name: "Generate questions" }).click();
  await expect(page.getByText("What do plants need to make food?", { exact: true })).toBeVisible();
  await expect(page.getByText("Answer: Light", { exact: true })).toBeVisible();
  await expect(page.getByText("1 question was left out")).toBeVisible();
  await expect(page.getByText(/Check every question and answer/).first()).toBeVisible();
  expect(tools.posts.at(-1)?.inputs).toMatchObject({ count: 3, question_types: ["multiple_choice", "true_false"] });
  await audit(page, "assessment result");
});

test("standards without a catalogue are clearly marked as unchecked", async ({ page }) => {
  tools.nextOutput = { framework: "Common Core State Standards (US)", verified: false, note: "These codes come from the AI and were NOT checked against a list. Confirm every code before you use it.", matches: [{ code: "4.NF.1", title: "Fractions", reason: "Covers equivalent fractions", confidence: "medium" }], rejected: 0 };
  tools.cards = tools.cards.map((c) => (c.id === "standards" ? { ...c, available: true, reason: null, message: "" } : c));
  await mockApi(page, "COMPANY_ADMIN");
  await page.goto("/workspace/tools/run?tool=standards");
  await expect(page.getByRole("button", { name: /Standards/ })).toContainText("codes not checked against a list");
  await page.getByLabel("Learning content").fill("Equivalent fractions");
  await page.getByRole("button", { name: "Find matching standards" }).click();
  await expect(page.getByText(/NOT checked against a list/)).toBeVisible();
  await expect(page.getByText("Code not checked.")).toBeVisible();
  expect(tools.posts.at(-1)?.inputs).toMatchObject({ framework: "ccss", max_matches: 5 });
});

test("the accessibility service links to scans and documents and writes alt text for a picture", async ({ page }) => {
  tools.nextOutput = { text: "A green seedling growing from soil.", decorative: false };
  await mockApi(page, "COMPANY_ADMIN");
  await page.goto("/workspace/tools/run?tool=accessibility");
  await expect(page.getByRole("link", { name: "Scan a website" })).toHaveAttribute("href", "/workspace");
  await expect(page.getByRole("link", { name: "Check a document" })).toHaveAttribute("href", "/workspace/documents");
  await page.getByRole("button", { name: "Write alternative text" }).click();
  await expect(page.getByText("Choose a picture first.").first()).toBeVisible();
  const png = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==", "base64");
  await page.getByLabel("Picture", { exact: true }).setInputFiles({ name: "seedling.png", mimeType: "image/png", buffer: png });
  await expect(page.getByText("Chosen: seedling.png")).toBeVisible();
  await page.getByLabel("Where will the picture appear?").fill("A page about plants");
  await page.getByRole("button", { name: "Write alternative text" }).click();
  await expect(page.getByText("A green seedling growing from soil.").first()).toBeVisible();
  expect(tools.posts.at(-1)?.inputs).toMatchObject({ media_type: "image/png", context: "A page about plants" });
  expect(String(tools.posts.at(-1)?.inputs.image_base64).length).toBeGreaterThan(20);
  await audit(page, "accessibility service");
});

test("a tool the plan does not include explains itself instead of showing a form", async ({ page }) => {
  await mockApi(page, "COMPANY_ADMIN");
  await page.goto("/workspace/tools/run?tool=assessments");
  await expect(page.getByText("Quiz Builder is not available.")).toBeVisible();
  await expect(page.getByText("This tool is not part of your plan.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Generate questions" })).toHaveCount(0);
});

test("recent results can be shown again and deleted", async ({ page }) => {
  tools.runs = [{ id: "r1", tool: "text", status: "READY", created_at: "2026-12-01T09:00:00Z", expires_at: "2026-12-30T09:00:00Z", model_id: "m", byok: false, inputs: {}, output: { text: "An earlier draft about the launch." } }];
  await mockApi(page, "COMPANY_ADMIN");
  await page.goto("/workspace/tools/run?tool=text");
  await expect(page.getByText("An earlier draft about the launch.")).toBeVisible();
  await page.getByRole("button", { name: /Show the result from/ }).click();
  await expect(page.getByRole("heading", { name: "Result", exact: true })).toBeFocused();
  await page.getByRole("button", { name: /Delete the result from/ }).click();
  await expect.poll(() => tools.deleted).toEqual(["r1"]);
  await expect(page.getByText("Nothing yet.")).toBeVisible();
});

test("the platform admin sets which plans get each tool and how many runs a month", async ({ page }) => {
  await mockApi(page, "SUPER_ADMIN");
  await page.goto("/admin?tab=aitools");
  const table = page.getByRole("table", { name: /AI tools, their model/ });
  await expect(table).toContainText("Quiz Builder");
  await expect(table).toContainText("Not built yet");
  await expect(table.getByRole("row", { name: /Quiz Builder/ })).toContainText("Not set");
  await expect(page.getByLabel("Quiz Builder: allowed on GROWTH")).not.toBeChecked();
  await expect(page.getByLabel("Writing Studio: runs a month on GROWTH, empty for unlimited")).toHaveValue("200");
  await audit(page, "admin ai tools");
  await page.getByLabel("Quiz Builder: allowed on GROWTH").check();
  await page.getByLabel("Quiz Builder: runs a month on GROWTH, empty for unlimited").fill("50");
  await page.getByLabel("Writing Studio: runs a month on GROWTH, empty for unlimited").fill("");
  await page.getByRole("button", { name: "Save AI tools settings" }).click();
  await expect(page.getByText("Saved").first()).toBeVisible();
  const sent = tools.admin?.puts.at(-1) as { items: { id: string; plans: string[]; limits: { id: string; limit: number }[] }[] };
  const a = sent.items.find((i) => i.id === "assessments");
  expect(a?.plans).toEqual(["ENTERPRISE", "GROWTH"]);
  expect(a?.limits).toEqual([{ id: "GROWTH", limit: 50 }]);
  expect(sent.items.find((i) => i.id === "text")?.limits).toEqual([]);
});

test("the admin picks one default model per kind, and Quick add says what a model handles and which defaults it takes", async ({ page }) => {
  await mockApi(page, "SUPER_ADMIN");
  const puts: Record<string, unknown>[] = [];
  const adds: Record<string, unknown>[] = [];
  await page.route(/\/api\/admin\/ai\/defaults$/, (r) => {
    if (r.request().method() === "PUT") { puts.push(r.request().postDataJSON()); return r.fulfill({ json: { version: 2 } }); }
    return r.fulfill({ json: { text: "deepseek-chat", image: null, options: { text: [{ id: "deepseek-chat", label: "deepseek-chat (DeepSeek)", capabilities: ["text"] }, { id: "azure-openai-gpt-6-luna", label: "gpt-6-luna (Azure OpenAI)", capabilities: ["text", "vision"] }], image: [{ id: "azure-openai-gpt-6-luna", label: "gpt-6-luna (Azure OpenAI)", capabilities: ["text", "vision"] }] } } });
  });
  await page.route(/\/api\/admin\/ai\/quick-add$/, (r) => { adds.push(r.request().postDataJSON()); return r.fulfill({ json: { provider_id: "azure-openai", model_id: "azure-openai-gpt-6-luna", routed_tasks: [], skipped: [], default_for: ["image"] } }); });
  await page.goto("/admin?tab=ai");
  await expect(page.getByRole("heading", { name: "Default models" })).toBeVisible();
  await expect(page.getByRole("button", { name: /Default for text/ })).toContainText("deepseek-chat");
  await page.getByRole("button", { name: /Default for pictures/ }).click();
  await page.getByRole("option", { name: "gpt-6-luna (Azure OpenAI)" }).click();
  await page.getByLabel("Why (for the audit log)").first().fill("Luna reads pictures");
  await page.getByRole("button", { name: "Save default models" }).click();
  await expect.poll(() => puts.length).toBe(1);
  expect(puts[0]).toEqual({ text: "deepseek-chat", image: "azure-openai-gpt-6-luna", comment: "Luna reads pictures" });
  await audit(page, "admin ai defaults");

  // Quick add: a model ticks what it handles, and only a ticked kind can be made the default
  await page.getByRole("button", { name: /Provider$/ }).click();
  await page.getByRole("option", { name: "Azure OpenAI" }).click();
  await expect(page.getByRole("checkbox", { name: /^Image:/ })).toBeChecked();
  await expect(page.getByLabel("Resource address")).toBeVisible();
  await page.getByRole("button", { name: /Provider$/ }).click();
  await page.getByRole("option", { name: "DeepSeek" }).click();
  await expect(page.getByRole("checkbox", { name: /^Image:/ })).not.toBeChecked();
  await expect(page.getByRole("checkbox", { name: "Image", exact: true })).toBeDisabled();
  await page.getByRole("button", { name: /Provider$/ }).click();
  await page.getByRole("option", { name: "Azure OpenAI" }).click();
  await page.getByLabel("API key").fill("azure-key-0123456789");
  await page.getByLabel("Resource address").fill("https://orjur-qa-openai-swe.cognitiveservices.azure.com/openai/responses?api-version=2025-04-01-preview");
  await page.getByLabel("Deployment name").fill("gpt-6-luna");
  await page.getByText("Image", { exact: true }).click();
  await page.getByLabel("Why (for the audit log)").last().fill("Add Luna");
  await page.getByRole("button", { name: "Save provider" }).click();
  await expect(page.getByText("It is now the default for image.")).toBeVisible();
  expect(adds[0]).toMatchObject({ preset: "azure_openai", kinds: ["text", "image"], make_default_for: ["image"], model_name: "gpt-6-luna" });
});

test("a tool renamed by the administrator is shown under its new name on the hub and on its page", async ({ page }) => {
  tools.cards = tools.cards.map((c) => (c.id === "text" ? { ...c, label: "Draft Desk" } : c));
  await mockApi(page, "COMPANY_ADMIN");
  await page.goto("/workspace/tools");
  await expect(page.getByRole("link", { name: "Draft Desk" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Writing Studio" })).toHaveCount(0);
  await page.goto("/workspace/tools/run?tool=text");
  await expect(page.getByRole("heading", { level: 1, name: "Draft Desk" })).toBeVisible();
});

test("the administrator can give each tool its own name", async ({ page }) => {
  await mockApi(page, "SUPER_ADMIN");
  await page.goto("/admin?tab=aitools");
  await page.getByLabel("Writing Studio: name shown to people").fill("Draft Desk");
  await page.getByRole("button", { name: "Save AI tools settings" }).click();
  await expect(page.getByText("Saved").first()).toBeVisible();
  const sent = tools.admin?.puts.at(-1) as { items: { id: string; label: string }[] };
  expect(sent.items.find((i) => i.id === "text")?.label).toBe("Draft Desk");
  expect(sent.items.find((i) => i.id === "assessments")?.label).toBe("");
});

test("the AI cost report shows cost, errors, fallbacks and speed by task, model, organisation and day", async ({ page }) => {
  resetCosts();
  await mockApi(page, "SUPER_ADMIN");
  await page.goto("/admin?tab=aicosts");
  await expect(page.getByRole("heading", { name: "AI costs" })).toBeVisible();
  const totals = page.getByRole("group", { name: /Totals for the last 30 days/ }).or(page.getByLabel("Totals for the last 30 days"));
  await expect(totals).toContainText("$4.20");
  await expect(totals).toContainText("120 (6 failed, 5%)");
  await expect(totals).toContainText("20 calls, 12,000 tokens, not charged to us");
  await expect(totals).toContainText("1.8 s and 6.2 s");
  // a model with no price is called out in words
  await expect(page.getByText(/Some costs are shown as \$0 because the model has no price/)).toBeVisible();
  await expect(page.getByText(/deepseek-chat \(100 calls\)/)).toBeVisible();
  const byTask = page.getByRole("table", { name: /Task: calls, errors/ });
  await expect(byTask.getByRole("row", { name: /tool_text/ })).toContainText("$3.10");
  await expect(byTask.getByRole("row", { name: /code_fix/ })).toContainText("8 (17%)");
  await expect(page.getByText("Finished tool runs in this period: text 60, translations 8.")).toBeVisible();
  await expect(page.getByRole("table", { name: /Model: calls, errors/ }).getByRole("row", { name: /azure-openai-gpt-6-luna/ })).toContainText("$0.21");
  await expect(page.getByRole("table", { name: /Organisation: calls, errors/ }).getByRole("row", { name: /Beta Co/ })).toContainText("20 calls, 12,000 tokens");
  await expect(page.getByRole("table", { name: "Cost and calls for each day" }).getByRole("row", { name: /2026-12-01/ })).toContainText("100 percent");
  await audit(page, "admin ai costs");
});

test("the period can be changed and each table can be downloaded", async ({ page }) => {
  resetCosts();
  await mockApi(page, "SUPER_ADMIN");
  await page.goto("/admin?tab=aicosts");
  const asked: string[] = [];
  page.on("request", (r) => { if (r.url().includes("/api/admin/ai-costs?")) asked.push(r.url()); });
  await page.getByRole("button", { name: /Period/ }).click();
  await page.getByRole("option", { name: "Last 90 days" }).click();
  await expect.poll(() => asked.some((u) => u.includes("days=90"))).toBe(true);
  const dl = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download by task as CSV" }).click();
  expect((await dl).suggestedFilename()).toContain("ai-cost-by-task");
  expect(costs.urls.at(-1)).toContain("group=task");
});

test("prices are set per model and saved with a reason", async ({ page }) => {
  resetCosts();
  await mockApi(page, "SUPER_ADMIN");
  await page.goto("/admin?tab=aicosts");
  await page.getByLabel("deepseek-chat (deepseek): input price per million tokens").fill("0.27");
  await page.getByLabel("deepseek-chat (deepseek): output price per million tokens").fill("1.1");
  await page.getByLabel("Why (for the audit log)").fill("DeepSeek list price");
  await page.getByRole("button", { name: "Save prices" }).click();
  await expect.poll(() => costs.puts.length).toBe(1);
  const sent = costs.puts[0] as { prices: { model_id: string; input_per_1m: number; output_per_1m: number }[]; comment: string };
  expect(sent.comment).toBe("DeepSeek list price");
  expect(sent.prices.find((p) => p.model_id === "deepseek-chat")).toEqual({ model_id: "deepseek-chat", input_per_1m: 0.27, output_per_1m: 1.1 });
  expect(sent.prices.find((p) => p.model_id === "azure-openai-gpt-6-luna")).toMatchObject({ input_per_1m: 2.5, output_per_1m: 10 });
});

for (const scheme of ["light", "dark"] as const) {
  test(`an organisation administrator sees their own AI usage, tool limits and who ran what, with no cost shown (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "COMPANY_ADMIN");
    await page.goto("/org/ai-usage");
    await expect(page.getByRole("heading", { level: 1, name: "AI usage" })).toBeVisible();
    const totals = page.getByLabel("Totals for the last 30 days");
    await expect(totals).toContainText("55 (3 did not succeed)");
    await expect(totals).toContainText("10 requests, 6,000 tokens, billed by your provider");
    const tools = page.getByRole("table", { name: /Each AI tool, its runs this month/ });
    await expect(tools.getByRole("row", { name: /Writing Studio/ })).toContainText("12");
    await expect(tools.getByRole("row", { name: /Writing Studio/ })).toContainText("200");
    await expect(tools.getByRole("row", { name: /Quiz Builder/ })).toContainText("Not part of your plan");
    await expect(page.getByRole("table", { name: /AI requests and tokens for each kind of work/ }).getByRole("row", { name: /Code fixes/ })).toContainText("22,000");
    await expect(page.getByRole("table", { name: /Finished AI tool runs for each person/ }).getByRole("row", { name: /ada@example.com/ })).toContainText("9");
    expect(await page.locator("main").innerText()).not.toMatch(/\$|cost/i);
    await audit(page, "org ai usage");
  });
}

test("the organisation page and the AI tools page link to the usage page", async ({ page }) => {
  await mockApi(page, "COMPANY_ADMIN");
  await page.goto("/org");
  await expect(page.getByRole("navigation", { name: "Organisation settings" }).getByRole("link", { name: "AI usage" })).toHaveAttribute("href", "/org/ai-usage");
  await page.goto("/workspace/tools");
  await expect(page.getByRole("link", { name: "AI usage" })).toHaveAttribute("href", "/org/ai-usage");
});
