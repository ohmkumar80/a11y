"use client";

import NextLink from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { Button, Select, StatusMessage, TextField } from "@a11y/ui";
import { ReportsPanel } from "@/components/ReportsPanel";
import { post } from "@/lib/api";
import { formatDate } from "@/lib/billing";
import { useFlags } from "@/lib/flags";
import type { AuditsResponse, Project, ProjectVpat, ScopeBody, ScopePreview } from "@/lib/projects";
import type { StandardInfo } from "@/lib/scans";
import { useApi } from "@/lib/useApi";
import { Section } from "./shared";

type Mode = "latest" | "audit" | "pages";
const EDITIONS = [
  { id: "WCAG", label: "WCAG edition" }, { id: "508", label: "Revised Section 508 edition" },
  { id: "EU", label: "EU edition (EN 301 549)" }, { id: "INT", label: "International edition" },
];

/** What a report would cover, said in plain words, before it is requested. */
function describe(p: ScopePreview): string {
  const pages = `${p.results} ${p.results === 1 ? "page" : "pages"}`;
  const audits = `${p.audits} ${p.audits === 1 ? "audit" : "audits"}`;
  const range = p.first_at && p.last_at ? `, audited between ${formatDate(p.first_at)} and ${formatDate(p.last_at)}` : "";
  const stale = p.stale ? ` ${p.stale} ${p.stale === 1 ? "result is" : "results are"} older than ${p.days} days and will be marked as stale.` : "";
  const rest = p.pages_found > p.results ? ` The project lists ${p.pages_found} pages; the others are not covered.` : "";
  return `This report would cover ${pages} from ${audits}${range}.${stale}${rest}`;
}

