"use client";

import NextLink from "next/link";
import { useState } from "react";
import { Checkbox, StatusMessage } from "@a11y/ui";
import { Page } from "@/components/Page";
import { RequireAuth } from "@/components/RequireAuth";
import { Tip } from "@/components/Tip";
import { HealthSummary, linkButton } from "@/components/projects/shared";
import { formatDate } from "@/lib/billing";
import { QUICK_CHECKS, ROLE_LABEL, VISIBILITY_LABEL, type ProjectList } from "@/lib/projects";
import { useApi } from "@/lib/useApi";

function List() {
  const [archived, setArchived] = useState(false);
  const { data, error } = useApi<ProjectList>(`/projects?archived=${archived ? "all" : "no"}`);
  if (error) return <StatusMessage>{error.detail}</StatusMessage>;
  if (!data) return <p role="status">Loading projects.</p>;
  const n = data.projects.length;
  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        {data.can_create ? <NextLink href="/workspace/projects/new" className={linkButton}>New project</NextLink> : <p className="text-fg-muted">Administrators create projects. Ask one if you need a new one.</p>}
        <Checkbox label="Show archived projects" isSelected={archived} onChange={setArchived} />
      </div>
      <p role="status">{n === 0 ? "No projects to show." : `${n} ${n === 1 ? "project" : "projects"}.`}</p>
      {n === 0 && data.can_create && <Tip>A project is one website with its settings, people and audits. Give it a name and the site address, and choose who can see it. You can change everything else later.</Tip>}
      <ul className="grid gap-4 lg:grid-cols-2">
        {data.projects.map((p) => (
          <li key={p.id} className="a11y-boxed flex flex-col gap-3 p-5">
            <h2 className="text-xl font-bold [overflow-wrap:anywhere]">
              <NextLink href={`/workspace/projects/view?id=${p.id}`} className="underline underline-offset-4 hover:text-accent">{p.name}</NextLink>
              {p.archived && <span className="ml-2 inline-flex border-[1.5px] border-fg bg-bg-subtle px-2 py-0.5 align-middle text-sm font-bold">Archived</span>}
            </h2>
            <p className="text-sm text-fg-muted [overflow-wrap:anywhere]">{p.type === "documents" ? "A project for documents" : p.slug === QUICK_CHECKS && !p.url ? "Audits that were started without a project" : p.url}</p>
            {p.type === "documents" ? <p className="font-bold">{p.document_count} {p.document_count === 1 ? "document" : "documents"}</p> : <HealthSummary health={p.health} />}
            <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-sm">
              {p.type === "website" && <><dt className="text-fg-muted">Last audit</dt><dd>{p.health.last_audit_at ? formatDate(p.health.last_audit_at) : "None yet"}</dd><dt className="text-fg-muted">Audits</dt><dd>{p.audit_count}</dd></>}
              <dt className="text-fg-muted">Who can see it</dt><dd>{VISIBILITY_LABEL[p.visibility]}{p.visibility === "members" ? ` (${p.member_count} named)` : ""}</dd>
              {p.role && <><dt className="text-fg-muted">Your role</dt><dd>{ROLE_LABEL[p.role]}</dd></>}
            </dl>
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function ProjectsPage() {
  return (
    <RequireAuth>
      {() => (
        <Page title="Projects" intro="One place for each website: its people, its audits and, soon, its pages and reports.">
          <List />
        </Page>
      )}
    </RequireAuth>
  );
}
