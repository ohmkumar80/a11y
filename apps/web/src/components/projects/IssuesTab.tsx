"use client";

import NextLink from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { Button, ErrorSummary, Form, Select, StatusMessage, TextArea, TextField } from "@a11y/ui";
import { SeverityBadge } from "@/components/SeverityBadge";
import { useForm } from "@/components/useForm";
import { get, patch, post } from "@/lib/api";
import { formatDate } from "@/lib/billing";
import {
  ISSUE_STATUS_HELP, ISSUE_STATUS_LABEL,
  type Issue, type IssueDetail, type IssueEvent, type IssueList, type IssueStatus, type Project,
} from "@/lib/projects";
import { SEVERITY_LABEL, type Severity } from "@/lib/scans";
import { Section, td, th } from "./shared";

const PAGE = 50;
const path = (u: string) => { try { const x = new URL(u); return x.pathname + x.search || "/"; } catch { return u; } };
const SEVERITIES: Severity[] = ["critical", "serious", "moderate", "minor"];

function eventText(e: IssueEvent): string {
  const d = e.detail;
  switch (e.kind) {
    case "detected": return `First found on ${d.pages} ${d.pages === 1 ? "page" : "pages"}.`;
    case "resolved": return "No longer found on any page it was on, after those pages were audited again.";
    case "reopened": return `Found again on ${d.pages} ${d.pages === 1 ? "page" : "pages"}.`;
    case "status": return `Changed the status from ${ISSUE_STATUS_LABEL[d.from as IssueStatus] ?? d.from} to ${ISSUE_STATUS_LABEL[d.to as IssueStatus] ?? d.to}.${d.note ? ` Reason: ${d.note}` : ""}`;
    case "assigned": return d.to ? `Assigned it to ${d.to}.` : "Took the assignment away.";
    case "comment": return String(d.body ?? "");
  }
}

