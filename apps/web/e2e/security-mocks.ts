import type { Page } from "@playwright/test";

const POLICY = JSON.stringify({ Version: "2012-10-17", Statement: [{ Sid: "A11yObjects", Effect: "Allow", Action: ["s3:PutObject", "s3:GetObject", "s3:DeleteObject"], Resource: "arn:aws:s3:::YOUR-BUCKET/a11y/org-1/*" }] }, null, 2);
const PREFIX = "a11y/org-1/";

const STEPS_OK = [{ name: "endpoint", ok: true }, { name: "write", ok: true }, { name: "read", ok: true }, { name: "delete", ok: true }, { name: "list", ok: true }];

export const sec = {
  eligible: true,
  connected: false,
  storageStatus: "HEALTHY" as "HEALTHY" | "FAILING",
  testResult: { ok: true, code: "ok", message: "Connected. We wrote, read and deleted a small test file.", steps: STEPS_OK, warnings: [] as string[], latency_ms: 40 } as Record<string, unknown>,
  puts: [] as Record<string, unknown>[],
  tests: [] as Record<string, unknown>[],
  disconnects: [] as Record<string, unknown>[],
  modelPuts: [] as Record<string, unknown>[],
  modelTests: [] as Record<string, unknown>[],
  modelTestResult: { ok: true, results: [{ kind: "text", ok: true, checked: "sample_call", detail: "Connected. The model answered a sample request.", sample: "ready", tokens_in: 7, tokens_out: 2, latency_ms: 120 }] } as Record<string, unknown>,
  models: { enabled: false, own_models_only: false, fallback_to_platform: false, only_tasks: [] as string[], own_models: [] as Record<string, unknown>[], defaults: { text: null, image: null, audio: null, video: null } as Record<string, string | null>, providers: [] as unknown[], models: [] as unknown[], model_order: [] as string[] },
  putError: null as null | { status: number; json: Record<string, unknown> },
  kills: [] as Record<string, unknown>[],
  killed: { storage: false, models: false, reason: "" },
};

export function resetSecurity() {
  sec.eligible = true; sec.connected = false; sec.storageStatus = "HEALTHY";
  sec.testResult = { ok: true, code: "ok", message: "Connected. We wrote, read and deleted a small test file.", steps: STEPS_OK, warnings: [], latency_ms: 40 };
  sec.puts = []; sec.tests = []; sec.disconnects = []; sec.modelPuts = []; sec.modelTests = []; sec.kills = [];
  sec.modelTestResult = { ok: true, results: [{ kind: "text", ok: true, checked: "sample_call", detail: "Connected. The model answered a sample request.", sample: "ready", tokens_in: 7, tokens_out: 2, latency_ms: 120 }] };
  sec.models = { enabled: false, own_models_only: false, fallback_to_platform: false, only_tasks: [], own_models: [], defaults: { text: null, image: null, audio: null, video: null }, providers: [], models: [], model_order: [] };
  sec.putError = null; sec.killed = { storage: false, models: false, reason: "" };
}
resetSecurity();

function storageView() {
  const label = !sec.eligible ? "Not on your plan" : !sec.connected ? "Not set up" : sec.storageStatus === "FAILING" ? "Warning: cannot reach your bucket" : "Connected and healthy";
  const state = !sec.eligible ? "not_in_plan" : !sec.connected ? "not_set_up" : sec.storageStatus === "FAILING" ? "warning" : "healthy";
  return {
    eligible: sec.eligible, state, label, connected: sec.connected, killed: false, prefix: PREFIX, policy: POLICY, files_held: sec.connected ? 3 : 0, upgrade_url: "/help",
    ...(sec.connected ? { bucket: "acme-files", aws_region: "eu-west-1", endpoint_url: null, key_hint: "6789", write_enabled: true, status: sec.storageStatus, status_since: "2026-12-02T10:00:00Z", last_test: { at: "2026-12-02T10:00:00Z", ok: true, code: "ok", message: "ok" }, last_failure: sec.storageStatus === "FAILING" ? { at: "2026-12-02T11:00:00Z", code: "access_denied_write" } : null } : {}),
  };
}

function modelsView() {
  const kinds = [...new Set(sec.models.own_models.flatMap((m) => m.kinds as string[]))];
  return {
    eligible: sec.eligible, upgrade_url: "/help", state: kinds.length && sec.models.enabled ? "healthy" : "not_set_up", label: kinds.length && sec.models.enabled ? "In use" : "Not set up",
    provider_types: ["openai", "azure_openai", "deepseek", "anthropic", "openai_compatible"],
    kinds: [{ id: "text", label: "Text" }, { id: "image", label: "Image" }, { id: "audio", label: "Audio" }, { id: "video", label: "Video" }],
    schema: { properties: { only_tasks: { items: { enum: ["code_fix", "alt_text", "doc_fix_suggest"] } } } },
    value: sec.models, usage: sec.models.own_models.length ? { [String(sec.models.own_models[0]?.id)]: { calls: 4, errors: 1, tokens: 1200 } } : {}, version: 1,
  };
}

