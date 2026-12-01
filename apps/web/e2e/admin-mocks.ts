import type { Page } from "@playwright/test";
import byokSchema from "./byok-schema-fixture.json" with { type: "json" };
import settings from "./settings-fixture.json" with { type: "json" };

const org = (id: string, name: string, plan: string, status: string) => ({ id, name, plan_id: plan, status, trial_ends_at: status === "TRIALING" ? "2026-12-10T00:00:00Z" : null, active_users: 2, created_at: "2026-11-01T00:00:00Z" });

export const SUBSCRIPTION = {
  plan: { id: "TRIAL", name: "Trial" },
  status: "TRIALING",
  trial_ends_at: new Date(Date.now() + 5 * 86_400_000).toISOString(),
  seats: { used: 3, limit: 3 }, // full: exercises the warning state
  quotas: [
    { feature: "urls_monthly", enabled: true, used: 4, limit: 10 },
    { feature: "ai_code_fixes_monthly", enabled: true, used: 0, limit: null },
  ],
  coupon: null,
};

export const opsState = { healthy: false };
export const reviewAdmin = { calls: [] as string[] };
const REVIEW_OVERVIEW = {
  waiting: 2, in_review: 1, overdue: 1, finished_30d: 8, delivered_30d: 6, on_time_percent: 88, avg_elapsed_minutes: 95.5, avg_reported_minutes: 34.2,
  cost_per_hour: 600, cost_per_review: 342, cost_per_page: 18.5,
  reviewers: [
    { id: "u1", email: "asha@example.com", role: "REVIEWER", active: true, open: 1, done_30d: 5, mfa: true },
    { id: "u2", email: "ravi@example.com", role: "REVIEWER", active: false, open: 0, done_30d: 3, mfa: false },
  ],
  in_progress: [{ id: "rv7", claimed_at: "2026-11-28T08:00:00Z", due_at: "2026-11-29T08:00:00Z", reviewer: "asha@example.com" }],
};
export const docsState = { healthy: true, rescans: [] as string[], purges: 0 };
const DOCS_OVERVIEW = {
  health: { scanner: "ok", storage: "ok", regions: { default: "ok", eu: "down" } },
  by_region: [{ region: "default", files: 10, configured: true }, { region: "eu", files: 3, configured: true }, { region: "old-in", files: 1, configured: false }],
  by_status: { UPLOADED: 1, SCANNING: 0, CLEAN: 12, REJECTED: 3, FAILED: 1, DELETED: 20 },
  rejections_30d: [{ code: "encrypted", count: 2 }, { code: "malware", count: 1 }],
  stored_bytes: 73400320, expired_waiting: 4, stuck: 0,
  failed: [{ id: "doc-f1", organization: "Acme Ltd", kind: "pdf", size_bytes: 2097152, created_at: "2026-11-27T10:00:00Z", attempts: 5, why: "virus scanner unavailable" }],
};
export const overrideCalls: string[] = [];
const RUNBOOK = `# Stuck scans

## What it means
A scan has been \`RUNNING\` with no heartbeat for over **10 minutes**.

## Check
1. Is \`beat\` running? \`docker compose ps beat\`.
2. Is the system worker consuming the queue?

## Fix
1. Restart the scheduler: \`docker compose restart beat\`.
2. Wait 5 minutes and refresh this page.

## Escalate
If it is still listed after 15 minutes, escalate.
`;
const CANARIES = [
  { key: "web_scan", label: "Browser and scan engines", state: "ok", at: "2026-11-28T08:00:00Z", detail: "3 engines agree on the planted problem (axe, ibm, htmlcs)", duration_ms: 740 },
  { key: "docs_pdf", label: "Accessible PDF generation and the PDF/UA check", state: "failing", at: "2026-11-28T08:00:00Z", detail: "PDF/UA-1 failed: 7.1#3 x2", duration_ms: 2089 },
  { key: "email_smtp", label: "Mail server connection", state: "never", at: null, detail: "", duration_ms: null },
];
const STATS = { scans_24h: 42, scans_succeeded_24h: 40, reports_ready_24h: 9, emails_sent_24h: 120, webhooks_delivered_24h: 15, ai_calls_24h: 77 };
const OPS_BAD = {
  generated_at: "2026-11-28T08:05:00Z", status: "down", health: { postgres: "ok", redis: "ok" }, queues: { system: 3, web: 0, docs: 150, media: 0, mobile: 0, ai: 0 }, canaries: CANARIES, stats: STATS,
  incidents: [
    { key: "stuck_scans", severity: "critical", title: "Scans are stuck", count: 2, detail: "The stuck-scan sweeper should have failed these.", runbook: "stuck-scans" },
    { key: "failed_scans", severity: "warning", title: "Scans failed for platform reasons (24 hours)", count: 3, detail: "system_error: 2, worker_lost: 1", runbook: "failed-scans" },
    { key: "abandoned_webhooks", severity: "info", title: "Webhook deliveries given up on (24 hours)", count: 1, detail: "", runbook: "webhook-failures" },
  ],
};
const OPS_OK = { ...OPS_BAD, status: "ok", incidents: [], canaries: CANARIES.map((c) => ({ ...c, state: "ok", detail: "fine", at: "2026-11-28T08:00:00Z" })), queues: { system: 0, web: 0, docs: 0, media: 0, mobile: 0, ai: 0 } };

