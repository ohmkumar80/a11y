"use client";

import NextLink from "next/link";
import { useEffect, useState } from "react";
import { Button, StatusMessage } from "@a11y/ui";
import { formatDate } from "@/lib/billing";
import type { AuditsResponse, Project } from "@/lib/projects";
import { STATUS_LABEL, isActive } from "@/lib/scans";
import { useApi } from "@/lib/useApi";
import { Section, td, th } from "./shared";

const PAGE = 25;

export function AuditsTab({ project }: { project: Project }) {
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
              <thead><tr><th scope="col" className={th}>Address</th><th scope="col" className={th}>Status</th><th scope="col" className={th}>Pages</th><th scope="col" className={th}>Failures</th><th scope="col" className={th}>To review and best practice</th><th scope="col" className={th}>Started</th></tr></thead>
              <tbody>
                {data.scans.map((s) => (
                  <tr key={s.id}>
                    <th scope="row" className={`${td} font-normal [overflow-wrap:anywhere]`}><NextLink href={`/workspace/scan?id=${s.id}`} className="font-bold underline underline-offset-4 hover:text-accent">{s.mode === "pages" ? `${s.max_pages} chosen ${s.max_pages === 1 ? "page" : "pages"}` : s.url}</NextLink>{s.mode === "pages" && s.url ? <span className="block text-sm text-fg-muted">starting with {s.url}</span> : null}</th>
                    <td className={td}>{STATUS_LABEL[s.status]}</td>
                    <td className={td}>{s.mode === "pages" ? `${s.pages_scanned} of ${s.max_pages}` : s.pages_scanned}</td>
                    <td className={td}>{s.status === "SUCCEEDED" ? s.failures : "Not available"}</td>
                    <td className={td}>{s.status === "SUCCEEDED" ? s.to_review + s.best_practice : "Not available"}</td>
                    <td className={td}>{formatDate(s.created_at)}</td>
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
    </div>
  );
}