function VpatSection({ project }: { project: Project }) {
  const router = useRouter();
  const flags = useFlags();
  const drafts = useApi<ProjectVpat[]>(flags.vpat ? `/projects/${project.id}/vpats` : null);
  const [edition, setEdition] = useState("WCAG");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (!flags.vpat) return null;
  const standard = project.standards[0] ?? "WCAG_2_2_AA";
  return (
    <Section id="vpat-h" title="Accessibility Conformance Report (VPAT)" intro="One VPAT for the whole project, drafted from the latest result of every page that has been audited. Automated tests can show where a criterion fails; they can never show that one is met, so every other criterion starts as “Not Evaluated”. You complete it and sign it off before it can be exported.">
      {error && <StatusMessage>{error}</StatusMessage>}
      <div className="flex flex-wrap items-end gap-3">
        <Select label="Edition" value={edition} onChange={(k) => setEdition(String(k))} options={EDITIONS} />
        <Button isPending={busy} pendingLabel="Opening the VPAT draft" onPress={async () => {
          setBusy(true); setError(null);
          const r = await post<{ id: string }>(`/projects/${project.id}/vpat`, { standard, edition });
          setBusy(false);
          if (r.ok) router.push(`/workspace/vpat?id=${r.data.id}`); else setError(r.problem.detail);
        }}>Open the project VPAT draft</Button>
      </div>
      {drafts.data && drafts.data.length > 0 && (
        <ul className="list-disc pl-6">
          {drafts.data.map((d) => (
            <li key={d.id}>
              <NextLink href={`/workspace/vpat?id=${d.id}`} className="underline underline-offset-4">{EDITIONS.find((e) => e.id === d.edition)?.label ?? d.edition}, {d.standard.replace(/_/g, " ")}</NextLink>
              : {d.status === "SIGNED_OFF" ? "signed off" : "draft"}, built from {d.pages} {d.pages === 1 ? "page" : "pages"}, updated {formatDate(d.updated_at)}
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

export function ReportsTab({ project, chosen, isAdmin }: { project: Project; chosen: string[]; isAdmin: boolean }) {
  const canCreate = (project.role === "manager" || project.role === "contributor") && !project.archived;
  const standards = useApi<{ standards: StandardInfo[] }>("/standards");
  const audits = useApi<AuditsResponse>(`/projects/${project.id}/audits?limit=100`);
  const [mode, setMode] = useState<Mode>("latest");
  const [auditId, setAuditId] = useState<string | null>(null);
  const [days, setDays] = useState("30");
  const [standard, setStandard] = useState(project.standards[0] ?? "WCAG_2_2_AA");
  const [preview, setPreview] = useState<ScopePreview | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  const finished = (audits.data?.scans ?? []).filter((s) => (s.status === "SUCCEEDED" || s.status === "FAILED") && s.pages_scanned > 0);
  useEffect(() => { if (mode === "audit" && !auditId && finished[0]) setAuditId(finished[0].id); }, [mode, auditId, finished]);

  const dayCount = Number(days);
  const scope: ScopeBody | null = useMemo(() => {
    if (mode === "audit") return auditId ? { mode, audit_id: auditId } : null;
    if (!Number.isInteger(dayCount) || dayCount < 1 || dayCount > 3650) return null;
    return mode === "pages" ? { mode, days: dayCount, page_ids: chosen } : { mode, days: dayCount };
  }, [mode, auditId, dayCount, chosen]);

  useEffect(() => {
    setPreview(null); setProblem(null);
    if (!scope) return;
    let live = true;
    const t = setTimeout(() => {
      void post<ScopePreview>(`/projects/${project.id}/reports/preview`, scope).then((r) => {
        if (!live) return;
        if (r.ok) setPreview(r.data); else setProblem(r.problem.detail);
      });
    }, 250);
    return () => { live = false; clearTimeout(t); };
  }, [scope, project.id]);

  const stds = standards.data?.standards ?? [];
  const stdOptions = stds.length
    ? stds.filter((x) => project.standards.includes(x.id) || x.id === standard).map((x) => ({ id: x.id, label: x.label }))
    : [{ id: standard, label: standard.replace(/_/g, " ") }];
  const note = !scope ? (mode === "audit" ? "Choose an audit." : "Enter a number of days from 1 to 3650.") : problem ?? (preview ? describe(preview) : "Checking what the report would cover.");
  return (
    <div className="flex flex-col gap-10">
      {project.archived && <StatusMessage>This project is archived and read-only.</StatusMessage>}
      <Section id="make-h" title="Create a report" intro="One document for everything you choose: a cover, a summary, how the pages were chosen, a table of criteria, each problem once with every page it affects, and a row for each page. It is an automated audit, marked as a draft; it never claims that a site conforms.">
        {canCreate ? (
          <>
            <div className="grid max-w-3xl gap-4 sm:grid-cols-2">
              <Select label="What should it cover?" value={mode} onChange={(k) => setMode(String(k) as Mode)}
                options={[
                  { id: "latest", label: "The latest result for each page" },
                  { id: "audit", label: "One audit" },
                  { id: "pages", label: `The pages chosen on the Pages tab (${chosen.length})` },
                ]} />
              {mode === "audit" ? (
                <Select label="Audit" value={auditId} onChange={(k) => setAuditId(String(k))}
                  options={finished.map((s) => ({ id: s.id, label: `${s.mode === "pages" ? `${s.max_pages} chosen pages` : s.url}, ${formatDate(s.created_at)}` }))} />
              ) : (
                <TextField label="Mark results older than this as stale" description="A number of days. Old results are still included, and flagged." type="number" inputMode="numeric" value={days} onChange={setDays} />
              )}
              <Select label="Check against" value={standard} onChange={(k) => setStandard(String(k))} options={stdOptions} />
            </div>
            <p role="status" className="max-w-3xl">{note}</p>
            {mode === "pages" && chosen.length === 0 && <p className="a11y-note max-w-3xl">Choose pages on the Pages tab first. They stay chosen while you come back here.</p>}
          </>
        ) : <p className="text-fg-muted">Contributors and managers can create reports. You can read and download the ones that exist.</p>}
        <ReportsPanel projectId={project.id} standard={standard} scope={scope ?? undefined} disabled={!canCreate || !scope || !preview} />
      </Section>
      {isAdmin && !project.archived && <VpatSection project={project} />}
    </div>
  );
}
