"use client";

import { useEffect, useState } from "react";
import { Button, ErrorSummary, Form, Select, StatusMessage, TextField, notify } from "@a11y/ui";
import { download, put } from "@/lib/api";
import { useApi } from "@/lib/useApi";
import { useForm } from "../useForm";

interface Measures {
  calls: number; ok: number; errors: number; error_rate: number; fallbacks: number; fallback_rate: number; own_calls: number;
  tokens_in: number; tokens_out: number; own_tokens: number; cost_usd: number; cost_per_call_usd: number; avg_latency_ms: number;
}
interface Report {
  days: number;
  total: Measures & { p95_latency_ms: number };
  by_task: (Measures & { task: string })[];
  by_model: (Measures & { provider: string; model: string })[];
  by_organisation: (Measures & { organization_id: string; organization: string })[];
  daily: { day: string; calls: number; errors: number; cost_usd: number }[];
  tool_runs: Record<string, number>;
  prices_missing: { model: string; provider: string; calls: number }[];
  prices: { model_id: string; label: string; input_per_1m: number; output_per_1m: number }[];
}

const usd = (n: number) => (n >= 1 ? `$${n.toFixed(2)}` : n === 0 ? "$0" : `$${n.toFixed(4)}`);
const pct = (n: number) => `${n < 0.1 ? Math.round(n * 1000) / 10 : Math.round(n * 100)}%`;
const num = (n: number) => n.toLocaleString("en-IN");
const th = "border-b-2 border-fg p-2 text-left";
const td = "border-b border-border p-2 align-top";

