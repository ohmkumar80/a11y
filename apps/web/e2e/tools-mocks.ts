import type { Page } from "@playwright/test";

type Card = { id: string; label: string; blurb: string; group: string; available: boolean; reason: string | null; message: string; used: number; limit: number | null };
const mk = (id: string, label: string, blurb: string, group: string, over: Partial<Card> = {}): Card => ({ id, label, blurb, group, available: true, reason: null, message: "", used: 0, limit: 200, ...over });

const BASE: Card[] = [
  mk("assessments", "Generate Assessments", "Quiz questions with answers and explanations from your own material.", "learn", { available: false, reason: "not_in_plan", message: "This tool is not part of your plan.", limit: null }),
  mk("images", "Generate Images", "Pictures from a description.", "media", { available: false, reason: "coming_soon", message: "Coming soon.", limit: null }),
  mk("text", "Generate Text", "Drafts, summaries, emails and lessons in the tone and length you choose.", "write", { used: 12 }),
  mk("translations", "Generate Translations", "Translate text into another language and keep its meaning and layout.", "write"),
  mk("editing", "Content Editing", "Improve, simplify, shorten, expand or fix text, with a plain-language option.", "write", { available: false, reason: "not_configured", message: "This tool is not set up yet. Ask your administrator to choose a model for it." }),
  mk("standards", "Standards Alignment", "Match learning content to the standards it supports.", "learn", { available: false, reason: "not_in_plan", message: "This tool is not part of your plan.", limit: null }),
  mk("video", "Generate Video", "Short videos from a description.", "media", { available: false, reason: "coming_soon", message: "Coming soon.", limit: null }),
  mk("accessibility", "Accessibility Service", "Check a website or a document, fix what is found, and write alternative text for a picture.", "accessibility", { limit: null }),
  mk("audio", "Generate Audio", "Spoken audio from text.", "media", { available: false, reason: "coming_soon", message: "Coming soon.", limit: null }),
  mk("promptly", "Promptly", "Turn a rough idea into a clear, reusable prompt, or improve one you already have.", "write"),
];

export const tools = {
  cards: structuredClone(BASE),
  frameworks: [{ id: "ccss", label: "Common Core State Standards (US)", verified: false }, { id: "demo", label: "Demo standards", verified: true }],
  runs: [] as Record<string, unknown>[],
  posts: [] as { tool: string; inputs: Record<string, unknown> }[],
  deleted: [] as string[],
  nextOutput: { text: "Dear parents, school reopens on Monday." } as Record<string, unknown>,
  nextError: null as null | { status: number; json: Record<string, unknown> },
  admin: null as null | { puts: Record<string, unknown>[] },
};

export function resetTools() {
  tools.cards = structuredClone(BASE);
  tools.runs = []; tools.posts = []; tools.deleted = [];
  tools.nextOutput = { text: "Dear parents, school reopens on Monday." };
  tools.nextError = null;
  tools.admin = { puts: [] };
}
resetTools();

const entry = (id: string, plans: string[], limits: Record<string, number> = {}) => ({ id, enabled: true, plans, limits: Object.entries(limits).map(([p, limit]) => ({ id: p, limit })) });

export async function mockTools(page: Page) {
  await page.route(/\/api\/tools$/, (r) => r.fulfill({ json: { enabled: true, upgrade_url: "/help", tools: tools.cards, frameworks: tools.frameworks } }));
  await page.route(/\/api\/tools\/runs(\?.*)?$/, (r) => r.fulfill({ json: { items: tools.runs } }));
  await page.route(/\/api\/tools\/runs\/[^/]+$/, (r) => {
    const id = r.request().url().split("/").pop() ?? "";
    tools.deleted.push(id);
    tools.runs = tools.runs.filter((x) => x.id !== id);
    return r.fulfill({ status: 204, body: "" });
  });
  await page.route(/\/api\/tools\/[a-z_]+\/run$/, (r) => {
    const tool = r.request().url().split("/").slice(-2)[0] ?? "";
    const body = r.request().postDataJSON() as { inputs: Record<string, unknown> };
    tools.posts.push({ tool, inputs: body.inputs });
    if (tools.nextError) return r.fulfill({ status: tools.nextError.status, json: tools.nextError.json });
    const row = { id: `run-${tools.posts.length}`, tool, status: "READY", created_at: "2026-12-02T10:00:00Z", expires_at: "2026-12-30T10:00:00Z", model_id: "m", byok: false, inputs: body.inputs, output: tools.nextOutput };
    tools.runs = [row, ...tools.runs];
    return r.fulfill({ json: { id: row.id, tool, output: tools.nextOutput, model_id: "m", byok: false, tokens_in: 20, tokens_out: 40, latency_ms: 1800, created_at: row.created_at } });
  });
  await page.route(/\/api\/admin\/ai-tools$/, (r) => {
    if (r.request().method() === "PUT") { tools.admin?.puts.push(r.request().postDataJSON()); return r.fulfill({ json: { version: 2 } }); }
    const t = (id: string, label: string, built: boolean, task: string | null, model_set: boolean, plans: string[], limits: Record<string, number>) => ({ id, label, built, task, model_set, runs_this_month: built ? 3 : 0, entry: entry(id, plans, limits) });
    return r.fulfill({
      json: {
        plans: ["TRIAL", "STARTER", "GROWTH", "ENTERPRISE"],
        tools: [
          t("assessments", "Generate Assessments", true, "tool_assessment", false, ["ENTERPRISE"], {}),
          t("images", "Generate Images", false, null, false, ["ENTERPRISE"], {}),
          t("text", "Generate Text", true, "tool_text", true, ["GROWTH", "ENTERPRISE"], { GROWTH: 200 }),
          t("accessibility", "Accessibility Service", true, "alt_text", true, ["TRIAL", "STARTER", "GROWTH", "ENTERPRISE"], {}),
        ],
      },
    });
  });
}
