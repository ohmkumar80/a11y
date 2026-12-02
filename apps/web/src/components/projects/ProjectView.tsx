"use client";

import NextLink from "next/link";
import { useSearchParams } from "next/navigation";
import { StatusMessage, Tabs } from "@a11y/ui";
import { Page } from "@/components/Page";
import type { User } from "@/lib/api";
import { ROLE_LABEL, VISIBILITY_LABEL, type Project } from "@/lib/projects";
import { useApi } from "@/lib/useApi";
import { AuditsTab } from "./AuditsTab";
import { ComingSoon } from "./ComingSoon";
import { OverviewTab } from "./OverviewTab";
import { SettingsTab } from "./SettingsTab";

const TABS = ["overview", "pages", "audits", "issues", "reports", "settings"];

export function ProjectView({ id, user }: { id: string; user: User }) {
  const { data: project, error, reload } = useApi<Project>(`/projects/${id}`);
  const tab = useSearchParams().get("tab");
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
    <Page title={project.name} intro={`${project.url ?? "Audits started without a project"} · ${VISIBILITY_LABEL[project.visibility]} can see it${project.role ? ` · Your role: ${ROLE_LABEL[project.role].toLowerCase()}` : ""}${project.archived ? " · Archived" : ""}`}>
      <p><NextLink href="/workspace/projects" className="underline">All projects</NextLink></p>
      <Tabs
        label="Project sections"
        defaultSelectedKey={tab && TABS.includes(tab) ? tab : "overview"}
        items={[
          { id: "overview", label: "Overview", content: <OverviewTab project={project} /> },
          { id: "pages", label: "Pages", content: <ComingSoon id="pages-h" title="Pages">Finding the pages of your site and choosing which to audit is coming next. For now, audits run on the address you give.</ComingSoon> },
          { id: "audits", label: "Audits", content: <AuditsTab project={project} /> },
          { id: "issues", label: "Issues", content: <ComingSoon id="issues-h" title="Issues">One list of issues, grouped by root cause, with a status for each, is coming. For now, open an audit to see its issues.</ComingSoon> },
          { id: "reports", label: "Reports", content: <ComingSoon id="reports-h" title="Reports">One report for a whole audit, and one VPAT for the project, is coming. For now, create a report from an audit&apos;s results.</ComingSoon> },
          { id: "settings", label: "Settings", content: <SettingsTab project={project} isAdmin={isAdmin} reload={() => void reload()} /> },
        ]}
      />
    </Page>
  );
}
