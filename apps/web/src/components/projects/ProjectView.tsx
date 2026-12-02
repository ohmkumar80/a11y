"use client";

import NextLink from "next/link";
import { useSearchParams } from "next/navigation";
import { useMemo, useState } from "react";
import { StatusMessage, Tabs } from "@a11y/ui";
import { Page } from "@/components/Page";
import type { User } from "@/lib/api";
import { ROLE_LABEL, VISIBILITY_LABEL, type Project } from "@/lib/projects";
import { useApi } from "@/lib/useApi";
import { AuditsTab } from "./AuditsTab";
import { OverviewTab } from "./OverviewTab";
import { PagesTab } from "./PagesTab";
import { DocumentsOverview, DocumentsTab } from "./DocumentsTab";
import { IssuesTab } from "./IssuesTab";
import { ReportsTab } from "./ReportsTab";
import { SettingsTab } from "./SettingsTab";

const TABS = ["overview", "pages", "audits", "issues", "reports", "settings"];

export function ProjectView({ id, user }: { id: string; user: User }) {
  const { data: project, error, reload } = useApi<Project>(`/projects/${id}`);
  const params = useSearchParams();
  const issue = params.get("issue");
  const tab = params.get("tab") ?? (issue ? "issues" : null);
  // Pages chosen on the Pages tab stay chosen while the person looks at another tab, so a report can cover exactly those pages.
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const chosen = useMemo(() => [...selected], [selected]);
  if (error) {
    return (
      <Page title="Project not found">
        <StatusMessage>{error.detail}</StatusMessage>
        <p><NextLink href="/workspace/projects" className="underline">Back to projects</NextLink></p>
      </Page>
    );
  }
  if (!project) return <Page title="Loading project"><p role="status">Loading the project.</p></Page>;
  const isAdmin = user.role === "COMPANY_ADMIN";
  return (
    <Page title={project.name} intro={`${project.type === "documents" ? "A project for documents" : (project.url ?? "Audits started without a project")} · ${VISIBILITY_LABEL[project.visibility]} can see it${project.role ? ` · Your role: ${ROLE_LABEL[project.role].toLowerCase()}` : ""}${project.archived ? " · Archived" : ""}`}>
      <p><NextLink href="/workspace/projects" className="underline">All projects</NextLink></p>
      {project.type === "documents" ? (
        <Tabs
          label="Project sections"
          defaultSelectedKey={tab && ["overview", "documents", "settings"].includes(tab) ? tab : "overview"}
          items={[
            { id: "overview", label: "Overview", content: <DocumentsOverview project={project} /> },
            { id: "documents", label: "Documents", content: <DocumentsTab project={project} /> },
            { id: "settings", label: "Settings", content: <SettingsTab project={project} isAdmin={isAdmin} reload={() => void reload()} /> },
          ]}
        />
      ) : (
        <Tabs
        label="Project sections"
        defaultSelectedKey={tab && TABS.includes(tab) ? tab : "overview"}
        items={[
          { id: "overview", label: "Overview", content: <OverviewTab project={project} /> },
          { id: "pages", label: "Pages", content: <PagesTab project={project} reload={() => void reload()} selected={selected} setSelectedRaw={setSelected} /> },
          { id: "audits", label: "Audits", content: <AuditsTab project={project} chosen={chosen} /> },
          { id: "issues", label: "Issues", content: <IssuesTab project={project} initialIssue={issue} /> },
          { id: "reports", label: "Reports", content: <ReportsTab project={project} chosen={chosen} isAdmin={isAdmin} /> },
          { id: "settings", label: "Settings", content: <SettingsTab project={project} isAdmin={isAdmin} reload={() => void reload()} /> },
        ]}
      />
      )}
    </Page>
  );
}
