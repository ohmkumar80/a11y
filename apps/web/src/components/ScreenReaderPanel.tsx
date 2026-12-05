"use client";

import { useEffect, useMemo, useState } from "react";
import { Button, Dialog, DialogTrigger, Select, StatusMessage, Table, TextArea } from "@a11y/ui";
import { SeverityBadge } from "@/components/SeverityBadge";
import { download, get, getBlobUrl, patch } from "@/lib/api";
import { pagePath } from "@/lib/scans";
import { OUTCOME_LABEL, WHY_NOT_CHECKED, decisionText, type Anomaly, type AnomalyList, type Outcome, type Reading, type ReadingPage } from "@/lib/screenReader";
import { useApi } from "@/lib/useApi";

type Filter = Outcome | "all";

/** The small picture of the element, taken during the audit. Fetched with our token, so it cannot be a plain image link. */
function Picture({ scanId, anomaly }: { scanId: string; anomaly: Anomaly }) {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    let made: string | null = null;
    let gone = false;
    void getBlobUrl(`/scans/${scanId}/anomalies/${anomaly.id}/picture`).then((r) => {
      if (!r.ok) return;
      made = r.url;
      if (gone) URL.revokeObjectURL(r.url); else setUrl(r.url);
    });
    return () => { gone = true; if (made) URL.revokeObjectURL(made); };
  }, [scanId, anomaly.id]);
  if (!url) return <p>Loading the picture.</p>;
  return <img src={url} alt={`The element on the page. ${anomaly.message}`} className="max-w-full border border-border" />;
}

/** One anomaly in full: what was spoken, what the AI said and why, the picture, and (for those who may) the decision. */
function Details({ scanId, a, canDecide, onChanged }: { scanId: string; a: Anomaly; canDecide: boolean; onChanged: (message: string) => void }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  async function decide(decision: "confirmed" | "dismissed" | "reset", close: () => void) {
    setBusy(true);
    setProblem(null);
    const r = await patch<{ updated: number }>(`/scans/${scanId}/anomalies/${a.id}/review`, { decision, note: note.trim() || null });
    setBusy(false);
    if (!r.ok) { setProblem(r.problem.detail); return; }
    const where = r.data.updated > 1 ? ` It applies to the same problem on ${r.data.updated} pages.` : "";
    onChanged(`${decision === "confirmed" ? "Marked as a problem" : decision === "dismissed" ? "Marked as not a problem" : "Back to the AI's answer"}: ${a.title}.${where}`);
    close();
  }

  return (
    <DialogTrigger>
      <Button variant="secondary" className="whitespace-nowrap">Details<span className="a11y-sr-only"> for {a.title} on {pagePath(a.url)}</span></Button>
      <Dialog title={a.title}>
        {(close) => (
          <>
            <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-4 gap-y-1">
              <dt className="font-semibold">Counts as</dt><dd>{OUTCOME_LABEL[a.outcome]}, {a.severity}</dd>
              <dt className="font-semibold">Criteria</dt><dd>{a.sc.map((c) => `WCAG ${c}`).join(", ")}</dd>
              <dt className="font-semibold">Page</dt><dd className="[overflow-wrap:anywhere]">{a.url}</dd>
              <dt className="font-semibold">Element</dt><dd><code className="[overflow-wrap:anywhere]">{a.xpath}</code></dd>
            </dl>
            <p>{a.message}</p>
            {a.spoken.length > 0 && (
              <>
                <p className="font-semibold">What the screen reader said around it</p>
                <ol className="list-decimal pl-6">{a.spoken.map((s, i) => <li key={i} className="[overflow-wrap:anywhere]">{s}</li>)}</ol>
              </>
            )}
            {a.shown && <p><span className="font-semibold">Shown on the page:</span> <span className="[overflow-wrap:anywhere]">{a.shown}</span></p>}
            <section aria-labelledby={`ai-${a.id}`} className="flex flex-col gap-1">
              <h3 id={`ai-${a.id}`} className="text-base font-semibold">How it was judged</h3>
              <p>{decisionText(a)}</p>
              {a.ai.status === "checked" && a.ai.reason && <p>{a.ai.reason}</p>}
              {a.ai.suggestion && <p><span className="font-semibold">Suggested:</span> {a.ai.suggestion}</p>}
              {a.ai.status !== "checked" && a.ai.unavailable_reason && !WHY_NOT_CHECKED[a.ai.unavailable_reason] && <p>The AI check did not run.</p>}
            </section>
            {a.has_picture && <Picture scanId={scanId} anomaly={a} />}
            {canDecide && (
              <section aria-labelledby={`dec-${a.id}`} className="flex flex-col gap-2">
                <h3 id={`dec-${a.id}`} className="text-base font-semibold">Your decision</h3>
                <p>A decision here also applies to the same problem on the other pages of this audit, and changes what the report counts.</p>
                <TextArea label="Note (optional)" value={note} onChange={setNote} rows={2} maxLength={1000} />
                {problem && <StatusMessage>{problem}</StatusMessage>}
                <div className="flex flex-wrap gap-2">
                  <Button variant="secondary" isPending={busy} onPress={() => void decide("confirmed", close)}>It is a problem</Button>
                  <Button variant="secondary" isPending={busy} onPress={() => void decide("dismissed", close)}>It is not a problem</Button>
                  {a.review.status !== "none" && a.review.status !== "needed" && <Button variant="secondary" isPending={busy} onPress={() => void decide("reset", close)}>Go back to the AI&apos;s answer</Button>}
                </div>
              </section>
            )}
          </>
        )}
      </Dialog>
    </DialogTrigger>
  );
}

