"use client";

import NextLink from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Button, Dialog, StatusMessage } from "@a11y/ui";
import { get, post } from "@/lib/api";
import type { AuditPreview } from "@/lib/projects";
import type { SelectedPage } from "@/lib/scans";

const th = "border-b-2 border-fg p-2 text-left";
const td = "border-b border-border p-2 align-top";
const path = (u: string) => { try { const x = new URL(u); return x.pathname + x.search || "/"; } catch { return u; } };

export const PAGE_STATE_LABEL: Record<SelectedPage["state"], string> = {
  waiting: "Waiting", done: "Audited", failed: "Could not be audited", not_reached: "Not reached",
};

/** What became of each chosen page, in the order they were chosen. A table, not a colour: every state is a word. */
export function PerPageProgress({ pages, active }: { pages: SelectedPage[]; active: boolean }) {
  const done = pages.filter((p) => p.state === "done").length;
  const failed = pages.filter((p) => p.state === "failed" || p.state === "not_reached").length;
  return (
    <section aria-labelledby="chosen-pages" className="flex flex-col gap-3">
      <h2 id="chosen-pages" className="text-xl font-bold">Pages in this audit</h2>
      <p>{done} of {pages.length} {pages.length === 1 ? "page" : "pages"} audited{failed ? `, ${failed} without a result` : ""}{active ? ", still working" : ""}.</p>
      <div className="relative overflow-x-auto">
        <table className="w-full min-w-[28rem] border-collapse text-left">
          <caption className="a11y-sr-only">Each chosen page and its result</caption>
          <thead><tr><th scope="col" className={th}>Page</th><th scope="col" className={th}>Result</th></tr></thead>
          <tbody>
            {pages.map((p) => (
              <tr key={p.url}>
                <th scope="row" className={`${td} font-normal [overflow-wrap:anywhere]`}>{path(p.url)}</th>
                <td className={td}>
                  {PAGE_STATE_LABEL[p.state]}
                  {p.error_detail && p.state !== "done" ? <span className="block text-sm text-fg-muted">{p.error_detail}</span> : null}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/** Starts a new audit over the pages that have no result. It shows the cost first, like any audit. */
export function RerunFailed({ scanId, count, canRun }: { scanId: string; count: number; canRun: boolean }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [preview, setPreview] = useState<(AuditPreview & { page_list: Array<{ url: string }> }) | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  useEffect(() => {
    if (!open) return;
    setPreview(null); setError(null);
    let live = true;
    void get<AuditPreview & { page_list: Array<{ url: string }> }>(`/scans/${scanId}/failed-pages`).then((r) => { if (!live) return; if (r.ok) setPreview(r.data); else setError(r.problem.detail); });
    return () => { live = false; };
  }, [open, scanId]);
  if (count === 0) return null;
  return (
    <section aria-labelledby="rerun-h" className="flex max-w-2xl flex-col gap-3">
      <h2 id="rerun-h" className="text-xl font-bold">Pages without a result</h2>
      <p>{count} {count === 1 ? "page has" : "pages have"} no result. Run only {count === 1 ? "that page" : "those pages"} again as a new audit. You pay only for pages that are audited this time.</p>
      {canRun ? <div><Button variant="secondary" onPress={() => setOpen(true)}>Re-run {count === 1 ? "this page" : `these ${count} pages`}</Button></div> : <p className="text-fg-muted">Contributors and managers of the project can re-run them.</p>}
      <Dialog title="Re-run the pages without a result" isOpen={open} onOpenChange={setOpen}>
        <div className="flex flex-col gap-3">
          {error && <StatusMessage>{error}</StatusMessage>}
          {!preview && !error && <p role="status">Working out the cost.</p>}
          {preview && (
            <>
              <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1">
                <dt className="font-semibold">Pages</dt><dd>{preview.pages}</dd>
                <dt className="font-semibold">Credits needed</dt><dd>{preview.credits}</dd>
                <dt className="font-semibold">Credits left this month</dt><dd>{preview.balance.unlimited ? "No monthly limit" : preview.balance.left}</dd>
              </dl>
              <p className="text-sm text-fg-muted">{preview.note}</p>
              {preview.problems.length > 0 && <div role="alert" className="border-2 border-danger bg-danger-bg p-3 text-danger-fg"><ul className="list-disc pl-5">{preview.problems.map((x) => <li key={x.code}>{x.detail}</li>)}</ul></div>}
              <div>
                <Button isDisabled={!preview.can_start} isPending={starting} pendingLabel="Starting the audit" onPress={async () => {
                  setStarting(true); setError(null);
                  const r = await post<{ id: string }>(`/scans/${scanId}/rerun`);
                  setStarting(false);
                  if (r.ok) router.push(`/workspace/scan?id=${r.data.id}`); else setError(r.problem.detail);
                }}>Start the re-run</Button>
              </div>
            </>
          )}
        </div>
      </Dialog>
      <p className="text-sm"><NextLink href="#chosen-pages" className="underline underline-offset-4">See which pages</NextLink></p>
    </section>
  );
}
