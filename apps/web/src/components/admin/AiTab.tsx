"use client";

import { useEffect, useState } from "react";
import { Button, Checkbox, ErrorSummary, Form, Select, StatusMessage, Table, TextField, notify } from "@a11y/ui";
import { post, put } from "@/lib/api";
import { useApi } from "@/lib/useApi";
import { useForm } from "../useForm";
import { ProviderTest } from "../ProviderTest";

interface Provider {
  id: string; type: string; display_name: string; base_url: string | null; is_enabled: boolean; key_set: boolean;
  data_policy: { processing_regions: string[]; zero_retention: boolean };
  models: Array<{ id: string; model_name: string; capabilities: string[]; is_enabled: boolean }>;
}
interface Presets { presets: Record<string, { label: string; needs_endpoint: boolean; default_model: string }>; tasks: Record<string, string[]> }
interface QuickResult { routed_tasks: string[]; skipped: Array<{ task: string; reason: string }>; default_for: string[] }
interface Defaults { text: string | null; image: string | null; options: Record<"text" | "image", Array<{ id: string; label: string }>> }
type Kind = "text" | "image";
const KIND_NAME: Record<Kind, string> = { text: "Text", image: "Image" };
const KIND_HELP: Record<Kind, string> = { text: "writing, fixing, translating and the AI tools", image: "reading pictures: alt text and screenshots (the model must be able to see images)" };

const taskLabel = (t: string) => t.replace(/_/g, " ");

/** One default model per kind of work. A task with no model of its own uses it, so two choices here switch on every task of
 *  those kinds. A task can still be given its own model in Settings (ai.route.*). */
function DefaultModels({ onSaved }: { onSaved: () => void }) {
  const d = useApi<Defaults>("/admin/ai/defaults");
  const [text, setText] = useState<string>("");
  const [image, setImage] = useState<string>("");
  const [why, setWhy] = useState("");
  const f = useForm();
  useEffect(() => { if (d.data) { setText(d.data.text ?? ""); setImage(d.data.image ?? ""); } }, [d.data]);
  if (d.error) return <StatusMessage>{d.error.detail}</StatusMessage>;
  if (!d.data) return <p role="status">Loading the default models.</p>;
  const opts = (k: Kind) => [{ id: "", label: "None chosen" }, ...d.data!.options[k]];
  return (
    <section aria-labelledby="defaults" className="flex max-w-xl flex-col gap-3">
      <h2 id="defaults" className="text-xl font-bold">Default models</h2>
      <p className="text-fg-muted">Choose one model for text and one for pictures. Every task that has no model of its own uses the default for its kind, so you do not have to route each task. Models appear here once they are added below.</p>
      <ErrorSummary errors={f.errors} />
      <Form className="flex flex-col gap-4" onSubmit={async (e) => {
        e.preventDefault();
        const ok = await f.submit(async () => { const r = await put("/admin/ai/defaults", { text: text || null, image: image || null, comment: why }); return r.ok ? null : r.problem; });
        if (ok) { notify({ title: "Default models saved", kind: "success" }); setWhy(""); void d.reload(); onSaved(); }
      }}>
        <Select label="Default for text" value={text} onChange={(k) => setText(String(k ?? ""))} options={opts("text")} error={f.fieldError("text")} />
        <Select label="Default for pictures" value={image} onChange={(k) => setImage(String(k ?? ""))} options={opts("image")} error={f.fieldError("image")} />
        <TextField id="field-comment" label="Why (for the audit log)" value={why} onChange={setWhy} isRequired />
        <Button type="submit" isPending={f.submitting} pendingLabel="Saving">Save default models</Button>
      </Form>
    </section>
  );
}