export const EMAIL_EVENTS = [
  { key: "scan.completed", label: "Scan finished", audience: "actor", category: "scan", required: false, variables: { url: "The address that was scanned", summary: "A short summary", scan_id: "The scan's id" }, has_link: true,
    default: { subject: "Your accessibility scan of {url} is ready", intro: "The scan of {url} has finished. {summary}", action_label: "View the results", outro: "Automated tests find only some accessibility problems." }, enabled: true, edited: false },
  { key: "auth.reset_password", label: "Reset password", audience: "user", category: "account", required: true, variables: { token: "The one-time token" }, has_link: true,
    default: { subject: "Reset your password", intro: "We received a request to reset your password.", action_label: "Choose a new password", outro: "This link works for 1 hour." }, enabled: true, edited: false },
];

const PLANS = [
  { id: "TRIAL", name: "Trial", description: "", is_public: false, is_active: true, sort_order: 0, entitlements: [{ feature_key: "seats", enabled: true, limit_value: 3 }, { feature_key: "urls_monthly", enabled: true, limit_value: 10 }], prices: [] },
  { id: "GROWTH", name: "Growth", description: "", is_public: true, is_active: true, sort_order: 2, entitlements: [{ feature_key: "seats", enabled: true, limit_value: null }], prices: [{ currency: "INR", cycle: "MONTHLY", amount_minor: 499900 }] },
];

/** Tests can flip the platform-admin MFA policy the mocked API reports. */
export const mfaState = { superAdmin: "required" as "required" | "optional" | "off" };

