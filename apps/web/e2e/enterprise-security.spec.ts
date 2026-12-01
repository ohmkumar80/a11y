import AxeBuilder from "@axe-core/playwright";
import { expect, mockApi, test } from "./fixtures";
import { resetSecurity, sec } from "./security-mocks";

const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"];
async function audit(page: import("@playwright/test").Page, what: string) {
  const r = await new AxeBuilder({ page }).withTags(TAGS).exclude("[data-live-announcer]").analyze();
  expect(r.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.map((n) => n.target.join(" ")).join(" | ")})`), what).toEqual([]);
}
test.beforeEach(() => resetSecurity());

for (const scheme of ["light", "dark"] as const) {
  test(`the security page names each area's state in words and lists recent changes (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "COMPANY_ADMIN");
    await page.goto("/org/security");
    await expect(page.getByRole("heading", { level: 1, name: "Security" })).toBeVisible();
    await expect(page.getByRole("region", { name: "Storage" })).toContainText("Not set up");
    await expect(page.getByRole("region", { name: "AI models" })).toContainText("Not set up");
    await expect(page.getByRole("region", { name: "Data policy" })).toContainText("In force");
    const log = page.getByRole("table", { name: /Changes to storage, AI model and data policy settings/ });
    await expect(log).toContainText("Connected own storage (bucket acme-files)");
    await expect(log.getByRole("columnheader")).toHaveText(["When", "What happened", "Who"]);
    await audit(page, "security hub");
  });
}

test("a plan without the feature is told so, with a way forward", async ({ page }) => {
  sec.eligible = false;
  await mockApi(page, "COMPANY_ADMIN");
  await page.goto("/org/security/storage");
  await expect(page.getByText(/part of the Enterprise plan/)).toBeVisible();
  await page.goto("/org/security/models");
  await expect(page.getByText(/part of the Enterprise plan/)).toBeVisible();
});

test("a failed connection test is announced, takes focus, and says what to fix", async ({ page }) => {
  sec.testResult = { ok: false, code: "access_denied_write", message: "Access denied when writing. The key needs permission to put objects (s3:PutObject) under the a11y/ prefix.", steps: [{ name: "endpoint", ok: true }, { name: "write", ok: false }], warnings: [], latency_ms: 30 };
  await mockApi(page, "COMPANY_ADMIN");
  await page.goto("/org/security/storage");
  await page.getByLabel("Bucket name").fill("acme-files");
  await page.getByLabel("Region").fill("eu-west-1");
  await page.getByLabel("Access key ID").fill("AKIAEXAMPLE0123456789");
  await page.getByLabel("Secret access key").fill("wJalrXUtnFEMI-secret-value");
  await page.getByRole("button", { name: "Test connection" }).click();
  const alert = page.getByRole("alert").filter({ hasText: "The connection does not work." });
  await expect(alert).toBeFocused();
  await expect(alert).toContainText("Access denied when writing");
  await expect(alert).toContainText("Write a test file: failed");
  await expect(alert).toContainText("Address is allowed: passed");
  expect(sec.tests.at(-1)).toMatchObject({ bucket: "acme-files", aws_region: "eu-west-1", endpoint_url: null, access_key_id: "AKIAEXAMPLE0123456789" });
  await audit(page, "storage, failed test");
});