export async function mockSecurity(page: Page) {
  await page.route(/\/api\/org\/security$/, (r) =>
    r.fulfill({
      json: {
        storage: { eligible: sec.eligible, state: storageView().state, label: storageView().label, bucket: sec.connected ? "acme-files" : null, files_held: sec.connected ? 3 : 0 },
        models: { eligible: sec.eligible, state: modelsView().state, label: modelsView().label, kinds: [...new Set(sec.models.own_models.flatMap((m) => m.kinds as string[]))], own_models_only: sec.models.own_models_only },
        data_policy: { retention_days: 30, region: "Default region", ai_on_documents: false, allow_human_review: true },
        activity: [
          { at: "2026-12-02T10:00:00Z", what: "Connected own storage (bucket acme-files)", action: "security.storage.connected", who: "admin@example.com" },
          { at: "2026-12-01T09:30:00Z", what: "Changed the data policy", action: "data_policy.changed", who: "admin@example.com" },
        ],
        upgrade_url: "/help",
      },
    }),
  );
  await page.route(/\/api\/org\/security\/storage$/, (r) => {
    if (r.request().method() === "PUT") {
      if (sec.putError) return r.fulfill({ status: sec.putError.status, json: sec.putError.json });
      const b = r.request().postDataJSON() as Record<string, unknown>;
      sec.puts.push(b);
      const ok = sec.testResult.ok === true;
      if (ok) sec.connected = true;
      return r.fulfill({ json: { saved: ok, test: sec.testResult, storage: storageView() } });
    }
    return r.fulfill({ json: storageView() });
  });
  await page.route(/\/api\/org\/security\/storage\/test$/, (r) => { sec.tests.push(r.request().postDataJSON()); return r.fulfill({ json: { test: sec.testResult, storage: storageView() } }); });
  await page.route(/\/api\/org\/security\/storage\/disconnect$/, (r) => {
    const b = r.request().postDataJSON() as Record<string, unknown>;
    sec.disconnects.push(b);
    if (b.current_password !== "correct horse battery") return r.fulfill({ status: 422, json: { detail: "That password is not correct.", field: "current_password" } });
    sec.connected = false;
    return r.fulfill({ json: { files_held: 3, storage: storageView() } });
  });
  await page.route(/\/api\/org\/security\/models$/, (r) => {
    if (r.request().method() === "PUT") {
      if (sec.putError) return r.fulfill({ status: sec.putError.status, json: sec.putError.json });
      const b = r.request().postDataJSON() as { value: typeof sec.models };
      sec.modelPuts.push(b as unknown as Record<string, unknown>);
      // The server keeps a stored key when the page sends only the placeholder, and reports it as set.
      sec.models = { ...b.value, own_models: b.value.own_models.map((m) => ({ ...m, api_key: { $secret: true, set: true, hint: "••••ABCD" } })) };
      return r.fulfill({ json: { version: 2, models: modelsView() } });
    }
    return r.fulfill({ json: modelsView() });
  });
  await page.route(/\/api\/org\/security\/models\/test$/, (r) => { sec.modelTests.push(r.request().postDataJSON()); return r.fulfill({ json: sec.modelTestResult }); });
  await page.route(/\/api\/admin\/org-security$/, (r) =>
    r.fulfill({
      json: {
        items: [
          {
            organization_id: "11111111-1111-4111-8111-111111111111", organization: "Acme Corporation",
            storage: { bucket: "acme-files", region: "eu-west-1", endpoint: null, status: "FAILING", write_enabled: true, last_test_at: "2026-12-02T10:00:00Z", last_test_ok: true, last_failure_at: "2026-12-02T11:00:00Z", last_failure_code: "access_denied_write", files: 3 },
            models: { enabled: true, kinds: ["text", "image"], own_models_only: true, calls_7d: 40, errors_7d: 2 },
            kill: sec.killed,
          },
        ],
      },
    }),
  );
  await page.route(/\/api\/admin\/org-security\/[^/]+\/kill$/, (r) => {
    const b = r.request().postDataJSON() as Record<string, unknown>;
    if ((b.storage || b.models) && !String(b.reason ?? "").trim()) return r.fulfill({ status: 422, json: { detail: "Say why you are switching it off.", field: "reason" } });
    sec.kills.push(b);
    sec.killed = { storage: !!b.storage, models: !!b.models, reason: String(b.reason ?? "") };
    return r.fulfill({ json: { version: 2 } });
  });
}
