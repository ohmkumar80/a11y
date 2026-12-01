import type { Page } from "@playwright/test";

type Card = { id: string; label: string; blurb: string; group: string; available: boolean; reason: string | null; message: string; used: number; limit: number | null };
const mk = (id: string, label: string, blurb: string, group: string, over: Partial<Card> = {}): Card => ({ id, label, blurb, group, available: true, reason: null, message: "", used: 0, limit: 200, ...over });

const BASE: Card[] = [
  mk("assessments", "Quiz Builder", "Quiz questions with answers and explanations from your own material.", "learn", { available: false, reason: "not_in_plan", message: "This tool is not part of your plan.", limit: null }),
  mk("images", "Image Studio", "Pictures from a description.", "media", { available: false, reason: "coming_soon", message: "Coming soon.", limit: null }),
  mk("text", "Writing Studio", "Drafts, summaries, emails and lessons in the tone and length you choose.", "write", { used: 12 }),
  mk("translations", "Translator", "Translate text into another language and keep its meaning and layout.", "write"),
  mk("editing", "Clarity Editor", "Improve, simplify, shorten, expand or fix text, with a plain-language option.", "write", { available: false, reason: "not_configured", message: "This tool is not set up yet. Ask your administrator to choose a model for it." }),
  mk("standards", "Standards Match", "Match learning content to the standards it supports.", "learn", { available: false, reason: "not_in_plan", message: "This tool is not part of your plan.", limit: null }),
  mk("video", "Video Studio", "Short videos from a description.", "media", { available: false, reason: "coming_soon", message: "Coming soon.", limit: null }),
  mk("accessibility", "Access Check", "Check a website or a document, fix what is found, and write alternative text for a picture.", "accessibility", { limit: null }),
  mk("audio", "Voice Studio", "Spoken audio from text.", "media", { available: false, reason: "coming_soon", message: "Coming soon.", limit: null }),
  mk("promptly", "Prompt Coach", "Turn a rough idea into a clear, reusable prompt, or improve one you already have.", "write"),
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

const M = (over: Record<string, unknown>) => ({ calls: 0, ok: 0, errors: 0, error_rate: 0, fallbacks: 0, fallback_rate: 0, own_calls: 0, tokens_in: 0, tokens_out: 0, own_tokens: 0, cost_usd: 0, cost_per_call_usd: 0, avg_latency_ms: 0, ...over });
export const costs = {
  puts: [] as Record<string, unknown>[],
  urls: [] as string[],
  report: {
    days: 30,
    total: M({ calls: 120, ok: 114, errors: 6, error_rate: 0.05, fallbacks: 9, fallback_rate: 0.0789, own_calls: 20, tokens_in: 90000, tokens_out: 30000, own_tokens: 12000, cost_usd: 4.2, avg_latency_ms: 1800, p95_latency_ms: 6200 }),
    by_task: [
      M({ task: "tool_text", calls: 70, ok: 68, errors: 2, error_rate: 0.0286, fallbacks: 1, fallback_rate: 0.0147, tokens_in: 50000, tokens_out: 20000, cost_usd: 3.1, cost_per_call_usd: 0.0456, avg_latency_ms: 2100 }),
      M({ task: "code_fix", calls: 50, ok: 46, errors: 4, error_rate: 0.08, fallbacks: 8, fallback_rate: 0.1739, own_calls: 20, own_tokens: 12000, tokens_in: 40000, tokens_out: 10000, cost_usd: 1.1, cost_per_call_usd: 0.0367, avg_latency_ms: 1400 }),
    ],
    by_model: [M({ provider: "deepseek", model: "deepseek-chat", calls: 100, ok: 96, errors: 4, error_rate: 0.04, cost_usd: 0, avg_latency_ms: 1900 }), M({ provider: "azure-openai", model: "azure-openai-gpt-6-luna", calls: 20, ok: 18, errors: 2, error_rate: 0.1, cost_usd: 4.2, cost_per_call_usd: 0.21, avg_latency_ms: 1200 })],
    by_organisation: [M({ organization_id: "11111111-1111-4111-8111-111111111111", organization: "Acme Corporation", calls: 90, cost_usd: 3.9, cost_per_call_usd: 0.0433 }), M({ organization_id: "22222222-2222-4222-8222-222222222222", organization: "Beta Co", calls: 30, cost_usd: 0.3, own_calls: 20, own_tokens: 12000 })],
    daily: [{ day: "2026-12-01", calls: 80, errors: 4, cost_usd: 3.0 }, { day: "2026-12-02", calls: 40, errors: 2, cost_usd: 1.2 }],
    tool_runs: { text: 60, translations: 8 },
    prices_missing: [{ model: "deepseek-chat", provider: "deepseek", calls: 100 }],
    prices: [{ model_id: "deepseek-chat", label: "deepseek-chat (deepseek)", input_per_1m: 0, output_per_1m: 0 }, { model_id: "azure-openai-gpt-6-luna", label: "gpt-6-luna (azure-openai)", input_per_1m: 2.5, output_per_1m: 10 }],
  } as Record<string, unknown>,
};
export function resetCosts() { costs.puts = []; costs.urls = []; }

export const orgUsage = {
  days: 30,
  total: { calls: 55, errors: 3, tokens_in: 40000, tokens_out: 12000, own_calls: 10, own_tokens: 6000 },
  by_task: [{ task: "tool_text", name: "Writing Studio", calls: 30, errors: 1, tokens: 30000 }, { task: "code_fix", name: "Code fixes", calls: 25, errors: 2, tokens: 22000 }],
  daily: [{ day: "2026-12-01", calls: 40, tokens: 40000 }, { day: "2026-12-02", calls: 15, tokens: 12000 }],
  tools: [{ id: "text", name: "Writing Studio", available: true, reason: null, used_this_month: 12, limit: 200 }, { id: "assessments", name: "Quiz Builder", available: false, reason: "not_in_plan", used_this_month: 0, limit: null }],
  people: [{ who: "ada@example.com", runs: 9 }, { who: "grace@example.com", runs: 3 }],
};

export async function mockTools(page: Page) {
  await page.route(/\/api\/org\/ai-usage(\?.*)?$/, (r) => r.fulfill({ json: orgUsage }));
  await page.route(/\/api\/admin\/ai-costs\/prices$/, (r) => { costs.puts.push(r.request().postDataJSON()); return r.fulfill({ json: { version: 2 } }); });
  await page.route(/\/api\/admin\/ai-costs\/export\.csv/, (r) => { costs.urls.push(r.request().url()); return r.fulfill({ body: "task,calls\ncode_fix,50\n", contentType: "text/csv", headers: { "content-disposition": 'attachment; filename="ai-cost-by-task-30d.csv"' } }); });
  await page.route(/\/api\/admin\/ai-costs(\?.*)?$/, (r) => r.fulfill({ json: costs.report }));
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
    const t = (id: string, label: string, built: boolean, task: string | null, model_set: boolean, plans: string[], limits: Record<string, number>) => ({ id, label, default_label: label, built, task, model_set, runs_this_month: built ? 3 : 0, entry: { ...entry(id, plans, limits), label: "" } });
    return r.fulfill({
      json: {
        plans: ["TRIAL", "STARTER", "GROWTH", "ENTERPRISE"],
        tools: [
          t("assessments", "Quiz Builder", true, "tool_assessment", false, ["ENTERPRISE"], {}),
          t("images", "Image Studio", false, null, false, ["ENTERPRISE"], {}),
          t("text", "Writing Studio", true, "tool_text", true, ["GROWTH", "ENTERPRISE"], { GROWTH: 200 }),
          t("accessibility", "Access Check", true, "alt_text", true, ["TRIAL", "STARTER", "GROWTH", "ENTERPRISE"], {}),
        ],
      },
    });
  });
}