// --- one issue -----------------------------------------------------------------------------------------------------------------------
function IssueView({ project, issueId, canWork, onBack, onChanged }: { project: Project; issueId: string; canWork: boolean; onBack: () => void; onChanged: () => void }) {
  const [issue, setIssue] = useState<IssueDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [people, setPeople] = useState<Array<{ id: string; email: string }>>([]);
  const [status, setStatus] = useState<IssueStatus>("open");
  const [note, setNote] = useState("");
  const [assignee, setAssignee] = useState("none");
  const [comment, setComment] = useState("");
  const [message, setMessage] = useState("");
  const head = useRef<HTMLHeadingElement>(null);
  const statusForm = useForm();
  const assignForm = useForm();
  const commentForm = useForm();

  const load = useCallback(async () => {
    const r = await get<IssueDetail>(`/projects/${project.id}/issues/${issueId}`);
    if (!r.ok) { setError(r.problem.detail); return; }
    setIssue(r.data); setStatus(r.data.status); setAssignee(r.data.assignee?.id ?? "none");
  }, [project.id, issueId]);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => { if (canWork) void get<{ people: Array<{ id: string; email: string }> }>(`/projects/${project.id}/assignees`).then((r) => { if (r.ok) setPeople(r.data.people); }); }, [project.id, canWork]);
  useEffect(() => { if (issue) head.current?.focus(); }, [issue?.id]);

  if (error) return <div className="flex flex-col gap-3"><StatusMessage>{error}</StatusMessage><div><Button variant="secondary" onPress={onBack}>Back to all issues</Button></div></div>;
  if (!issue) return <p role="status">Loading the issue.</p>;
  const found = issue.pages.filter((p) => p.found);
  const gone = issue.pages.filter((p) => !p.found);
  const saved = (what: string) => { setMessage(what); void load(); onChanged(); };

  return (
    <div className="flex flex-col gap-8">
      <div><Button variant="secondary" onPress={onBack}>Back to all issues</Button></div>
      <header className="flex flex-col gap-2">
        <h2 ref={head} tabIndex={-1} className="text-2xl font-bold [overflow-wrap:anywhere]">{issue.title}</h2>
        <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1">
          <dt className="font-semibold">Severity</dt><dd><SeverityBadge severity={issue.severity} /></dd>
          <dt className="font-semibold">Status</dt><dd>{ISSUE_STATUS_LABEL[issue.status]}{issue.status_note ? `. Reason: ${issue.status_note}` : ""}</dd>
          <dt className="font-semibold">Criteria</dt><dd>{issue.criteria.join(", ") || "Not mapped to a criterion"}</dd>
          <dt className="font-semibold">Pages now</dt><dd>{issue.pages_now} of {issue.pages_ever} {issue.pages_ever === 1 ? "page" : "pages"} it has ever been found on</dd>
          <dt className="font-semibold">First found</dt><dd>{formatDate(issue.first_seen_at)}</dd>
          <dt className="font-semibold">Last found</dt><dd>{formatDate(issue.last_seen_at)}</dd>
          <dt className="font-semibold">Assigned to</dt><dd>{issue.assignee?.email ?? "Nobody"}</dd>
        </dl>
      </header>
      <p role="status" className="min-h-6 font-semibold">{message}</p>

      {canWork && (
        <div className="grid gap-8 lg:grid-cols-2">
          <Section id="status-h" title="Status">
            <ErrorSummary errors={statusForm.errors} />
            <Form className="flex flex-col gap-3" onSubmit={async (e) => {
              e.preventDefault();
              const ok = await statusForm.submit(async () => { const r = await patch(`/projects/${project.id}/issues/${issue.id}`, { status, note: note || undefined }); return r.ok ? null : r.problem; });
              if (ok) { setNote(""); saved(`Status changed to ${ISSUE_STATUS_LABEL[status]}.`); }
            }}>
              <Select label="Status" value={status} onChange={(k) => setStatus(String(k) as IssueStatus)} options={(Object.keys(ISSUE_STATUS_LABEL) as IssueStatus[]).map((s) => ({ id: s, label: ISSUE_STATUS_LABEL[s] }))} />
              <p className="text-sm text-fg-muted">{ISSUE_STATUS_HELP[status]}</p>
              <TextArea id="field-note" label={status === "ignored" || status === "accepted_risk" ? "Why (required)" : "Note (optional)"} rows={2} value={note} onChange={setNote} error={statusForm.fieldError("note")} />
              <div><Button type="submit" isPending={statusForm.submitting} pendingLabel="Saving status" isDisabled={status === issue.status}>Save status</Button></div>
            </Form>
          </Section>
          <Section id="assign-h" title="Assign">
            <ErrorSummary errors={assignForm.errors} />
            <Form className="flex flex-col gap-3" onSubmit={async (e) => {
              e.preventDefault();
              const ok = await assignForm.submit(async () => { const r = await patch(`/projects/${project.id}/issues/${issue.id}`, { assignee_id: assignee === "none" ? null : assignee }); return r.ok ? null : r.problem; });
              if (ok) saved(assignee === "none" ? "The assignment was removed." : "Assigned. They are told by email and in their notifications.");
            }}>
              <Select label="Assigned to" value={assignee} onChange={(k) => setAssignee(String(k))} options={[{ id: "none", label: "Nobody" }, ...people.map((p) => ({ id: p.id, label: p.email }))]} />
              <div><Button type="submit" variant="secondary" isPending={assignForm.submitting} pendingLabel="Saving" isDisabled={assignee === (issue.assignee?.id ?? "none")}>Save assignment</Button></div>
            </Form>
          </Section>
        </div>
      )}

      <Section id="pages-h" title="Pages">
        {found.length === 0 ? <p>It is not found on any page now.</p> : <ul className="list-disc pl-6 [overflow-wrap:anywhere]">{found.map((p) => <li key={p.url}>{path(p.url)}</li>)}</ul>}
        {gone.length > 0 && (
          <details className="border-2 border-fg p-2"><summary className="min-h-6 cursor-default font-bold">No longer found on {gone.length} {gone.length === 1 ? "page" : "pages"}</summary>
            <ul className="mt-2 list-disc pl-6 [overflow-wrap:anywhere]">{gone.map((p) => <li key={p.url}>{path(p.url)}</li>)}</ul></details>
        )}
      </Section>

      {(issue.example || issue.guidance || issue.fix) && (
        <Section id="how-h" title="How to fix it">
          {issue.guidance && (
            <>
              <p>{issue.guidance.summary}{issue.guidance.draft ? " (Draft guidance, not yet reviewed by an accessibility specialist.)" : ""}</p>
              <ol className="list-decimal pl-6">{issue.guidance.steps.map((s) => <li key={s}>{s}</li>)}</ol>
            </>
          )}
          {issue.example && (
            <div><h3 className="font-bold">An example</h3><p className="[overflow-wrap:anywhere]">On {path(issue.example.url)}{issue.example.message ? `: ${issue.example.message}` : ""}</p>
              <pre className="overflow-x-auto rounded border border-border p-2"><code>{issue.example.html}</code></pre></div>
          )}
          {issue.fix ? (
            <div>
              <h3 className="font-bold">A fix was already worked out</h3>
              <p>{issue.fix.made_at ? `Made on ${formatDate(issue.fix.made_at)}. ` : ""}It was checked when it was made; check that it still fits the element today. Showing it again costs no credit.</p>
              <pre className="overflow-x-auto rounded border border-border p-2"><code>{issue.fix.fixed_html}</code></pre>
              <NextLink href={`/workspace/scan/workbench?id=${issue.fix.scan_id}`} className="underline underline-offset-4">Open it in the Fix Workbench</NextLink>
            </div>
          ) : issue.example && (
            <p><NextLink href={`/workspace/scan/workbench?id=${issue.example.scan_id}`} className="underline underline-offset-4">Ask for a checked fix in the Fix Workbench</NextLink></p>
          )}
        </Section>
      )}

      <Section id="history-h" title="History and comments">
        {canWork && (
          <>
            <ErrorSummary errors={commentForm.errors} />
            <Form className="flex flex-col gap-3" onSubmit={async (e) => {
              e.preventDefault();
              const ok = await commentForm.submit(async () => { const r = await post(`/projects/${project.id}/issues/${issue.id}/comments`, { body: comment }); return r.ok ? null : { ...r.problem, field: "body" }; });
              if (ok) { setComment(""); saved("Comment added. The assignee and earlier commenters are told."); }
            }}>
              <TextArea id="field-body" label="Add a comment" rows={3} value={comment} onChange={setComment} error={commentForm.fieldError("body")} />
              <div><Button type="submit" variant="secondary" isPending={commentForm.submitting} pendingLabel="Adding comment" isDisabled={!comment.trim()}>Add comment</Button></div>
            </Form>
          </>
        )}
        <ol className="flex flex-col gap-3">
          {issue.events.map((e) => (
            <li key={e.id} className="border-b border-border pb-2">
              <span className="font-semibold">{e.actor ?? "The audit"}</span>{e.kind === "comment" ? " wrote:" : ""}{" "}
              <span className="[overflow-wrap:anywhere]">{e.kind === "comment" ? <span className="block whitespace-pre-wrap">{eventText(e)}</span> : eventText(e)}</span>
              <span className="block text-sm text-fg-muted">{new Date(e.at).toLocaleString("en-GB", { dateStyle: "long", timeStyle: "short" })}</span>
            </li>
          ))}
        </ol>
      </Section>
    </div>
  );
}

