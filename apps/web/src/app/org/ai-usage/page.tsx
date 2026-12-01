"use client";

import NextLink from "next/link";
import { useState } from "react";
import { Select, StatusMessage } from "@a11y/ui";
import { Page } from "@/components/Page";
import { RequireAuth } from "@/components/RequireAuth";
import { REASON_LABEL, type ToolReason } from "@/lib/tools";
import { useApi } from "@/lib/useApi";

interface Usage {
  days: number;
  total: { calls: number; errors: number; tokens_in: number; tokens_out: number; own_calls: number; own_tokens: number };
  by_task: { task: string; name: string; calls: number; errors: number; tokens: number }[];
  daily: { day: string; calls: number; tokens: number }[];
  tools: { id: string; name: string; available: boolean; reason: ToolReason; used_this_month: number; limit: number | null }[];
  people: { who: string; runs: number }[];
}

const num = (n: number) => n.toLocaleString("en-IN");
const th = "border-b-2 border-fg p-2 text-left";
const td = "border-b border-border p-2 align-top";

function Content() {
  const [days, setDays] = useState("30");
  const u = useApi<Usage>(`/org/ai-usage?days=${days}`);
  if (u.error) return <StatusMessage>{u.error.detail}</StatusMessage>;
  if (!u.data) return <p role="status">Loading your AI usage.</p>;
  const d = u.data, t = d.total;
  const maxTokens = Math.max(1, ...d.daily.map((x) => x.tokens));
  return (
    <div className="flex flex-col gap-8">
      <section aria-labelledby="sum" className="flex max-w-3xl flex-col gap-3">
        <h2 id="sum" className="text-xl font-bold">Your use of AI</h2>
        <Select label="Period" value={days} onChange={(k) => setDays(String(k))} options={[{ id: "7", label: "Last 7 days" }, { id: "30", label: "Last 30 days" }, { id: "90", label: "Last 90 days" }]} />
        <dl className="grid grid-cols-[1fr_max-content] gap-x-6 gap-y-1" aria-label={`Totals for the last ${d.days} days`}>
          <div className="contents"><dt>AI requests</dt><dd className="font-semibold">{num(t.calls)}{t.errors ? ` (${num(t.errors)} did not succeed)` : ""}</dd></div>
          <div className="contents"><dt>Text processed (tokens, in / out)</dt><dd className="font-semibold">{num(t.tokens_in)} / {num(t.tokens_out)}</dd></div>
          <div className="contents"><dt>On your own AI account</dt><dd className="font-semibold">{t.own_calls ? `${num(t.own_calls)} requests, ${num(t.own_tokens)} tokens, billed by your provider` : "None"}</dd></div>
        </dl>
        <p className="text-sm text-fg-muted">Only totals are shown. Nothing you wrote or any answer is part of this page.</p>
      </section>

      <section aria-labelledby="tools" className="flex flex-col gap-3">
        <h2 id="tools" className="text-xl font-bold">AI tools this month</h2>
        <p className="max-w-3xl text-fg-muted">Monthly limits count from the first of the month, whatever period is shown above. See all tools in <NextLink href="/workspace/tools" className="underline">AI tools</NextLink>.</p>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[32rem] max-w-3xl border-collapse text-left">
            <caption className="a11y-sr-only">Each AI tool, its runs this month and its monthly limit</caption>
            <thead><tr><th scope="col" className={th}>Tool</th><th scope="col" className={th}>Runs this month</th><th scope="col" className={th}>Limit</th><th scope="col" className={th}>Status</th></tr></thead>
            <tbody>
              {d.tools.map((x) => (
                <tr key={x.id}>
                  <th scope="row" className={td}>{x.name}</th>
                  <td className={td}>{num(x.used_this_month)}</td>
                  <td className={td}>{x.limit === null ? "No limit" : num(x.limit)}</td>
                  <td className={td}>{x.available ? "Available" : (REASON_LABEL[x.reason ?? ""] ?? "Not available")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section aria-labelledby="work" className="flex flex-col gap-3">
        <h2 id="work" className="text-xl font-bold">By kind of work</h2>
        {d.by_task.length === 0 ? <p>No AI requests in this period.</p> : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[32rem] max-w-3xl border-collapse text-left">
              <caption className="a11y-sr-only">AI requests and tokens for each kind of work</caption>
              <thead><tr><th scope="col" className={th}>Work</th><th scope="col" className={th}>Requests</th><th scope="col" className={th}>Did not succeed</th><th scope="col" className={th}>Tokens</th></tr></thead>
              <tbody>{d.by_task.map((x) => <tr key={x.task}><th scope="row" className={td}>{x.name}</th><td className={td}>{num(x.calls)}</td><td className={td}>{num(x.errors)}</td><td className={td}>{num(x.tokens)}</td></tr>)}</tbody>
            </table>
          </div>
        )}
      </section>

      <section aria-labelledby="who" className="flex flex-col gap-3">
        <h2 id="who" className="text-xl font-bold">AI tool runs by person</h2>
        {d.people.length === 0 ? <p>No tool runs in this period.</p> : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[24rem] max-w-xl border-collapse text-left">
              <caption className="a11y-sr-only">Finished AI tool runs for each person, most first</caption>
              <thead><tr><th scope="col" className={th}>Person</th><th scope="col" className={th}>Runs</th></tr></thead>
              <tbody>{d.people.map((x) => <tr key={x.who}><th scope="row" className={td}>{x.who}</th><td className={td}>{num(x.runs)}</td></tr>)}</tbody>
            </table>
          </div>
        )}
      </section>

      <section aria-labelledby="day" className="flex flex-col gap-3">
        <h2 id="day" className="text-xl font-bold">By day</h2>
        {d.daily.length === 0 ? <p>No AI requests in this period.</p> : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[28rem] max-w-2xl border-collapse text-left">
              <caption className="a11y-sr-only">AI requests and tokens for each day</caption>
              <thead><tr><th scope="col" className={th}>Day</th><th scope="col" className={th}>Requests</th><th scope="col" className={th}>Tokens</th><th scope="col" className={th}>Compared with the busiest day</th></tr></thead>
              <tbody>
                {d.daily.map((x) => (
                  <tr key={x.day}>
                    <th scope="row" className={td}>{x.day}</th><td className={td}>{num(x.calls)}</td><td className={td}>{num(x.tokens)}</td>
                    <td className={td}><span aria-hidden="true" className="inline-block h-3 rounded-sm bg-fg" style={{ width: `${Math.max(2, Math.round((x.tokens / maxTokens) * 160))}px` }} /><span className="a11y-sr-only">{Math.round((x.tokens / maxTokens) * 100)} percent</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

export default function AiUsagePage() {
  return (
    <RequireAuth requiredRole="COMPANY_ADMIN">
      {() => (
        <Page title="AI usage" intro="How much AI your organisation has used, for what, and how far each AI tool is into its monthly limit.">
          <p><NextLink href="/org" className="underline">Back to your organisation</NextLink></p>
          <Content />
        </Page>
      )}
    </RequireAuth>
  );
}
