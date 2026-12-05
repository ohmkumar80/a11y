"use client";

import { useEffect, useState } from "react";
import { Button, StatusMessage } from "@a11y/ui";
import { Page } from "@/components/Page";
import { SeverityBadge } from "@/components/SeverityBadge";
import { download, get } from "@/lib/api";
import { formatDate } from "@/lib/billing";
import { ISSUE_STATUS_LABEL, type IssueStatus } from "@/lib/projects";
import { KIND_LABEL, formatSize, type ReportKind } from "@/lib/reports";
import { SEVERITY_LABEL, type Severity } from "@/lib/scans";

interface Shared {
  project: { name: string; url: string | null; archived: boolean; organisation: string | null };
  link: { label: string; expires_at: string };
  last_audit: { finished_at: string | null; pages: number } | null;
  issue_counts: Record<IssueStatus, number> & { open_by_severity: Record<Severity, number> };
  issues: Array<{ title: string; rule: string; criteria: string[]; severity: Severity; status: IssueStatus; pages_now: number; first_seen_at: string; last_seen_at: string }>;
  reports: Array<{ id: string; kind: ReportKind; standard: string; created_at: string; size_bytes: number | null; pages: number | null }>;
  /** Absent (null) when the latest audit has no screen reader reading. Confirmed problems only, and nothing taken from the pages. */
  screen_reader: {
    label: string; pages_read: number; pages_failed: number; pages_cut_short: number; problems: number; note: string;
    by_kind: Array<{ title: string; severity: Severity; criteria: string[]; places: number; pages: number; page_urls: string[]; pages_more: number }>;
  } | null;
  disclaimer: string;
}