// --- the list -----------------------------------------------------------------------------------------------------------------------------
export function IssuesTab({ project, initialIssue }: { project: Project; initialIssue: string | null }) {
  const [openId, setOpenId] = useState<string | null>(initialIssue);
  const [status, setStatus] = useState("active");
  const [severity, setSeverity] = useState("all");
  const [assignee, setAssignee] = useState("any");
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<IssueList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const listHead = useRef<HTMLHeadingElement>(null);
  const canWork = (project.role === "manager" || project.role === "contributor") && !project.archived;

  useEffect(() => { const t = setTimeout(() => { setSearch(q); setOffset(0); }, 300); return () => clearTimeout(t); }, [q]);
  useEffect(() => {
    const qs = new URLSearchParams({ limit: String(PAGE), offset: String(offset) });
    if (status !== "all") qs.set("status", status);
    if (severity !== "all") qs.set("severity", severity);
    if (assignee === "me" || assignee === "none") qs.set("assignee", assignee);
    if (search) qs.set("q", search);
    let live = true;
    void get<IssueList>(`/projects/${project.id}/issues?${qs}`).then((r) => { if (!live) return; if (r.ok) { setData(r.data); setError(null); } else setError(r.problem.detail); });
    return () => { live = false; };
  }, [project.id, status, severity, assignee, search, offset, version]);

  if (openId) {
    return <IssueView project={project} issueId={openId} canWork={canWork} onChanged={() => setVersion((v) => v + 1)}
      onBack={() => { setOpenId(null); setTimeout(() => listHead.current?.focus(), 0); }} />;
  }
  if (error) return <StatusMessage>{error}</StatusMessage>;
  if (!data) return <p role="status">Loading issues.</p>;
  const c = data.counts;
  const la = data.last_audit;
  const options = [
    { id: "active", label: `Open (${c.open})` }, { id: "fixed", label: `Fixed (${c.fixed})` }, { id: "ignored", label: `Ignored (${c.ignored})` },
    { id: "accepted_risk", label: `Accepted risk (${c.accepted_risk})` }, { id: "all", label: `All (${c.all})` },
  ];
  const filtered = status !== "active" || severity !== "all" || assignee !== "any" || !!search;
  return (
    <div className="flex flex-col gap-6">
      <Section id="issues-h" title="Issues" intro="Each problem on the site is listed once, however many pages it is on and however many audits have found it. Its status and its history carry from one audit to the next.">
        <h3 ref={listHead} tabIndex={-1} className="a11y-sr-only">Issue list</h3>
        {(la.detected || la.resolved || la.reopened) ? (
          <p className="a11y-note max-w-3xl">In the latest audit: {la.detected ?? 0} new, {la.resolved ?? 0} no longer found, {la.reopened ?? 0} found again.</p>
        ) : c.all === 0 ? <p>No issues yet. They appear after the first audit in this project.</p> : null}
        <div className="grid max-w-5xl gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <TextField label="Search" description="The problem or its rule" type="search" value={q} onChange={setQ} />
          <Select label="Show" value={status} onChange={(k) => { setStatus(String(k)); setOffset(0); }} options={options} />
          <Select label="Severity" value={severity} onChange={(k) => { setSeverity(String(k)); setOffset(0); }} options={[{ id: "all", label: "All" }, ...SEVERITIES.map((s) => ({ id: s, label: SEVERITY_LABEL[s] }))]} />
          <Select label="Assigned to" value={assignee} onChange={(k) => { setAssignee(String(k)); setOffset(0); }} options={[{ id: "any", label: "Anyone" }, { id: "me", label: `Me (${c.mine})` }, { id: "none", label: "Nobody" }]} />
        </div>
        <p role="status">{data.total === 0 ? (filtered ? "No issues match." : "No issues to show.") : `${data.total} ${data.total === 1 ? "issue" : "issues"}${filtered ? " match" : ""}.`}</p>
        {data.issues.length > 0 && (
          <div className="relative overflow-x-auto">
            <table className="w-full min-w-[44rem] border-collapse text-left">
              <caption className="a11y-sr-only">Issues of {project.name}</caption>
              <thead><tr><th scope="col" className={th}>Problem</th><th scope="col" className={th}>Severity</th><th scope="col" className={th}>Status</th><th scope="col" className={th}>Pages now</th><th scope="col" className={th}>Assigned to</th><th scope="col" className={th}>Last found</th></tr></thead>
              <tbody>
                {data.issues.map((i: Issue) => (
                  <tr key={i.id}>
                    <th scope="row" className={`${td} font-normal [overflow-wrap:anywhere]`}>
                      <button type="button" className="min-h-6 text-left font-bold underline underline-offset-4 hover:text-accent" onClick={() => setOpenId(i.id)}>{i.title}<span className="a11y-sr-only"> (open the issue)</span></button>
                    </th>
                    <td className={td}><SeverityBadge severity={i.severity} /></td>
                    <td className={td}>{ISSUE_STATUS_LABEL[i.status]}</td>
                    <td className={td}>{i.pages_now}</td>
                    <td className={`${td} [overflow-wrap:anywhere]`}>{i.assignee?.email ?? "Nobody"}</td>
                    <td className={td}>{formatDate(i.last_seen_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {data.total > PAGE && (
          <nav aria-label="Pages of issues" className="flex flex-wrap items-center gap-3">
            <Button variant="secondary" isDisabled={offset === 0} onPress={() => setOffset(Math.max(0, offset - PAGE))}>Previous page</Button>
            <span>Showing {offset + 1} to {Math.min(offset + PAGE, data.total)} of {data.total}</span>
            <Button variant="secondary" isDisabled={offset + PAGE >= data.total} onPress={() => setOffset(offset + PAGE)}>Next page</Button>
          </nav>
        )}
      </Section>
    </div>
  );
}