/** What was spoken on one page, step by step: the screen reader log. */
function Transcript({ scanId, pages }: { scanId: string; pages: ReadingPage[] }) {
  const readable = pages.filter((p) => p.status === "OK");
  const [pageId, setPageId] = useState(readable[0]?.page_id ?? "");
  const [reading, setReading] = useState<Reading | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!pageId) return;
    setReading(null);
    setError(null);
    void get<Reading>(`/scans/${scanId}/pages/${pageId}/reading`).then((r) => (r.ok ? setReading(r.data) : setError(r.problem.detail)));
  }, [scanId, pageId]);
  if (readable.length === 0) return <p>No page could be read.</p>;
  return (
    <div className="flex flex-col gap-3">
      {readable.length > 1 && (
        <div className="max-w-xl">
          <Select label="Page" value={pageId} onChange={(k) => setPageId(String(k))}
            options={[...readable].sort((a, b) => a.url.localeCompare(b.url)).map((p) => ({ id: p.page_id, label: pagePath(p.url) }))} />
        </div>
      )}
      {error && <StatusMessage>{error}</StatusMessage>}
      {!reading && !error && <p role="status">Loading what was spoken.</p>}
      {reading && (
        <>
          <p>
            {reading.step_count} {reading.step_count === 1 ? "step" : "steps"} in reading order.
            {reading.truncated ? " The reading stopped early (a limit on steps or time), so the rest of the page was not read." : ""}
          </p>
          {/* A scrolling box must be reachable with the keyboard, so it is a labelled region that takes focus. */}
          {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- a scrollable region must be focusable so keyboard users can scroll it (axe: scrollable-region-focusable) */}
          <div role="region" aria-label="What was spoken, step by step" tabIndex={0} className="max-h-[28rem] overflow-auto border-2 border-fg bg-bg p-3">
            <ol className="flex flex-col gap-0.5 font-mono text-sm">
              {reading.steps.map((s) => (
                <li key={s.i} value={s.i + 1} className={`[overflow-wrap:anywhere] ${s.kind === "end" ? "text-fg-muted" : ""}`}>{s.phrase}</li>
              ))}
            </ol>
          </div>
        </>
      )}
    </div>
  );
}

/** The screen reader audit of a finished scan: the counts, the problems with the AI's judgement, the log, and the downloads.
 *  Shown only when the audit has readings. It is a simulation, and says so. */
