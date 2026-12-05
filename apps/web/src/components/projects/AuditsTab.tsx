"use client";

import NextLink from "next/link";
import { useEffect, useState } from "react";
import { Button, ErrorSummary, Form, Select, StatusMessage, TextField, notify } from "@a11y/ui";
import { useForm } from "@/components/useForm";
import { del, patch, post } from "@/lib/api";
import { formatDate } from "@/lib/billing";
import { FREQUENCY_LABEL, type AuditsResponse, type Project, type Schedule } from "@/lib/projects";
import { STATUS_LABEL, isActive } from "@/lib/scans";
import { useApi } from "@/lib/useApi";
import { Section, td, th } from "./shared";

const PAGE = 25;

const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString("en-GB", { dateStyle: "long", timeStyle: "short" }) : "Not yet");

function SchedulesSection({ project, chosen }: { project: Project; chosen: string[] }) {
  const { data, reload } = useApi<{ schedules: Schedule[] }>(`/projects/${project.id}/schedules`);
  const canWork = (project.role === "manager" || project.role === "contributor") && !project.archived;
  const [name, setName] = useState("");
  const [frequency, setFrequency] = useState("weekly");
  const [start, setStart] = useState("");
  const [message, setMessage] = useState("");
  const form = useForm();
  const list = data?.schedules ?? [];
  const act = async (fn: () => Promise<{ ok: boolean; problem?: { detail: string } }>, done: string) => {
    const r = await fn();
    if (r.ok) { setMessage(done); reload(); } else setMessage(r.problem?.detail ?? "That did not work.");
  };
  return (
    <section aria-labelledby="sched-h" className="flex max-w-4xl flex-col gap-3">
      <h2 id="sched-h" className="text-xl font-bold">Scheduled audits</h2>
      <p className="text-fg-muted">Audit chosen pages again every day, week or month, and see what changed since the last time. Each run is an ordinary audit: it uses one credit for each page audited, and credits for pages that could not be audited are returned. A run that cannot start is skipped and you are told why.</p>
      <p role="status" className="min-h-6 font-semibold">{message}</p>
      {list.length === 0 ? <p>No schedules yet.</p> : (
        <div className="relative overflow-x-auto">
          <table className="w-full min-w-[44rem] border-collapse text-left">
            <caption className="a11y-sr-only">Scheduled audits of {project.name}</caption>
            <thead><tr><th scope="col" className={th}>Schedule</th><th scope="col" className={th}>Next run</th><th scope="col" className={th}>Last run</th><th scope="col" className={th}>What changed</th>{canWork && <th scope="col" className={th}>Actions</th>}</tr></thead>
            <tbody>
              {list.map((s) => (
                <tr key={s.id}>
                  <th scope="row" className={`${td} font-normal [overflow-wrap:anywhere]`}>{s.name}<span className="block text-sm text-fg-muted">{FREQUENCY_LABEL[s.frequency]}, {s.pages} {s.pages === 1 ? "page" : "pages"}{s.created_by ? `, set up by ${s.created_by}` : ""}</span></th>
                  <td className={td}>{s.enabled ? when(s.next_run_at) : "Switched off"}</td>
                  <td className={td}>
                    {s.last_run_at ? when(s.last_run_at) : "Never"}
                    {s.last_audit && <span className="block text-sm"><NextLink href={`/workspace/scan?id=${s.last_audit.id}`} className="underline underline-offset-4">Open the audit<span className="a11y-sr-only"> of {s.name}</span></NextLink>{s.last_audit.status === "RUNNING" || s.last_audit.status === "QUEUED" ? " (running)" : ""}</span>}
                  </td>
                  <td className={td}>
                    {s.last_error ? <span className="block">{s.last_audit ? "Note" : "Skipped"}: {s.last_error}</span> : null}
                    {s.changes ? `${s.changes.new} new, ${s.changes.no_longer_found} no longer found, ${s.changes.found_again} found again` : s.last_audit && !s.last_error ? "Waiting for the audit to finish" : null}
                  </td>
                  {canWork && (
                    <td className={td}>
                      <div className="flex flex-wrap gap-2">
                        <Button variant="secondary" onPress={() => void act(() => post(`/projects/${project.id}/schedules/${s.id}/run`), `An audit of ${s.name} was started.`)}>Run now<span className="a11y-sr-only"> {s.name}</span></Button>
                        <Button variant="secondary" onPress={() => void act(() => patch(`/projects/${project.id}/schedules/${s.id}`, { enabled: !s.enabled }), `${s.name} is ${s.enabled ? "switched off" : "switched on"}.`)}>{s.enabled ? "Switch off" : "Switch on"}<span className="a11y-sr-only"> {s.name}</span></Button>
                        <Button variant="secondary" onPress={() => void act(() => del(`/projects/${project.id}/schedules/${s.id}`), `${s.name} was removed.`)}>Remove<span className="a11y-sr-only"> {s.name}</span></Button>
                      </div>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {canWork && (
        <>
          <h3 className="mt-2 text-lg font-bold">New schedule</h3>
          <p className="text-fg-muted">It audits the pages chosen on the Pages tab: {chosen.length === 0 ? "none are chosen yet." : `${chosen.length} ${chosen.length === 1 ? "page is" : "pages are"} chosen.`}</p>
          <ErrorSummary errors={form.errors} />
          <Form className="flex max-w-3xl flex-wrap items-end gap-3" onSubmit={async (e) => {
            e.preventDefault();
            const ok = await form.submit(async () => {
              const r = await post(`/projects/${project.id}/schedules`, { name, frequency, page_ids: chosen, ...(start ? { first_run_at: `${start}T03:00:00Z` } : {}) });
              return r.ok ? null : { ...r.problem, field: r.problem.field ?? "name" };
            });
            if (ok) { setName(""); setStart(""); setMessage("Schedule created."); notify({ title: "Schedule created", kind: "success" }); reload(); }
          }}>
            <TextField id="field-name" label="Name" description="For example Key pages every week" value={name} onChange={setName} isRequired error={form.fieldError("name")} />
            <Select label="How often" value={frequency} onChange={(k) => setFrequency(String(k))} options={[{ id: "daily", label: FREQUENCY_LABEL.daily }, { id: "weekly", label: FREQUENCY_LABEL.weekly }, { id: "monthly", label: FREQUENCY_LABEL.monthly }]} />
            <TextField id="field-first_run_at" label="First run on (optional)" description="Runs at 03:00 UTC. Leave empty to start within the hour." type="date" value={start} onChange={setStart} error={form.fieldError("first_run_at")} />
            <Button type="submit" isPending={form.submitting} pendingLabel="Creating schedule" isDisabled={chosen.length === 0}>Create schedule</Button>
          </Form>
        </>
      )}
    </section>
  );
}

export function AuditsTab({ project, chosen }: { project: Project; chosen: string[] }) {
  const [offset, setOffset] = useState(0);
  const { data, error, reload } = useApi<AuditsResponse>(`/projects/${project.id}/audits?limit=${PAGE}&offset=${offset}`);
  const running = data?.scans.filter((s) => isActive(s.status)).length ?? 0;
  // An audit that is still running is refreshed, so people can leave and come back to see how far it got.
  useEffect(() => {
    if (!running) return;
    const t = setInterval(() => void reload(), 4000);
    return () => clearInterval(t);
  }, [running, reload]);
  if (error) return <StatusMessage>{error.detail}</StatusMessage>;
  if (!data) return <p role="status">Loading audits.</p>;
  const canAdd = project.role === "manager" || project.role === "contributor";
  // The column appears only when at least one audit has a screen reader reading, so a plan or an old project without it shows no empty column.
  const showSr = data.scans.some((s) => s.screen_reader);
  return (
    <div className="flex flex-col gap-6">
      <Section id="audits-h" title="Audits" intro={canAdd ? "Choose pages on the Pages tab and audit them, or run a quick check from the workspace and choose “Save to project” on its results." : "Audits that were saved to this project."}>
        {canAdd && <p><NextLink href="/workspace#new-scan" className="underline underline-offset-4">Run a quick check</NextLink></p>}
        <p className="max-w-3xl text-sm text-fg-muted">Failures are problems the automated tests are sure about. “To review and best practice” are items a person still needs to judge and suggestions beyond the standard. The Overview counts failures.</p>
        <p role="status">{data.total === 0 ? "No audits in this project yet." : `${data.total} ${data.total === 1 ? "audit" : "audits"}${running ? `, ${running} still running` : ""}.`}</p>
        {data.scans.length > 0 && (
          <div className="relative overflow-x-auto">
            <table className="w-full min-w-[40rem] border-collapse text-left">
              <caption className="a11y-sr-only">Audits in {project.name}, newest first</caption>
              <thead><tr><th scope="col" className={th}>Address</th><th scope="col" className={th}>Status</th><th scope="col" className={th}>Pages</th><th scope="col" className={th}>Failures</th><th scope="col" className={th}>To review and best practice</th>{showSr && <th scope="col" className={th}>Screen reader simulation</th>}<th scope="col" className={th}>Started</th><th scope="col" className={th}>Fix</th></tr></thead>
              <tbody>
                {data.scans.map((s) => (
                  <tr key={s.id}>
                    <th scope="row" className={`${td} font-normal [overflow-wrap:anywhere]`}><NextLink href={`/workspace/scan?id=${s.id}`} className="font-bold underline underline-offset-4 hover:text-accent">{s.mode === "pages" ? `${s.max_pages} chosen ${s.max_pages === 1 ? "page" : "pages"}` : s.url}</NextLink>{s.mode === "pages" && s.url ? <span className="block text-sm text-fg-muted">starting with {s.url}</span> : null}</th>
                    <td className={td}>{STATUS_LABEL[s.status]}{s.authenticated && <span className="block text-sm text-fg-muted">Signed in</span>}</td>
                    <td className={td}>{s.mode === "pages" ? `${s.pages_scanned} of ${s.max_pages}` : s.pages_scanned}</td>
                    <td className={td}>{s.status === "SUCCEEDED" ? s.failures : "Not available"}</td>
                    <td className={td}>{s.status === "SUCCEEDED" ? s.to_review + s.best_practice : "Not available"}</td>
                    {showSr && (
                      <td className={td}>
                        {s.screen_reader ? (
                          <>
                            {s.screen_reader.problems} {s.screen_reader.problems === 1 ? "problem" : "problems"}, {s.screen_reader.to_review} to review
                            {s.screen_reader.pages_failed > 0 && <span className="block text-sm text-fg-muted">{s.screen_reader.pages_failed} {s.screen_reader.pages_failed === 1 ? "page" : "pages"} not read</span>}
                          </>
                        ) : "Not available"}
                      </td>
                    )}
                    <td className={td}>{formatDate(s.created_at)}</td>
                    <td className={td}>{s.status === "SUCCEEDED" && s.failures + s.to_review > 0 ? <NextLink href={`/workspace/scan/workbench?id=${s.id}`} className="underline underline-offset-4 hover:text-accent">Fix Workbench<span className="a11y-sr-only"> for the audit started {formatDate(s.created_at)}</span></NextLink> : "Not available"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {data.total > PAGE && (
          <nav aria-label="Pages of audits" className="flex flex-wrap items-center gap-3">
            <Button variant="secondary" isDisabled={offset === 0} onPress={() => setOffset(Math.max(0, offset - PAGE))}>Previous page</Button>
            <span>Showing {offset + 1} to {Math.min(offset + PAGE, data.total)} of {data.total}</span>
            <Button variant="secondary" isDisabled={offset + PAGE >= data.total} onPress={() => setOffset(offset + PAGE)}>Next page</Button>
          </nav>
        )}
      </Section>
      <SchedulesSection project={project} chosen={chosen} />
    </div>
  );
}
