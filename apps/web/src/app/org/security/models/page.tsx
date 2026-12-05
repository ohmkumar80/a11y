"use client";

import NextLink from "next/link";
import { useEffect, useRef, useState } from "react";
import { Button, Checkbox, ErrorSummary, Form, Select, StatusMessage, TextField, notify } from "@a11y/ui";
import { prepare, type Json, type Schema } from "@/components/admin/SchemaForm";
import { Page } from "@/components/Page";
import { RequireAuth } from "@/components/RequireAuth";
import { ReauthFields } from "@/components/security/ReauthFields";
import { useForm } from "@/components/useForm";
import { post, put, type User } from "@/lib/api";
import { STATUS_ICON, type AreaState } from "@/lib/security";
import { useApi } from "@/lib/useApi";

type Kind = "text" | "image" | "audio" | "video";
interface SecretView { $secret: true; set?: boolean; hint?: string | null; plaintext?: string }
interface Model { id: string; name: string; provider_type: string; base_url: string | null; api_key: SecretView; model_name: string; options: Record<string, string>; kinds: Kind[]; enabled: boolean }
type Defaults = Record<Kind, string | null>;
interface Cfg {
  enabled: boolean; own_models: Model[]; defaults: Defaults; own_models_only: boolean; only_tasks: string[]; fallback_to_platform: boolean;
  providers: unknown[]; [k: string]: unknown;
}
interface ModelsState {
  eligible: boolean; upgrade_url: string; state: AreaState; label: string;
  provider_types: string[]; kinds: { id: Kind; label: string }[];
  schema?: Schema; value?: Cfg; usage?: Record<string, { calls: number; errors: number; tokens: number }>;
}
interface KindResult { kind: Kind; ok: boolean; detail: string; checked?: string; sample?: string; tokens_in?: number; tokens_out?: number; latency_ms?: number; warning?: boolean }
interface ModelTest { ok: boolean; results: KindResult[] }

const KINDS: Kind[] = ["text", "image", "audio", "video"];

const TYPE_LABEL: Record<string, string> = {
  openai: "OpenAI", azure_openai: "Azure OpenAI", deepseek: "DeepSeek", anthropic: "Anthropic (Claude)",
  openai_compatible: "OpenAI-compatible (your own endpoint or company gateway)",
};
const KIND_HELP: Record<Kind, string> = {
  text: "Writing and fixing: code fixes, explanations, document fixes, report wording and the AI tools.",
  image: "Reading pictures: descriptions of figures, alt text and screenshots. The model must be able to see images.",
  audio: "Transcripts and captions. Used from Phase 4; you can tick it and test it now.",
  video: "Understanding video. Used from Phase 4; you can tick it and test it now.",
};
const KIND_NAME: Record<Kind, string> = { text: "Text", image: "Image", audio: "Audio", video: "Video" };
const TASK_LABEL: Record<string, string> = {
  code_fix: "Code fixes", code_fix_escalate: "Harder code fixes", code_fix_validate: "Checking code fixes", vision_audit: "Looking at screenshots",
  alt_text: "Picture descriptions", mathml: "Maths", ad_script: "Audio description scripts", vpat_narrative: "Report wording",
  focus_anomaly: "Keyboard focus checks", doc_layout: "Document layout", doc_fix_suggest: "Document fix suggestions", sr_verify: "Screen reader checks", sr_diff_summary: "Screen reader change summaries",
};
const NEEDS_ADDRESS = new Set(["openai_compatible", "azure_openai", "anthropic"]);
const HAS_STYLE = new Set(["openai", "azure_openai", "openai_compatible"]);
const STYLES = [{ id: "chat", label: "Chat Completions (most models)" }, { id: "responses", label: "Responses (newer models, /responses)" }];
const ADDRESS_HELP: Record<string, string> = {
  openai_compatible: "Required. A public HTTPS address, like https://models.example.com/v1. You can paste the full address from your provider. Private and internal addresses are refused.",
  azure_openai: "Required. Paste the address from Azure as it is, even the full one ending in /openai/responses?api-version=…. We keep the address and work out the rest.",
  anthropic: "Optional. Leave empty for Anthropic's own service, or give a public HTTPS gateway address.",
};

