"use client";

import { useState } from "react";
import { StatusMessage } from "@a11y/ui";
import { DocumentUpload } from "@/components/DocumentUpload";
import { DocumentsList } from "@/components/DocumentsList";
import type { Project } from "@/lib/projects";
import { useApi } from "@/lib/useApi";
import { Section } from "./shared";

/** What a documents project holds: upload, and the documents with their checks. The checks, fixes and reviews are the ones every document has. */
export function DocumentsTab({ project }: { project: Project }) {
  const [refresh, setRefresh] = useState(0);
  const canUpload = (project.role === "manager" || project.role === "contributor") && !project.archived;
  return (
    <div className="flex flex-col gap-10">
      {project.archived && <StatusMessage>This project is archived and read-only.</StatusMessage>}
      {canUpload ? <DocumentUpload projectId={project.id} onUploaded={() => setRefresh((n) => n + 1)} /> : <p className="text-fg-muted">Contributors and managers can add documents.</p>}
      <Section id="project-docs-h" title="Documents in this project" intro="Each file is checked for accessibility on its own. Open a result to see the problems, fix them, or ask a person on our team to check.">
        <DocumentsList projectId={project.id} refreshKey={refresh} />
      </Section>
    </div>
  );
}

/** The overview of a documents project: how many files, how many are checked, and what to do next. */
export function DocumentsOverview({ project }: { project: Project }) {
  const { data, error } = useApi<{ counts: { total: number; ready: number; audited: number; rejected: number } }>(`/projects/${project.id}/documents`);
  if (error) return <StatusMessage>{error.detail}</StatusMessage>;
  if (!data) return <p role="status">Loading overview.</p>;
  const c = data.counts;
  const next = c.total === 0 ? "Add your first document on the Documents tab." : c.audited < c.ready ? "Some documents have not been checked yet. Open the Documents tab and check them." : "Open a document's results to fix the problems, then check it again.";
  return (
    <Section id="docs-overview-h" title="Documents">
      <dl className="grid max-w-3xl grid-cols-2 gap-3 sm:grid-cols-4">
        {[["Documents", c.total], ["Ready to check", c.ready], ["Checked", c.audited], ["Refused", c.rejected]].map(([label, n]) => (
          <div key={label as string} className="flex flex-col gap-1 border-2 border-fg p-3"><dd className="order-1 font-display text-4xl font-semibold leading-none">{n}</dd><dt className="order-2 text-sm font-medium">{label}</dt></div>
        ))}
      </dl>
      <p className="a11y-note max-w-2xl text-lg">{next}</p>
      <p className="text-sm text-fg-muted">Automated checks cover only part of what makes a document accessible. A result is not a statement of conformance.</p>
    </Section>
  );
}
