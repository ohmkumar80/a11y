"use client";

import NextLink from "next/link";
import { useState } from "react";
import { Button, Select, StatusMessage } from "@a11y/ui";
import { patch } from "@/lib/api";
import { useFlags } from "@/lib/flags";
import type { ProjectList } from "@/lib/projects";
import { useApi } from "@/lib/useApi";

/** After a quick check: keep it in a project. Only projects where the person is a manager or contributor are offered. */
export function SaveToProject({ scanId, projectId, onSaved }: { scanId: string; projectId: string | null | undefined; onSaved: () => void }) {
  const flags = useFlags();
  const { data } = useApi<ProjectList>(flags.projects ? "/projects?archived=all" : null);
  const [choice, setChoice] = useState<string | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  if (!flags.projects || !data) return null;
  const home = data.projects.find((p) => p.id === projectId);
  if (projectId) {
    return (
      <p className="a11y-note">
        This audit is saved in {home ? <NextLink href={`/workspace/projects/view?id=${home.id}`} className="font-bold underline underline-offset-4">{home.name}</NextLink> : "a project"}.
      </p>
    );
  }
  const options = data.projects.filter((p) => !p.archived && (p.role === "manager" || p.role === "contributor"));
  if (options.length === 0) {
    return <p className="a11y-note">This is a quick check. {data.can_create ? <>To keep it, <NextLink href="/workspace/projects/new" className="underline">create a project</NextLink> first.</> : "Ask an administrator to add you to a project as a contributor if you want to keep it."}</p>;
  }
  return (
    <section aria-labelledby="save-project" className="flex max-w-xl flex-col gap-3">
      <h2 id="save-project" className="text-xl font-bold">Save to project</h2>
      <p className="text-fg-muted">This is a quick check. Save it to a project to keep it with the rest of that site&apos;s audits.</p>
      {error && <StatusMessage>{error}</StatusMessage>}
      <div className="flex flex-wrap items-end gap-3">
        <Select label="Project" value={choice} onChange={(k) => setChoice(String(k))} options={options.map((p) => ({ id: p.id, label: p.name }))} />
        <Button isDisabled={!choice} isPending={saving} pendingLabel="Saving" onPress={async () => {
          if (!choice) return;
          setSaving(true);
          setError(null);
          const r = await patch(`/scans/${scanId}`, { project_id: choice });
          setSaving(false);
          if (r.ok) { setMessage(`Saved to ${options.find((p) => p.id === choice)?.name ?? "the project"}.`); onSaved(); }
          else setError(r.problem.detail);
        }}>Save to project</Button>
      </div>
      <p role="status" className="min-h-6">{message}</p>
    </section>
  );
}