export function ScreenReaderPanel({ scanId, canDecide }: { scanId: string; canDecide: boolean }) {
  const readings = useApi<{ pages: ReadingPage[] }>(`/scans/${scanId}/readings`);
  const list = useApi<AnomalyList>(readings.data?.pages.length ? `/scans/${scanId}/anomalies` : null);
  const [filter, setFilter] = useState<Filter | null>(null);
  const [announce, setAnnounce] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const counts = list.data?.counts ?? { finding: 0, needs_review: 0, dismissed: 0 };
  const shown: Filter = filter ?? (counts.needs_review > 0 ? "needs_review" : "finding");
  const rows = useMemo(() => (list.data?.anomalies ?? []).filter((a) => shown === "all" || a.outcome === shown), [list.data, shown]);

  // Not part of this plan, switched off, or the audit ran without it: nothing to show, and no empty box.
  if (!readings.data || readings.data.pages.length === 0) return null;
  const pages = readings.data.pages;
  const read = pages.filter((p) => p.status === "OK").length;

  async function save(format: "txt" | "json") {
    setBusy(format);
    setProblem(null);
    const r = await download(`/scans/${scanId}/readings/export?format=${format}`);
    setBusy(null);
    if (!r.ok) setProblem(r.problem.detail); else setAnnounce(`The screen reader log was downloaded as ${format === "txt" ? "a text file" : "a JSON file"}.`);
  }

  return (
    <section aria-labelledby="sr-h" className="flex flex-col gap-4">
      <h2 id="sr-h" className="text-xl font-bold">Screen reader audit</h2>
      <p className="max-w-3xl">
        An automated screen reader simulation read {read} of {pages.length} {pages.length === 1 ? "page" : "pages"} and checked what it said against the page. It is not a test
        with NVDA, JAWS, VoiceOver or TalkBack, and it does not replace one. Items marked &ldquo;To review&rdquo; need a person to decide; only problems are counted in the report.
      </p>
      <dl className="grid max-w-2xl gap-3 sm:grid-cols-3">
        {(["finding", "needs_review", "dismissed"] as Outcome[]).map((o) => (
          <div key={o} className="flex flex-col gap-1 border-2 border-fg bg-bg p-4">
            <dd className="order-1 font-display text-4xl font-semibold leading-none">{counts[o]}</dd>
            <dt className="order-2 text-sm font-medium">{o === "finding" ? "Problems" : o === "needs_review" ? "To review" : "Dismissed"}</dt>
          </div>
        ))}
      </dl>

      <div role="status" className="min-h-6">{announce}</div>
      {list.error && <StatusMessage>{list.error.detail}</StatusMessage>}
      <div className="max-w-sm">
        <Select label="Show" value={shown} onChange={(k) => setFilter(String(k) as Filter)}
          options={[
            { id: "needs_review", label: `To review (${counts.needs_review})` },
            { id: "finding", label: `Problems (${counts.finding})` },
            { id: "dismissed", label: `Dismissed (${counts.dismissed})` },
            { id: "all", label: "All" },
          ]} />
      </div>
      <Table<Anomaly>
        label="Screen reader problems"
        rows={rows}
        rowKey={(a) => a.id}
        emptyText={list.data ? "Nothing to show with this filter." : "Loading."}
        columns={[
          { id: "sev", header: "Severity", render: (a) => <SeverityBadge severity={a.severity} /> },
          { id: "t", header: "Problem", isRowHeader: true, render: (a) => a.title },
          { id: "c", header: "Criteria", render: (a) => a.sc.join(", ") },
          { id: "o", header: "Counts as", render: (a) => OUTCOME_LABEL[a.outcome] },
          { id: "p", header: "Page", render: (a) => <span className="block max-w-[16rem] [overflow-wrap:anywhere]" title={a.url}>{pagePath(a.url)}</span> },
          { id: "d", header: "More", render: (a) => <Details scanId={scanId} a={a} canDecide={canDecide} onChanged={(m) => { setAnnounce(m); void list.reload(); }} /> },
        ]}
      />

      <section aria-labelledby="sr-log" className="flex flex-col gap-3">
        <h3 id="sr-log" className="text-lg font-bold">Screen reader log</h3>
        <p className="max-w-3xl">What the screen reader said on each page, one step at a time, with the problems found and how each was settled. Download it to keep it or share it with the people who fix the pages.</p>
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" isPending={busy === "txt"} onPress={() => void save("txt")}>Download the log (text)</Button>
          <Button variant="secondary" isPending={busy === "json"} onPress={() => void save("json")}>Download the log (JSON)</Button>
        </div>
        {problem && <StatusMessage>{problem}</StatusMessage>}
        <Transcript scanId={scanId} pages={pages} />
      </section>
    </section>
  );
}