function Rows<T extends Measures>({ rows, label, first }: { rows: T[]; label: (r: T) => string; first: string }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[56rem] border-collapse text-left">
        <caption className="a11y-sr-only">{first}: calls, errors, fallbacks, tokens, cost and speed</caption>
        <thead>
          <tr>{[first, "Calls", "Errors", "Fallbacks", "Tokens (in / out)", "On their own account", "Cost to us", "Cost per call", "Average time"].map((h) => <th key={h} scope="col" className={th}>{h}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              <th scope="row" className={td}>{label(r)}</th>
              <td className={td}>{num(r.calls)}</td>
              <td className={td}>{num(r.errors)} ({pct(r.error_rate)})</td>
              <td className={td}>{num(r.fallbacks)} ({pct(r.fallback_rate)})</td>
              <td className={td}>{num(r.tokens_in)} / {num(r.tokens_out)}</td>
              <td className={td}>{r.own_calls ? `${num(r.own_calls)} calls, ${num(r.own_tokens)} tokens` : "None"}</td>
              <td className={td}><strong>{usd(r.cost_usd)}</strong></td>
              <td className={td}>{r.cost_usd ? usd(r.cost_per_call_usd) : "–"}</td>
              <td className={td}>{r.avg_latency_ms ? `${(r.avg_latency_ms / 1000).toFixed(1)} s` : "–"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** What AI costs and where (plan 3.11.2 FinOps). Cost is what the platform paid: calls on an organisation's own account are
 *  shown as calls and tokens but never added to our spend. A model with no price shows a cost of $0, which is called out. */
export function AiCostsTab() {
  const [days, setDays] = useState("30");
  const rep = useApi<Report>(`/admin/ai-costs?days=${days}`);
  const [prices, setPrices] = useState<Record<string, { i: string; o: string }>>({});
  const [why, setWhy] = useState("");
  const f = useForm();
  useEffect(() => {
    if (rep.data) setPrices(Object.fromEntries(rep.data.prices.map((p) => [p.model_id, { i: String(p.input_per_1m), o: String(p.output_per_1m) }])));
  }, [rep.data]);
  if (rep.error) return <StatusMessage>{rep.error.detail}</StatusMessage>;
  if (!rep.data) return <p role="status">Loading the AI cost report.</p>;
  const d = rep.data, t = d.total;

  async function exportCsv(group: "task" | "model" | "organisation") {
    const r = await download(`/admin/ai-costs/export.csv?group=${group}&days=${days}`);
    if (!r.ok) notify({ title: r.problem.detail, kind: "error" });
  }
  const maxCost = Math.max(0.0001, ...d.daily.map((x) => x.cost_usd));

  return (
    <div className="a11y-page-body flex flex-col gap-8">
      <section aria-labelledby="costs-top" className="flex max-w-3xl flex-col gap-3">
        <h2 id="costs-top" className="text-xl font-bold">AI costs</h2>
        <Select label="Period" value={days} onChange={(k) => setDays(String(k))} options={[{ id: "7", label: "Last 7 days" }, { id: "30", label: "Last 30 days" }, { id: "90", label: "Last 90 days" }, { id: "365", label: "Last year" }]} />
        <dl className="grid grid-cols-[1fr_max-content] gap-x-6 gap-y-1" aria-label={`Totals for the last ${d.days} days`}>
          <div className="contents"><dt>Cost to us</dt><dd className="font-semibold">{usd(t.cost_usd)}</dd></div>
          <div className="contents"><dt>Calls</dt><dd className="font-semibold">{num(t.calls)} ({num(t.errors)} failed, {pct(t.error_rate)})</dd></div>
          <div className="contents"><dt>Answered by a fallback model</dt><dd className="font-semibold">{num(t.fallbacks)} ({pct(t.fallback_rate)})</dd></div>
          <div className="contents"><dt>Tokens (in / out)</dt><dd className="font-semibold">{num(t.tokens_in)} / {num(t.tokens_out)}</dd></div>
          <div className="contents"><dt>On organisations&apos; own accounts</dt><dd className="font-semibold">{num(t.own_calls)} calls, {num(t.own_tokens)} tokens, not charged to us</dd></div>
          <div className="contents"><dt>Average and slowest 5% time</dt><dd className="font-semibold">{(t.avg_latency_ms / 1000).toFixed(1)} s and {(t.p95_latency_ms / 1000).toFixed(1)} s</dd></div>
        </dl>
        {d.prices_missing.length > 0 && (
          <StatusMessage>
            <strong>Some costs are shown as $0 because the model has no price.</strong> {d.prices_missing.map((m) => `${m.model} (${m.calls} call${m.calls === 1 ? "" : "s"})`).join(", ")}. Set the prices at the end of this page.
          </StatusMessage>
        )}
      </section>

      <section aria-labelledby="by-task" className="flex flex-col gap-3">
        <h2 id="by-task" className="text-xl font-bold">By task</h2>
        <p className="max-w-3xl text-fg-muted">Each AI feature is a task. The AI tools are the tasks that start with <code>tool_</code>.{Object.keys(d.tool_runs).length > 0 && ` Finished tool runs in this period: ${Object.entries(d.tool_runs).map(([k, n]) => `${k} ${n}`).join(", ")}.`}</p>
        {d.by_task.length === 0 ? <p>No AI calls in this period.</p> : <Rows rows={d.by_task} first="Task" label={(r) => r.task} />}
        <div><Button variant="secondary" onPress={() => void exportCsv("task")}>Download by task as CSV</Button></div>
      </section>

      <section aria-labelledby="by-model" className="flex flex-col gap-3">
        <h2 id="by-model" className="text-xl font-bold">By model</h2>
        {d.by_model.length === 0 ? <p>No AI calls in this period.</p> : <Rows rows={d.by_model} first="Model" label={(r) => `${r.model} (${r.provider})`} />}
        <div><Button variant="secondary" onPress={() => void exportCsv("model")}>Download by model as CSV</Button></div>
      </section>

      <section aria-labelledby="by-org" className="flex flex-col gap-3">
        <h2 id="by-org" className="text-xl font-bold">By organisation</h2>
        <p className="max-w-3xl text-fg-muted">The biggest 100 by cost. Only totals are shown: never prompts, answers or file names.</p>
        {d.by_organisation.length === 0 ? <p>No AI calls in this period.</p> : <Rows rows={d.by_organisation} first="Organisation" label={(r) => r.organization} />}
        <div><Button variant="secondary" onPress={() => void exportCsv("organisation")}>Download by organisation as CSV</Button></div>
      </section>

      <section aria-labelledby="by-day" className="flex flex-col gap-3">
        <h2 id="by-day" className="text-xl font-bold">By day</h2>
        {d.daily.length === 0 ? <p>No AI calls in this period.</p> : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[32rem] max-w-3xl border-collapse text-left">
              <caption className="a11y-sr-only">Cost and calls for each day</caption>
              <thead><tr><th scope="col" className={th}>Day</th><th scope="col" className={th}>Calls</th><th scope="col" className={th}>Failed</th><th scope="col" className={th}>Cost to us</th><th scope="col" className={th}>Compared with the busiest day</th></tr></thead>
              <tbody>
                {d.daily.map((x) => (
                  <tr key={x.day}>
                    <th scope="row" className={td}>{x.day}</th><td className={td}>{num(x.calls)}</td><td className={td}>{num(x.errors)}</td><td className={td}>{usd(x.cost_usd)}</td>
                    <td className={td}><span aria-hidden="true" className="inline-block h-3 rounded-sm bg-fg" style={{ width: `${Math.max(2, Math.round((x.cost_usd / maxCost) * 160))}px` }} /><span className="a11y-sr-only">{Math.round((x.cost_usd / maxCost) * 100)} percent</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section aria-labelledby="prices" className="flex max-w-3xl flex-col gap-3">
        <h2 id="prices" className="text-xl font-bold">Model prices</h2>
        <p className="text-fg-muted">Dollars per million tokens, from your provider&apos;s price list. Costs above are calculated from these. They apply to calls made after you save; past rows keep the cost they were recorded with.</p>
        <ErrorSummary errors={f.errors} />
        <Form className="flex flex-col gap-4" onSubmit={async (e) => {
          e.preventDefault();
          const ok = await f.submit(async () => {
            const r = await put("/admin/ai-costs/prices", { prices: d.prices.map((p) => ({ model_id: p.model_id, input_per_1m: Number(prices[p.model_id]?.i ?? 0), output_per_1m: Number(prices[p.model_id]?.o ?? 0) })), comment: why });
            return r.ok ? null : r.problem;
          });
          if (ok) { notify({ title: "Prices saved", kind: "success" }); setWhy(""); void rep.reload(); }
        }}>
          {d.prices.length === 0 ? <p>No models yet. Add one in the AI tab.</p> : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[28rem] border-collapse text-left">
                <caption className="a11y-sr-only">Price of each model per million tokens</caption>
                <thead><tr><th scope="col" className={th}>Model</th><th scope="col" className={th}>Input $ per 1M</th><th scope="col" className={th}>Output $ per 1M</th></tr></thead>
                <tbody>
                  {d.prices.map((p) => (
                    <tr key={p.model_id}>
                      <th scope="row" className={td}>{p.label}</th>
                      <td className={td}><input type="number" min={0} step="any" aria-label={`${p.label}: input price per million tokens`} className="min-h-9 w-28 rounded-md border-2 border-fg bg-bg px-2" value={prices[p.model_id]?.i ?? ""} onChange={(ev) => setPrices({ ...prices, [p.model_id]: { i: ev.target.value, o: prices[p.model_id]?.o ?? "0" } })} /></td>
                      <td className={td}><input type="number" min={0} step="any" aria-label={`${p.label}: output price per million tokens`} className="min-h-9 w-28 rounded-md border-2 border-fg bg-bg px-2" value={prices[p.model_id]?.o ?? ""} onChange={(ev) => setPrices({ ...prices, [p.model_id]: { o: ev.target.value, i: prices[p.model_id]?.i ?? "0" } })} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <TextField id="field-comment" label="Why (for the audit log)" value={why} onChange={setWhy} isRequired />
          <div><Button type="submit" isPending={f.submitting} pendingLabel="Saving" isDisabled={d.prices.length === 0}>Save prices</Button></div>
        </Form>
      </section>
    </div>
  );
}