function ResultView({ result }: { result: ModelTest | null }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => { if (result && !result.ok) ref.current?.focus(); }, [result]);
  if (!result) return <div role="status" className="min-h-6" />;
  return (
    <div ref={ref} tabIndex={-1} role={result.ok ? "status" : "alert"} className={`flex flex-col gap-2 rounded-md border-2 p-3 ${result.ok ? "border-fg" : "border-danger"}`}>
      <p className="m-0 font-semibold">{result.ok ? "The model works for everything it is ticked for." : "The test found a problem."}</p>
      <ul className="m-0 flex list-none flex-col gap-1 p-0">
        {result.results.map((r) => (
          <li key={r.kind}>
            <span aria-hidden="true">{r.ok ? (r.warning ? "⚠ " : "✓ ") : "⚠ "}</span><strong>{KIND_NAME[r.kind]}:</strong> {r.ok ? "" : "failed. "}{r.detail}
            {r.checked === "sample_call" && <span className="block text-sm">It answered “{r.sample}” using {r.tokens_in} input and {r.tokens_out} output tokens in {r.latency_ms} ms. Billed by your provider, not by us.</span>}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Keep each kind's default pointing at a model that exists, is on and handles that kind: the one chosen if it still fits,
 *  otherwise the first that does, otherwise none. */
function fixDefaults(models: Model[], d: Defaults): Defaults {
  const out = { ...d };
  for (const k of KINDS) {
    const fits = (m: Model | undefined) => !!m && m.enabled && m.kinds.includes(k);
    const cur = models.find((m) => m.id === d[k]);
    out[k] = fits(cur) ? cur!.id : (models.find((m) => fits(m))?.id ?? null);
  }
  return out;
}

function Content({ user }: { user: User }) {
  const state = useApi<ModelsState>("/org/security/models");
  const [cfg, setCfg] = useState<Cfg | null>(null);
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [tests, setTests] = useState<Record<string, ModelTest | null>>({});
  const [testing, setTesting] = useState<string | null>(null);
  const form = useForm();
  useEffect(() => { if (state.data?.value) setCfg({ ...state.data.value, defaults: fixDefaults(state.data.value.own_models, state.data.value.defaults) }); }, [state.data]);

  if (state.error) return <StatusMessage>{state.error.detail}</StatusMessage>;
  if (!state.data) return <p role="status">Loading your AI model settings.</p>;
  const d = state.data;
  if (!d.eligible) return <StatusMessage>Using your own AI models is part of the Enterprise plan. <NextLink href={d.upgrade_url} className="underline">See plans</NextLink> or contact us to upgrade.</StatusMessage>;
  if (!cfg) return <p role="status">Loading your AI model settings.</p>;

  const saved = new Set((d.value?.own_models ?? []).map((m) => m.id));
  const tasks = ((d.schema as { properties?: { only_tasks?: { items?: { enum?: string[] } } } } | undefined)?.properties?.only_tasks?.items?.enum) ?? Object.keys(TASK_LABEL);
  const models = cfg.own_models;
  const label = (m: Model) => m.name.trim() || m.id;
  const apply = (next: Model[]) => setCfg({ ...cfg, own_models: next, defaults: fixDefaults(next, cfg.defaults) });
  const patch = (id: string, p: Partial<Model>) => apply(models.map((m) => (m.id === id ? { ...m, ...p } : m)));
  const add = () => {
    let n = models.length + 1;
    while (models.some((m) => m.id === `model-${n}`)) n += 1;
    apply([...models, { id: `model-${n}`, name: "", provider_type: "openai_compatible", base_url: "", api_key: { $secret: true }, model_name: "", options: {}, kinds: ["text"], enabled: true }]);
  };
  const toggleKind = (m: Model, k: Kind, on: boolean) => patch(m.id, { kinds: KINDS.filter((x) => (x === k ? on : m.kinds.includes(x))) });
  const idx = (id: string) => models.findIndex((m) => m.id === id);
  const fieldErr = (id: string, f: string) => form.fieldError(`own_models.${idx(id)}.${f}`);

  async function test(id: string) {
    setTesting(id); setTests({ ...tests, [id]: null });
    const r = await post<ModelTest>("/org/security/models/test", { model_id: id });
    setTesting(null);
    setTests({ ...tests, [id]: r.ok ? r.data : { ok: false, results: [{ kind: "text", ok: false, detail: r.problem.detail }] } });
  }

  return (
    <div className="flex flex-col gap-8">
      <section aria-labelledby="status" className="flex max-w-3xl flex-col gap-2 border border-border p-4">
        <h2 id="status" className="text-xl font-bold">Status</h2>
        <p className="font-semibold"><span aria-hidden="true">{STATUS_ICON[d.state]} </span>{d.label}</p>
        <p className="text-sm text-fg-muted">Your requests go to your own accounts and are billed by your provider. Keys are stored encrypted and are never shown again. Every address is checked again before each call, and only public HTTPS addresses are used.</p>
      </section>

      <ErrorSummary errors={form.errors} />
      <Form
        className="flex max-w-3xl flex-col gap-8"
        onSubmit={async (e) => {
          e.preventDefault();
          const ok = await form.submit(async () => {
            const r = await put("/org/security/models", { value: prepare(cfg as unknown as Json), current_password: password, mfa_code: code });
            return r.ok ? null : r.problem;
          });
          if (ok) { notify({ title: "Saved", description: "Your AI model settings are live.", kind: "success" }); setPassword(""); setCode(""); void state.reload(); }
        }}
      >
        <section aria-labelledby="models" className="flex flex-col gap-4">
          <h2 id="models" className="text-xl font-bold">Your models</h2>
          <p>Add each model once and tick what it can do. A model that handles text and pictures is added once, with one key.</p>
          {models.length === 0 && <p>You have not added a model yet.</p>}
          {models.map((m) => {
            const u = d.usage?.[m.id];
            const detected = m.options.api_style ? `Detected from your address: ${m.options.api_style === "responses" ? "the Responses API" : "the Chat Completions API"}${m.options.api_version ? `, api-version ${m.options.api_version}` : ""}.` : "";
            return (
              <fieldset key={m.id} className="flex flex-col gap-3 border border-border p-4">
                <legend className="px-2 text-lg font-bold">{label(m)}</legend>
                <TextField id={`field-own_models.${idx(m.id)}.name`} label="Name" description="What you call it, like DeepSeek or Luna." value={m.name} onChange={(v) => patch(m.id, { name: v })} autoComplete="off" error={fieldErr(m.id, "name")} />
                <Select label="Provider" value={m.provider_type} onChange={(v) => patch(m.id, { provider_type: String(v), base_url: "", options: {} })} options={d.provider_types.map((t) => ({ id: t, label: TYPE_LABEL[t] ?? t }))} />
                {NEEDS_ADDRESS.has(m.provider_type) && (
                  <TextField id={`field-own_models.${idx(m.id)}.base_url`} label="Endpoint address" value={m.base_url ?? ""} onChange={(v) => patch(m.id, { base_url: v, options: {} })} autoComplete="off" description={ADDRESS_HELP[m.provider_type]} error={fieldErr(m.id, "base_url")} />
                )}
                {HAS_STYLE.has(m.provider_type) && (
                  <Select label="API the model speaks" value={m.options.api_style ?? "chat"} onChange={(v) => patch(m.id, { options: { ...m.options, api_style: String(v) } })} options={STYLES} />
                )}
                {detected && <p className="m-0 text-sm" role="status">{detected}</p>}
                <TextField label="API key" type="password" autoComplete="off" value={m.api_key.plaintext ?? ""} onChange={(v) => patch(m.id, { api_key: { ...m.api_key, $secret: true, plaintext: v } })}
                  description={m.api_key.set ? `Saved${m.api_key.hint ? ` (ends in ${String(m.api_key.hint).replace(/•/g, "")})` : ""}. Leave blank to keep it. It is never shown again.` : m.provider_type === "openai_compatible" ? "Leave empty if your endpoint does not need one." : "Required. It is never shown again after saving."} error={fieldErr(m.id, "api_key")} />
                <TextField id={`field-own_models.${idx(m.id)}.model_name`} label={m.provider_type === "azure_openai" ? "Deployment name" : "Model name"} value={m.model_name} onChange={(v) => patch(m.id, { model_name: v })} autoComplete="off" isRequired error={fieldErr(m.id, "model_name")} />
                <fieldset className="flex flex-col gap-1">
                  <legend className="font-semibold">This model handles</legend>
                  {KINDS.map((k) => <Checkbox key={k} label={`${KIND_NAME[k]}: ${KIND_HELP[k]}`} isSelected={m.kinds.includes(k)} onChange={(on) => toggleKind(m, k, on)} />)}
                  {m.kinds.length === 0 && <p role="alert" className="m-0 font-semibold text-danger">Tick at least one, or remove the model.</p>}
                  {fieldErr(m.id, "kinds") && <p role="alert" className="m-0 font-semibold text-danger">{fieldErr(m.id, "kinds")}</p>}
                </fieldset>
                <Checkbox label={`Use ${label(m)}`} isSelected={m.enabled} onChange={(on) => patch(m.id, { enabled: on })} />
                {u && <p className="m-0 text-sm">This month: {u.calls} successful {u.calls === 1 ? "call" : "calls"}, {u.errors} {u.errors === 1 ? "error" : "errors"}, {u.tokens.toLocaleString("en-IN")} tokens.</p>}
                <div className="flex flex-wrap gap-3">
                  <Button variant="secondary" isPending={testing === m.id} pendingLabel={`Testing ${label(m)}`} isDisabled={!saved.has(m.id)} onPress={() => void test(m.id)}>Test {label(m)}</Button>
                  <Button variant="secondary" onPress={() => apply(models.filter((x) => x.id !== m.id))}>Remove {label(m)}</Button>
                </div>
                {!saved.has(m.id) && <p className="m-0 text-sm text-fg-muted">Save your changes first, then test it.</p>}
                <ResultView result={tests[m.id] ?? null} />
              </fieldset>
            );
          })}
          <div><Button variant="secondary" onPress={add}>Add a model</Button></div>
        </section>

        <fieldset className="flex flex-col gap-3">
          <legend className="text-xl font-bold">Default model for each kind</legend>
          <p className="text-sm text-fg-muted">The default is tried first. With one model for a kind there is nothing to choose. Your other models that handle the kind are used if the default fails.</p>
          {KINDS.map((k) => {
            const opts = models.filter((m) => m.enabled && m.kinds.includes(k)).map((m) => ({ id: m.id, label: label(m) }));
            return opts.length === 0
              ? <p key={k} className="m-0"><strong>{KIND_NAME[k]}:</strong> no model handles this yet.</p>
              : <Select key={k} label={`Default ${KIND_NAME[k].toLowerCase()} model`} value={cfg.defaults[k] ?? opts[0]?.id} onChange={(v) => setCfg({ ...cfg, defaults: { ...cfg.defaults, [k]: String(v) } })} options={opts} error={form.fieldError(`defaults.${k}`)} />;
          })}
        </fieldset>

        <fieldset className="flex flex-col gap-3">
          <legend className="text-xl font-bold">How your models are used</legend>
          <Checkbox label="Use my own AI models" isSelected={cfg.enabled} onChange={(on) => setCfg({ ...cfg, enabled: on })} />
          <Checkbox label="Use only my own models. Never use the platform's AI." isSelected={cfg.own_models_only} isDisabled={!cfg.enabled} onChange={(on) => setCfg({ ...cfg, own_models_only: on, fallback_to_platform: on ? false : cfg.fallback_to_platform })} />
          <p className="text-sm text-fg-muted">With this on, nothing is ever sent to the platform&apos;s AI. If your model cannot do some work, that AI step is skipped with a message instead.</p>
          <Checkbox label="If my model fails, let the platform's AI do the work" isSelected={cfg.fallback_to_platform} isDisabled={!cfg.enabled || cfg.own_models_only} onChange={(on) => setCfg({ ...cfg, fallback_to_platform: on })} />
          <fieldset className="flex flex-col gap-1" disabled={!cfg.enabled}>
            <legend className="font-semibold">Which work uses my models</legend>
            <p className="text-sm text-fg-muted">Choose none to use them for everything.</p>
            {tasks.map((t) => (
              <Checkbox key={t} label={TASK_LABEL[t] ?? t} isSelected={cfg.only_tasks.includes(t)} onChange={(on) => setCfg({ ...cfg, only_tasks: on ? [...cfg.only_tasks, t] : cfg.only_tasks.filter((x) => x !== t) })} />
            ))}
          </fieldset>
        </fieldset>

        <ReauthFields password={password} onPassword={setPassword} code={code} onCode={setCode} needsCode={!!user.mfa_enabled} error={form.fieldError("current_password")} codeError={form.fieldError("mfa_code")} />
        <div><Button type="submit" isPending={form.submitting} pendingLabel="Saving">Save AI model settings</Button></div>
      </Form>
      {cfg.providers.length > 0 && <p className="max-w-3xl text-sm">You also have providers set up the older way. <NextLink href="/org/ai" className="underline">Manage the older provider list</NextLink>.</p>}
    </div>
  );
}

export default function ModelsPage() {
  return (
    <RequireAuth requiredRole="COMPANY_ADMIN">
      {(user) => (
        <Page title="Your own AI models" intro="Choose which model handles each kind of input, in your own accounts.">
          <p><NextLink href="/org/security" className="underline">Back to security</NextLink></p>
          <Content user={user} />
        </Page>
      )}
    </RequireAuth>
  );
}