export function AiTab() {
  const providers = useApi<Provider[]>("/admin/ai/providers");
  const presets = useApi<Presets>("/admin/ai/presets");
  const [preset, setPreset] = useState("deepseek");
  const [key, setKey] = useState("");
  const [endpoint, setEndpoint] = useState("");
  const [modelName, setModelName] = useState("");
  const [kinds, setKinds] = useState<Kind[]>(["text"]);
  const [defaultFor, setDefaultFor] = useState<Kind[]>([]);
  const [comment, setComment] = useState("");
  const [result, setResult] = useState<QuickResult | null>(null);
  const form = useForm();
  const pre = presets.data?.presets[preset];
  const toggle = (list: Kind[], k: Kind, on: boolean) => (on ? [...list.filter((x) => x !== k), k] : list.filter((x) => x !== k));

  return (
    <div className="a11y-page-body flex flex-col gap-8">
      <DefaultModels onSaved={() => void providers.reload()} />

      <section aria-labelledby="providers" className="flex flex-col gap-3">
        <h2 id="providers" className="text-xl font-bold">AI providers</h2>
        <Table<Provider>
          label="AI providers"
          rows={providers.data ?? []}
          rowKey={(p) => p.id}
          emptyText={providers.data ? "No providers yet. Use Quick add below." : "Loading providers."}
          columns={[
            { id: "name", header: "Provider", isRowHeader: true, render: (p) => `${p.display_name} (${p.type})` },
            { id: "key", header: "Key", render: (p) => (p.key_set ? "Set" : "Not set") },
            { id: "state", header: "State", render: (p) => (p.is_enabled ? "Enabled" : "Disabled") },
            { id: "data", header: "Data processed in", render: (p) => (p.data_policy.processing_regions.length ? p.data_policy.processing_regions.join(", ").toUpperCase() : "Not specified") },
            { id: "models", header: "Models", render: (p) => (p.models.length ? p.models.map((m) => `${m.model_name} (${m.capabilities.join(", ")})`).join("; ") : "None") },
            { id: "test", header: "Check", render: (p) => <ProviderTest path={`/admin/ai/providers/${p.id}/test`} name={p.display_name} /> },
          ]}
        />
        <p className="max-w-3xl text-fg-muted">Prices, fallbacks, per-plan and per-organisation routing, tiers and budgets are edited in the Settings tab (<code>ai.models</code>, <code>ai.route.*</code>). Set each model&apos;s prices there so cost reports are accurate.</p>
      </section>

      <section aria-labelledby="quick" className="flex max-w-xl flex-col gap-3">
        <h2 id="quick" className="text-xl font-bold">Quick add a provider</h2>
        <p className="text-fg-muted">Add a model once and tick what it handles. The key is stored encrypted (write-only). Adding the same provider again replaces its key. Then choose it as a default above, or tick &quot;make it the default&quot; here.</p>
        <ErrorSummary errors={form.errors} />
        {result && (
          <StatusMessage kind="success">
            Saved. {result.default_for.length ? `It is now the default for ${result.default_for.join(" and ")}.` : "It is not a default yet."}{result.routed_tasks.length ? ` Also routed for: ${result.routed_tasks.map(taskLabel).join(", ")}.` : ""}
            {result.skipped.map((s) => <span key={s.task} className="block">Skipped {taskLabel(s.task)}: {s.reason}.</span>)}
          </StatusMessage>
        )}
        <Form
          className="flex flex-col gap-4"
          onSubmit={async (e) => {
            e.preventDefault();
            setResult(null);
            const ok = await form.submit(async () => {
              const r = await post<QuickResult>("/admin/ai/quick-add", {
                preset, api_key: key, endpoint: pre?.needs_endpoint ? endpoint : null, model_name: modelName || null, kinds, make_default_for: defaultFor.filter((k) => kinds.includes(k)), comment,
              });
              if (r.ok) setResult(r.data);
              return r.ok ? null : r.problem;
            });
            if (ok) { notify({ title: "Provider saved", kind: "success" }); setKey(""); setComment(""); void providers.reload(); }
          }}
        >
          <Select label="Provider" value={preset} onChange={(k) => { setPreset(String(k)); setKinds(String(k) === "deepseek" ? ["text"] : ["text", "image"]); setDefaultFor([]); }} options={Object.entries(presets.data?.presets ?? {}).map(([id, p]) => ({ id, label: p.label }))} />
          <TextField id="field-api_key" label="API key" type="password" autoComplete="off" value={key} onChange={setKey} isRequired description="Shown only once. It is never displayed again." error={form.fieldError("api_key")} />
          {pre?.needs_endpoint && <TextField id="field-endpoint" label="Resource address" description="Paste the address from Azure as it is, even the full one ending in /openai/responses?api-version=…" value={endpoint} onChange={setEndpoint} isRequired error={form.fieldError("endpoint")} />}
          <TextField id="field-model_name" label={preset === "azure_openai" ? "Deployment name" : "Model name"} description={pre?.default_model ? `Leave empty to use ${pre.default_model}.` : "As shown in your provider's portal."} value={modelName} onChange={setModelName} isRequired={preset === "azure_openai"} error={form.fieldError("model_name")} />
          <fieldset className="flex flex-col gap-1">
            <legend className="font-semibold">This model handles</legend>
            {(["text", "image"] as Kind[]).map((k) => (
              <Checkbox key={k} label={`${KIND_NAME[k]}: ${KIND_HELP[k]}`} isSelected={kinds.includes(k)} onChange={(on) => { setKinds(toggle(kinds, k, on)); if (!on) setDefaultFor(defaultFor.filter((x) => x !== k)); }} />
            ))}
            {kinds.length === 0 && <p role="alert" className="m-0 font-semibold text-danger">Tick at least one.</p>}
          </fieldset>
          <fieldset className="flex flex-col gap-1">
            <legend className="font-semibold">Make it the default for</legend>
            <p className="text-sm text-fg-muted">Tasks with no model of their own then use it. This replaces the current default for that kind.</p>
            {(["text", "image"] as Kind[]).map((k) => (
              <Checkbox key={k} label={KIND_NAME[k]} isDisabled={!kinds.includes(k)} isSelected={defaultFor.includes(k)} onChange={(on) => setDefaultFor(toggle(defaultFor, k, on))} />
            ))}
          </fieldset>
          <TextField id="field-comment" label="Why (for the audit log)" value={comment} onChange={setComment} isRequired />
          <Button type="submit" isPending={form.submitting} pendingLabel="Saving provider">Save provider</Button>
        </Form>
      </section>
    </div>
  );
}
