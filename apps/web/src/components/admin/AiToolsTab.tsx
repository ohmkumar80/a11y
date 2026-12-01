"use client";

import NextLink from "next/link";
import { useEffect, useState } from "react";
import { Button, StatusMessage, notify } from "@a11y/ui";
import { put } from "@/lib/api";
import { useApi } from "@/lib/useApi";

interface Entry { id: string; label: string; enabled: boolean; plans: string[]; limits: { id: string; limit: number }[] }
interface ToolRow { id: string; label: string; default_label: string; built: boolean; task: string | null; model_set: boolean; runs_this_month: number; entry: Entry }
interface State { plans: string[]; tools: ToolRow[] }

const cell = "border-b border-border p-2 align-top";
const box = "size-6 accent-[var(--color-accent)]";

/** Which plans get which AI tool, and how many runs a month. One setting (tools.catalog), so it is versioned, audited and can
 *  be rolled back. A single organisation can be given a different set in Settings (organisation scope). */
export function AiToolsTab() {
  const state = useApi<State>("/admin/ai-tools");
  const [entries, setEntries] = useState<Entry[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => { if (state.data) setEntries(state.data.tools.map((t) => structuredClone(t.entry))); }, [state.data]);
  if (state.error) return <StatusMessage>{state.error.detail}</StatusMessage>;
  if (!state.data || !entries) return <p role="status">Loading the AI tools settings.</p>;
  const d = state.data;
  const edit = (id: string, fn: (e: Entry) => void) => setEntries(entries.map((e) => { if (e.id !== id) return e; const c = structuredClone(e); fn(c); return c; }));

  async function save() {
    setBusy(true); setError("");
    const r = await put<{ version: number }>("/admin/ai-tools", { items: entries });
    setBusy(false);
    if (!r.ok) { setError(r.problem.detail); return; }
    notify({ title: "Saved", description: "The new plan settings apply from the next request.", kind: "success" });
    void state.reload();
  }

  return (
    <div className="a11y-page-body flex flex-col gap-6">
      <section aria-labelledby="tools-intro" className="flex max-w-3xl flex-col gap-2">
        <h2 id="tools-intro" className="text-xl font-bold">AI tools by plan</h2>
        <p>Choose which plans may use each tool and how many times a month. Leave a limit empty for unlimited. A tool a plan does not include is still shown to its users, marked as not part of their plan.</p>
        <p className="text-fg-muted">Each tool needs a model. Choose one in the <NextLink href="/admin?tab=ai" className="underline">AI tab</NextLink> (the tasks start with <code>tool_</code>; Accessibility Service uses <code>alt_text</code>). To give one organisation a different set, or to add a catalogue of standards codes, use the Settings tab: <code>tools.catalog</code> and <code>tools.standards</code>.</p>
      </section>
      {error && <p role="alert" className="font-semibold text-danger">{error}</p>}
      <div className="overflow-x-auto">
        <table className="w-full min-w-[56rem] border-collapse text-left">
          <caption className="a11y-sr-only">AI tools, their model, and the plans that may use them</caption>
          <thead>
            <tr>
              <th scope="col" className="border-b-2 border-fg p-2">Tool</th>
              <th scope="col" className="border-b-2 border-fg p-2">Name shown to people<span className="block text-xs font-normal text-fg-muted">empty uses the built-in name</span></th>
              <th scope="col" className="border-b-2 border-fg p-2">Model</th>
              <th scope="col" className="border-b-2 border-fg p-2">On</th>
              {d.plans.map((p) => <th key={p} scope="col" className="border-b-2 border-fg p-2">{p.charAt(0) + p.slice(1).toLowerCase()}<span className="block text-xs font-normal text-fg-muted">allowed, runs a month</span></th>)}
            </tr>
          </thead>
          <tbody>
            {d.tools.map((t) => {
              const e = entries.find((x) => x.id === t.id)!;
              return (
                <tr key={t.id}>
                  <th scope="row" className={cell}>{t.default_label}<span className="block text-xs font-normal text-fg-muted">{t.built ? `${t.runs_this_month} run${t.runs_this_month === 1 ? "" : "s"} this month` : "Not built yet"}</span></th>
                  <td className={cell}>
                    <input type="text" maxLength={40} className="min-h-9 w-44 rounded-md border-2 border-fg bg-bg px-2" aria-label={`${t.default_label}: name shown to people`} placeholder={t.default_label}
                      value={e.label ?? ""} onChange={(ev) => edit(t.id, (c) => { c.label = ev.target.value; })} />
                  </td>
                  <td className={cell}>{!t.built ? "Not built yet" : t.task === "alt_text" ? "Uses the alt_text model" : t.model_set ? <><span aria-hidden="true">✓ </span>Set</> : <><span aria-hidden="true">⚠ </span>Not set</>}</td>
                  <td className={cell}>
                    <input type="checkbox" className={box} aria-label={`${t.default_label}: switched on`} checked={e.enabled} disabled={!t.built} onChange={(ev) => edit(t.id, (c) => { c.enabled = ev.target.checked; })} />
                  </td>
                  {d.plans.map((p) => {
                    const allowed = e.plans.includes(p);
                    const lim = e.limits.find((l) => l.id === p)?.limit;
                    return (
                      <td key={p} className={cell}>
                        <div className="flex items-center gap-2">
                          <input type="checkbox" className={box} aria-label={`${t.default_label}: allowed on ${p}`} checked={allowed} disabled={!t.built}
                            onChange={(ev) => edit(t.id, (c) => { c.plans = ev.target.checked ? [...c.plans, p] : c.plans.filter((x) => x !== p); })} />
                          <input type="number" min={0} aria-label={`${t.default_label}: runs a month on ${p}, empty for unlimited`} placeholder="∞" disabled={!t.built || !allowed}
                            className="min-h-9 w-20 rounded-md border-2 border-fg bg-bg px-2" value={lim ?? ""}
                            onChange={(ev) => edit(t.id, (c) => { c.limits = c.limits.filter((l) => l.id !== p); if (ev.target.value !== "") c.limits.push({ id: p, limit: Number(ev.target.value) }); })} />
                        </div>
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div><Button onPress={() => void save()} isPending={busy} pendingLabel="Saving">Save AI tools settings</Button></div>
    </div>
  );
}