for (const scheme of ["light", "dark"] as const) {
  test(`connecting a bucket needs the password, and the key is gone from the page afterwards (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "COMPANY_ADMIN");
    await page.goto("/org/security/storage");
    await expect(page.getByRole("heading", { level: 1, name: "Your own storage" })).toBeVisible();
    await expect(page.getByRole("region", { name: "Status" })).toContainText("Not set up");
    await page.getByLabel("Bucket name").fill("acme-files");
    await page.getByLabel("Region").fill("eu-west-1");
    await page.getByLabel("Access key ID").fill("AKIAEXAMPLE0123456789");
    await page.getByLabel("Secret access key").fill("wJalrXUtnFEMI-secret-value");
    await page.getByLabel("Your password").fill("correct horse battery");
    await page.getByRole("button", { name: "Test and connect" }).click();
    await expect(page.getByRole("region", { name: "Status" })).toContainText("Connected and healthy");
    await expect(page.getByRole("region", { name: "Status" })).toContainText("ending 6789");
    expect(sec.puts.at(-1)).toMatchObject({ bucket: "acme-files", current_password: "correct horse battery", secret_access_key: "wJalrXUtnFEMI-secret-value" });
    // nothing secret remains in the page: the fields are empty and the text never shows the key
    await expect(page.getByLabel("Secret access key")).toHaveValue("");
    await expect(page.getByLabel("Access key ID")).toHaveValue("");
    expect(await page.content()).not.toContain("wJalrXUtnFEMI-secret-value");
    await audit(page, "storage, connected");
  });
}

test("the policy to copy can be read and reached by keyboard", async ({ page }) => {
  await mockApi(page, "COMPANY_ADMIN");
  await page.goto("/org/security/storage");
  await page.getByLabel("Bucket name").fill("my-bucket");
  const pre = page.getByLabel("Policy to copy");
  await expect(pre).toContainText("arn:aws:s3:::my-bucket/a11y/org-1/*");
  await pre.focus();
  await expect(pre).toBeFocused();
  await expect(page.getByRole("button", { name: "Copy the policy" })).toBeVisible();
});

test("a wrong password is explained next to its field and nothing is saved", async ({ page }) => {
  sec.putError = { status: 422, json: { detail: "That password is not correct.", field: "current_password" } };
  await mockApi(page, "COMPANY_ADMIN");
  await page.goto("/org/security/storage");
  await page.getByLabel("Bucket name").fill("acme-files");
  await page.getByLabel("Region").fill("eu-west-1");
  await page.getByLabel("Access key ID").fill("AKIAEXAMPLE0123456789");
  await page.getByLabel("Secret access key").fill("secret-value-0123456789");
  await page.getByLabel("Your password").fill("nope");
  await page.getByRole("button", { name: "Test and connect" }).click();
  await expect(page.getByText("That password is not correct.").first()).toBeVisible();
  await expect(page.getByRole("region", { name: "Status" })).toContainText("Not set up");
});

test("a connected bucket shows its state and can be disconnected after confirming the password", async ({ page }) => {
  sec.connected = true;
  sec.storageStatus = "FAILING";
  await mockApi(page, "COMPANY_ADMIN");
  await page.goto("/org/security/storage");
  const status = page.getByRole("region", { name: "Status" });
  await expect(status).toContainText("Warning: cannot reach your bucket");
  await expect(status).toContainText("acme-files (eu-west-1)");
  await expect(status).toContainText("Files held in your bucket3");
  await expect(status.getByRole("alert")).toContainText("Nothing is stored on our servers instead");
  await audit(page, "storage, failing");
  await page.getByRole("button", { name: "Disconnect my bucket" }).click();
  const dialog = page.getByRole("dialog", { name: "Disconnect your bucket?" });
  await dialog.getByLabel("Your password").fill("wrong");
  await dialog.getByRole("button", { name: "Disconnect" }).click();
  await expect(dialog.getByRole("alert")).toContainText("That password is not correct.");
  await dialog.getByLabel("Your password").fill("correct horse battery");
  await dialog.getByRole("button", { name: "Disconnect" }).click();
  await expect(dialog).toBeHidden();
  await expect(status).toContainText("Not set up");
  expect(sec.disconnects).toHaveLength(2);
});

for (const scheme of ["light", "dark"] as const) {
  test(`a model is added once with the kinds it handles, the key is kept unless retyped, and it can be tested (${scheme})`, async ({ page }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await mockApi(page, "COMPANY_ADMIN");
    await page.goto("/org/security/models");
    await expect(page.getByRole("heading", { level: 1, name: "Your own AI models" })).toBeVisible();
    await expect(page.getByText("You have not added a model yet.")).toBeVisible();
    await page.getByRole("button", { name: "Add a model" }).click();
    await page.getByLabel("Name", { exact: true }).fill("DeepSeek");
    await page.getByLabel("Endpoint address").fill("https://models.example.com/v1");
    await page.getByLabel("API key").fill("sk-own-0123456789-ABCDEFGH");
    await page.getByLabel("Model name", { exact: true }).fill("deepseek-chat");
    await page.getByText("Use my own AI models", { exact: true }).click();
    await page.getByLabel("Your password").fill("correct horse battery");
    await page.getByRole("button", { name: "Save AI model settings" }).click();
    await expect(page.getByRole("region", { name: "Status" })).toContainText("In use");
    const sent = sec.modelPuts.at(-1) as { current_password: string; value: { enabled: boolean; defaults: Record<string, string | null>; own_models: { id: string; name: string; kinds: string[]; provider_type: string; base_url: string; model_name: string; api_key: Record<string, unknown> }[] } };
    expect(sent.current_password).toBe("correct horse battery");
    expect(sent.value.own_models[0]).toMatchObject({ name: "DeepSeek", kinds: ["text"], provider_type: "openai_compatible", base_url: "https://models.example.com/v1", model_name: "deepseek-chat", api_key: { $secret: true, plaintext: "sk-own-0123456789-ABCDEFGH" } });
    // the only model for a kind becomes its default without a choice being made
    expect(sent.value.defaults.text).toBe(sent.value.own_models[0]?.id);
    // the key is write-only: the page now only knows it is set
    await expect(page.getByLabel("API key")).toHaveValue("");
    await expect(page.getByText(/Saved \(ends in ABCD\)/)).toBeVisible();
    expect(await page.content()).not.toContain("sk-own-0123456789-ABCDEFGH");
    // saving again without retyping the key sends only the placeholder
    await page.getByLabel("Your password").fill("correct horse battery");
    await page.getByRole("button", { name: "Save AI model settings" }).click();
    await expect.poll(() => sec.modelPuts.length).toBe(2);
    expect((sec.modelPuts.at(-1) as { value: { own_models: { api_key: unknown }[] } }).value.own_models[0]?.api_key).toEqual({ $secret: true });
    await page.getByRole("button", { name: "Test DeepSeek" }).click();
    await expect(page.getByRole("status").filter({ hasText: "answered “ready”" })).toBeVisible();
    await audit(page, "models");
  });
}

test("a failing model test is read out per kind and takes focus", async ({ page }) => {
  sec.models = { ...sec.models, enabled: true, own_models: [{ id: "claude", name: "Claude", provider_type: "anthropic", base_url: "", api_key: { $secret: true, set: true, hint: "••••WXYZ" }, model_name: "claude", options: {}, kinds: ["image"], enabled: true }], defaults: { text: null, image: "claude", audio: null, video: null } };
  sec.modelTestResult = { ok: false, results: [{ kind: "image", ok: false, detail: "authentication failed (check the API key)" }] };
  await mockApi(page, "COMPANY_ADMIN");
  await page.goto("/org/security/models");
  await page.getByRole("button", { name: "Test Claude" }).click();
  const alert = page.getByRole("alert").filter({ hasText: "The test found a problem." });
  await expect(alert).toBeFocused();
  await expect(alert).toContainText("Image: failed. authentication failed");
  expect(sec.modelTests.at(-1)).toEqual({ model_id: "claude" });
});

test("a model that is not saved yet cannot be tested, and the page says why", async ({ page }) => {
  await mockApi(page, "COMPANY_ADMIN");
  await page.goto("/org/security/models");
  await page.getByRole("button", { name: "Add a model" }).click();
  await expect(page.getByRole("button", { name: /^Test / })).toBeDisabled();
  await expect(page.getByText("Save your changes first, then test it.")).toBeVisible();
  await expect(page.getByText(/Audio: Transcripts and captions\. Used from Phase 4/)).toBeVisible();
});

test("one model ticked for several kinds, and a default chosen for each kind", async ({ page }) => {
  const key = { $secret: true, set: true, hint: "••••GU1V" };
  sec.models = {
    ...sec.models, enabled: true,
    own_models: [
      { id: "deepseek", name: "DeepSeek", provider_type: "openai_compatible", base_url: "https://api.deepseek.example.com", api_key: key, model_name: "deepseek-chat", options: { api_style: "chat" }, kinds: ["text"], enabled: true },
      { id: "luna", name: "Luna", provider_type: "azure_openai", base_url: "https://orjur-qa-openai-swe.cognitiveservices.azure.com", api_key: key, model_name: "gpt-6-luna", options: { api_style: "responses", api_version: "2025-04-01-preview" }, kinds: ["text", "image"], enabled: true },
    ],
    defaults: { text: "deepseek", image: "luna", audio: null, video: null },
  };
  await mockApi(page, "COMPANY_ADMIN");
  await page.goto("/org/security/models");
  await expect(page.getByText("Detected from your address: the Responses API, api-version 2025-04-01-preview.")).toBeVisible();
  await expect(page.getByLabel("Deployment name")).toHaveValue("gpt-6-luna");
  // Luna is one entry with both kinds ticked, and one key
  const luna = page.getByRole("group", { name: "Luna" });
  await expect(luna.getByRole("checkbox", { name: /^Text:/ })).toBeChecked();
  await expect(luna.getByRole("checkbox", { name: /^Image:/ })).toBeChecked();
  await expect(luna.getByRole("checkbox", { name: /^Audio:/ })).not.toBeChecked();
  // defaults: DeepSeek for text, Luna for images; audio and video say nothing handles them
  await expect(page.getByRole("button", { name: /Default text model/ })).toContainText("DeepSeek");
  await expect(page.getByRole("button", { name: /Default image model/ })).toContainText("Luna");
  await expect(page.getByText("Audio: no model handles this yet.")).toBeVisible();
  // Luna becomes the text default too
  await page.getByRole("button", { name: /Default text model/ }).click();
  await page.getByRole("option", { name: "Luna" }).click();
  await page.getByLabel("Your password").fill("correct horse battery");
  await page.getByRole("button", { name: "Save AI model settings" }).click();
  await expect.poll(() => sec.modelPuts.length).toBe(1);
  const sent = sec.modelPuts[0] as { value: { defaults: Record<string, string | null> } };
  expect(sent.value.defaults).toMatchObject({ text: "luna", image: "luna" });
  await audit(page, "models, defaults");
});

test("own models only turns off the platform fallback and explains what happens", async ({ page }) => {
  sec.models = { ...sec.models, enabled: true, fallback_to_platform: true };
  await mockApi(page, "COMPANY_ADMIN");
  await page.goto("/org/security/models");
  const fallback = page.getByRole("checkbox", { name: "If my model fails, let the platform's AI do the work" });
  await expect(fallback).toBeChecked();
  await page.getByText(/Use only my own models/).click();
  await expect(fallback).not.toBeChecked();
  await expect(fallback).toBeDisabled();
  await expect(page.getByText(/that AI step is skipped with a message instead/)).toBeVisible();
});

test("the platform admin sees who uses own storage or models and can switch them off with a reason", async ({ page }) => {
  await mockApi(page, "SUPER_ADMIN");
  await page.goto("/admin?tab=enterprise");
  const table = page.getByRole("table", { name: "Organisations using their own storage or AI models" });
  await expect(table).toContainText("Acme Corporation");
  await expect(table).toContainText("Warning: failing");
  await expect(table).toContainText("Own models only");
  await audit(page, "admin enterprise");
  await page.getByRole("button", { name: "Change switches for Acme Corporation" }).click();
  const dialog = page.getByRole("dialog", { name: "Safety switches for Acme Corporation" });
  await dialog.getByRole("button", { name: "Switch storage off" }).click();
  await expect(dialog.getByRole("alert")).toContainText("Say why you are switching it off.");
  await dialog.getByLabel("Reason").fill("Abuse report 123");
  await dialog.getByRole("button", { name: "Switch storage off" }).click();
  await expect(dialog).toBeHidden();
  expect(sec.kills.at(-1)).toEqual({ storage: true, models: false, reason: "Abuse report 123" });
});