const th = "border-b-2 border-fg p-2 text-left";
const td = "border-b border-border p-2 align-top";

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** The screen reader audit as a person outside the organisation sees it: confirmed problems by kind, said to be a simulation (ADR 0037). */
function SharedScreenReader({ sr }: { sr: NonNullable<Shared["screen_reader"]> }) {
  const total = sr.pages_read + sr.pages_failed;
  return (
    <section aria-labelledby="screen-reader" className="flex flex-col gap-3">
      <h2 id="screen-reader" className="text-xl font-bold">Screen reader audit</h2>
      <p className="max-w-3xl text-fg-muted">This is an {sr.label}, from the latest audit. {sr.note}</p>
      <p>
        {sr.problems === 0 ? "No screen reader problems were confirmed." : `${plural(sr.problems, "screen reader problem was", "screen reader problems were")} confirmed.`}{" "}
        The simulation read {sr.pages_read} of {plural(total, "page", "pages")}
        {sr.pages_failed > 0 ? `; ${plural(sr.pages_failed, "page", "pages")} could not be read` : ""}
        {sr.pages_cut_short > 0 ? `; ${plural(sr.pages_cut_short, "page was", "pages were")} only read in part because it is very long` : ""}.
      </p>
      {sr.by_kind.length > 0 && (
        <div className="relative overflow-x-auto">
          <table className="w-full min-w-[40rem] border-collapse text-left">
            <caption className="a11y-sr-only">Confirmed screen reader problems</caption>
            <thead><tr><th scope="col" className={th}>Problem</th><th scope="col" className={th}>Severity</th><th scope="col" className={th}>Criteria</th><th scope="col" className={th}>Places</th><th scope="col" className={th}>Pages</th></tr></thead>
            <tbody>
              {sr.by_kind.map((k) => (
                <tr key={k.title}>
                  <th scope="row" className={`${td} font-normal [overflow-wrap:anywhere]`}>{k.title}</th>
                  <td className={td}><SeverityBadge severity={k.severity} /></td>
                  <td className={td}>{k.criteria.join(", ") || "Not mapped"}</td>
                  <td className={td}>{k.places}</td>
                  <td className={td}>
                    {k.pages}
                    <ul className="mt-1 list-none p-0 text-sm text-fg-muted">
                      {k.page_urls.map((u) => <li key={u} className="[overflow-wrap:anywhere]">{u}</li>)}
                      {k.pages_more > 0 && <li>and {k.pages_more} more</li>}
                    </ul>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

/** A read-only view for someone outside the organisation. The token is in the part of the address after the #, which browsers never send to a server. */
export default function SharePage() {
  const [token, setToken] = useState<string | null | undefined>(undefined);
  const [data, setData] = useState<Shared | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState("");

  useEffect(() => { setToken(window.location.hash.slice(1) || null); }, []);
  useEffect(() => {
    if (!token) return;
    void get<Shared>(`/share/${encodeURIComponent(token)}`).then((r) => { if (r.ok) setData(r.data); else setError(r.problem.detail); });
  }, [token]);

  if (token === undefined) return <Page title="Shared audit results"><p role="status">Loading.</p></Page>;
  if (token === null) return <Page title="Shared audit results"><StatusMessage>This address has no link code in it. Use the whole link you were sent.</StatusMessage></Page>;
  if (error) return <Page title="Shared audit results"><StatusMessage>{error} Ask the person who sent it for a new link.</StatusMessage></Page>;
  if (!data) return <Page title="Shared audit results"><p role="status">Loading the results.</p></Page>;

  const c = data.issue_counts;
  const sev = c.open_by_severity;
  return (
    <Page title={data.project.name} intro={`Accessibility audit results${data.project.organisation ? ` shared by ${data.project.organisation}` : ""}. This is a read-only view. It stops working on ${formatDate(data.link.expires_at)}.`}>
      <div className="flex flex-col gap-10">
        <section aria-labelledby="summary" className="flex max-w-3xl flex-col gap-3">
          <h2 id="summary" className="text-xl font-bold">Summary</h2>
          {data.project.url && <p className="[overflow-wrap:anywhere]"><span className="font-semibold">Site:</span> {data.project.url}{data.project.archived ? " (archived)" : ""}</p>}
          <p>{data.last_audit ? `The latest audit finished on ${data.last_audit.finished_at ? formatDate(data.last_audit.finished_at) : "an unknown date"} and covered ${data.last_audit.pages} ${data.last_audit.pages === 1 ? "page" : "pages"}.` : "No audit has finished yet."}</p>
          <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            {[["Open issues", c.open], ["Fixed", c.fixed], ["Ignored", c.ignored], ["Accepted risk", c.accepted_risk]].map(([label, n]) => (
              <div key={label as string} className="flex flex-col gap-1 border-2 border-fg p-3"><dd className="order-1 font-display text-4xl font-semibold leading-none">{n}</dd><dt className="order-2 text-sm font-medium">{label}</dt></div>
            ))}
          </dl>
          <p>Open issues by severity: {(["critical", "serious", "moderate", "minor"] as Severity[]).map((s) => `${sev[s]} ${SEVERITY_LABEL[s].toLowerCase()}`).join(", ")}.</p>
          <p className="a11y-note">{data.disclaimer}</p>
        </section>

        <section aria-labelledby="issues" className="flex flex-col gap-3">
          <h2 id="issues" className="text-xl font-bold">Issues</h2>
          <p className="max-w-3xl text-fg-muted">Each problem is listed once, however many pages it is on. The status says whether it is still a problem.</p>
          {data.issues.length === 0 ? <p>No issues have been recorded.</p> : (
            <div className="relative overflow-x-auto">
              <table className="w-full min-w-[40rem] border-collapse text-left">
                <caption className="a11y-sr-only">Issues of {data.project.name}</caption>
                <thead><tr><th scope="col" className={th}>Problem</th><th scope="col" className={th}>Severity</th><th scope="col" className={th}>Status</th><th scope="col" className={th}>Pages now</th><th scope="col" className={th}>Criteria</th><th scope="col" className={th}>Last found</th></tr></thead>
                <tbody>
                  {data.issues.map((i, n) => (
                    <tr key={`${i.rule}-${n}`}>
                      <th scope="row" className={`${td} font-normal [overflow-wrap:anywhere]`}>{i.title}</th>
                      <td className={td}><SeverityBadge severity={i.severity} /></td>
                      <td className={td}>{ISSUE_STATUS_LABEL[i.status]}</td>
                      <td className={td}>{i.pages_now}</td>
                      <td className={td}>{i.criteria.join(", ") || "Not mapped"}</td>
                      <td className={td}>{formatDate(i.last_seen_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        {data.screen_reader && <SharedScreenReader sr={data.screen_reader} />}

        <section aria-labelledby="reports" className="flex flex-col gap-3">
          <h2 id="reports" className="text-xl font-bold">Reports</h2>
          <p role="status" className="min-h-6">{message}</p>
          {data.reports.length === 0 ? <p>No reports have been shared.</p> : (
            <div className="relative overflow-x-auto">
              <table className="w-full min-w-[32rem] border-collapse text-left">
                <caption className="a11y-sr-only">Reports you can download</caption>
                <thead><tr><th scope="col" className={th}>Report</th><th scope="col" className={th}>Covers</th><th scope="col" className={th}>Created</th><th scope="col" className={th}>Download</th></tr></thead>
                <tbody>
                  {data.reports.map((r) => (
                    <tr key={r.id}>
                      <th scope="row" className={`${td} font-normal`}>{KIND_LABEL[r.kind] ?? r.kind}<span className="block text-sm text-fg-muted">{r.standard.replace(/_/g, " ")}</span></th>
                      <td className={td}>{r.pages ? `${r.pages} ${r.pages === 1 ? "page" : "pages"}` : ""}</td>
                      <td className={td}>{formatDate(r.created_at)} {formatSize(r.size_bytes)}</td>
                      <td className={td}>
                        <Button variant="secondary" onPress={async () => {
                          const res = await download(`/share/${encodeURIComponent(token)}/reports/${r.id}`);
                          setMessage(res.ok ? `${KIND_LABEL[r.kind]} downloaded.` : res.problem.detail);
                        }}>Download<span className="a11y-sr-only"> {KIND_LABEL[r.kind]}, created {formatDate(r.created_at)}</span></Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>
    </Page>
  );
}