/** Mocks every /api/admin/* call the admin UI makes. */
export async function mockAdminApi(page: Page) {
  await page.route("**/api/admin/**", (r) => {
    const url = new URL(r.request().url());
    const p = url.pathname.replace(/^\/api/, "");
    if (p === "/admin/security/mfa") return r.fulfill({ json: { super_admin: mfaState.superAdmin, org_admin: "optional", issuer: "a11y", environment: "development" } });
    if (p === "/admin/settings/auth.mfa") return r.fulfill({ json: { key: "auth.mfa", source: "default", version: null, value: { super_admin: mfaState.superAdmin, org_admin: "optional", issuer: "a11y" } } });
    if (p.startsWith("/admin/ai/providers/") && p.endsWith("/test")) return r.fulfill({ json: { ok: true, detail: "Connected.", model_id: "m", latency_ms: 120 } });
    if (p === "/admin/coupons/bulk") {
      const b = r.request().postDataJSON() as { campaign: string; count: number };
      if (b.campaign === "Duplicate") return r.fulfill({ status: 409, json: { detail: "A campaign with that name already exists. Choose another name.", field: "campaign" } });
      return r.fulfill({ status: 201, json: { campaign: b.campaign, count: b.count, codes: Array.from({ length: b.count }, (_, i) => `WEBINAR-AB${i}CDEFG`) } });
    }
    if (p.startsWith("/admin/coupons-campaigns/") && p.endsWith("/deactivate")) return r.fulfill({ json: { deactivated: 4 } });
    if (p === "/admin/coupons-campaigns") return r.fulfill({ json: [{ campaign: "Partner webinar", codes: 25, redeemed: 3, active: 25, created_at: "2026-11-20T00:00:00Z", valid_until: null }, { campaign: "Old promo", codes: 10, redeemed: 10, active: 0, created_at: "2026-10-01T00:00:00Z", valid_until: null }] });
    const ov = /^\/admin\/tenants\/([^/]+)\/overrides(?:\/([^/]+))?$/.exec(p);
    if (ov) {
      const m = r.request().method();
      if (m === "PUT") { overrideCalls.push(`put:${ov[2]}`); return r.fulfill({ json: {} }); }
      if (m === "DELETE") { overrideCalls.push(`delete:${ov[2]}:${new URL(r.request().url()).searchParams.get("reason")}`); return r.fulfill({ status: 204, body: "" }); }
      return r.fulfill({ json: [{ feature: "urls_monthly", enabled: true, limit_value: 500, expires_at: "2027-01-31T23:59:59Z", reason: "Pilot extension", expired: false }, { feature: "byok_ai", enabled: true, limit_value: null, expires_at: null, reason: "Early access", expired: false }] });
    }
    if (p.startsWith("/admin/ops/runbooks/")) return r.fulfill({ json: { slug: p.split("/").pop(), markdown: RUNBOOK } });
    if (p === "/admin/reviews/overview") return r.fulfill({ json: REVIEW_OVERVIEW });
    if (p === "/admin/reviewers" && r.request().method() === "POST") {
      const b = r.request().postDataJSON() as { email: string; password: string };
      reviewAdmin.calls.push(`create:${b.email}`);
      if (b.password.length < 12) return r.fulfill({ status: 422, json: { detail: "Use at least 12 characters.", field: "password" } });
      return r.fulfill({ status: 201, json: { id: "u3", email: b.email } });
    }
    if (p.startsWith("/admin/reviewers/") && p.endsWith("/active")) { reviewAdmin.calls.push(`active:${p.split("/")[3]}:${(r.request().postDataJSON() as { active: boolean }).active}`); return r.fulfill({ status: 204, body: "" }); }
    if (p.startsWith("/admin/reviewers/") && p.endsWith("/password")) { reviewAdmin.calls.push(`password:${p.split("/")[3]}`); return r.fulfill({ status: 204, body: "" }); }
    if (p.startsWith("/admin/reviews/") && p.endsWith("/release")) { reviewAdmin.calls.push(`release:${p.split("/")[3]}`); return r.fulfill({ status: 204, body: "" }); }
    if (p === "/admin/documents/overview") return r.fulfill({ json: docsState.healthy ? DOCS_OVERVIEW : { ...DOCS_OVERVIEW, health: { scanner: "down", storage: "ok" }, stuck: 2 } });
    if (p === "/admin/documents/purge") { docsState.purges += 1; return r.fulfill({ json: { erased: 4, errors: 0 } }); }
    if (p.startsWith("/admin/documents/") && p.endsWith("/rescan")) { docsState.rescans.push(p.split("/")[3] ?? ""); return r.fulfill({ json: { status: "UPLOADED", queued: true } }); }
    if (p === "/admin/ops") return r.fulfill({ json: opsState.healthy ? OPS_OK : OPS_BAD });
    if (p === "/admin/notifications/preview") {
      const b = r.request().postDataJSON() as { subject: string; action_label: string };
      if (b.subject.includes("{nope}")) return r.fulfill({ status: 422, json: { detail: "Scan finished, subject: {nope} is not available here. You can use: {url}, {summary}, {scan_id}.", field: "wording" } });
      return r.fulfill({ json: { subject: b.subject || "Your accessibility scan of https://example.com/ is ready", text: "Plain text body", html: `<!doctype html><html lang="en"><head><title>t</title></head><body><h1>${b.action_label || "View the results"}</h1></body></html>`, accessibility_problems: [] } });
    }
    if (p === "/admin/notifications/test") return r.fulfill({ json: { sent_to: "ops@example.com" } });
    if (r.request().method() !== "GET") return r.fulfill({ json: {} });
    if (p === "/admin/notifications/events") return r.fulfill({ json: EMAIL_EVENTS });
    if (p === "/admin/notifications/log") return r.fulfill({ json: [{ id: "n1", event: "scan.completed", label: "Scan finished", to: "ada@example.com", state: "SENT", attempts: 1, error: null, organisation: "Acme Ltd", created_at: "2026-11-27T01:00:00Z", sent_at: "2026-11-27T01:00:05Z" }, { id: "n2", event: "quota.reached", label: "Monthly scan limit reached", to: "bo@example.com", state: "FAILED", attempts: 4, error: "ConnectionError: smtp down", organisation: "Beta Co", created_at: "2026-11-27T02:00:00Z", sent_at: null }] });
    if (p === "/admin/settings/notify.templates") return r.fulfill({ json: { key: "notify.templates", source: "default", version: null, value: { items: [] } } });
    if (p === "/admin/ai/providers") return r.fulfill({ json: [{ id: "deepseek", type: "deepseek", display_name: "DeepSeek", base_url: null, is_enabled: true, key_set: true, data_policy: { zero_retention: false, processing_regions: ["cn"] }, models: [{ id: "deepseek-chat", model_name: "deepseek-chat", capabilities: ["text", "json"], is_enabled: true }] }] });
    if (p === "/admin/ai/defaults") return r.fulfill({ json: { text: "deepseek-chat", image: null, options: { text: [{ id: "deepseek-chat", label: "deepseek-chat (DeepSeek)", capabilities: ["text"] }], image: [] } } });
    if (p === "/admin/ai/presets") return r.fulfill({ json: { presets: { deepseek: { label: "DeepSeek", needs_endpoint: false, default_model: "deepseek-chat" }, azure_openai: { label: "Azure OpenAI", needs_endpoint: true, default_model: "" } }, tasks: { code_fix: ["text"], alt_text: ["vision"] } } });
    if (p === "/admin/tenants") return r.fulfill({ json: [org("a1", "Acme Ltd", "TRIAL", "TRIALING"), org("b2", "Beta Co", "GROWTH", "ACTIVE")] });
    if (p === "/admin/trial-funnel") return r.fulfill({ json: { by_status: { TRIALING: 1, ACTIVE: 1 }, signups_last_30_days: 2, trials_ending_within_7_days: 1 } });
    if (p === "/admin/plans") return r.fulfill({ json: PLANS });
    if (p === "/admin/coupons") return r.fulfill({ json: [{ id: "c1", code: "WELCOME20", discount_type: "PERCENTAGE", discount_value: 20, valid_until: null, max_redemptions: 100, current_redemptions: 3, applicable_plan_ids: [], is_active: true }] });
    if (p === "/admin/settings") return r.fulfill({ json: settings });
    if (p.endsWith("/history")) return r.fulfill({ json: [{ version: 2, status: "published", comment: "Raise limit", created_at: "2026-11-20T00:00:00Z", published_at: "2026-11-20T00:00:00Z", restored_from: null }] });
    if (p.startsWith("/admin/settings/")) return r.fulfill({ json: { key: p.split("/").pop(), source: "global (v2)", version: 2, value: p.endsWith("ai.providers") ? { items: [{ id: "main", type: "openai", display_name: "OpenAI", base_url: null, region: null, api_key: { $secret: true, set: true, hint: "••••ab12" }, options: {}, data_policy: { zero_retention: true, processing_regions: ["us"], gov_approved: false }, is_enabled: true }] } : { length_days: 14, plan_id: "TRIAL", grace_days: 0, after_expiry: "LOCKED_READ_ONLY", reminder_days_before: [3, 1] } } });
    return r.fulfill({ status: 404, json: { detail: "not mocked" } });
  });
}

export const BYOK = {
  eligible: true, upgrade_url: "/org#plan", provider_types: ["openai", "azure_openai", "deepseek"], schema: byokSchema, version: 1,
  usage_this_month: { calls: 3, tokens: 1200 },
  value: { enabled: true, providers: [{ id: "mine", type: "deepseek", display_name: "Our DeepSeek", base_url: null, region: null, api_key: { $secret: true, set: true, hint: "••••WXYZ" }, options: {}, data_policy: { zero_retention: false, processing_regions: [], gov_approved: false }, is_enabled: true }], models: [{ id: "mine-chat", provider_id: "mine", model_name: "deepseek-chat", capabilities: ["text"], context_window: 8192, input_cost_per_1m: 0, output_cost_per_1m: 0, is_enabled: true }], model_order: ["mine-chat"], only_tasks: [], fallback_to_platform: false },
};
