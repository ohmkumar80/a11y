"use client";

import NextLink from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button, ErrorSummary, Form, Select, TextField } from "@a11y/ui";
import { Page } from "@/components/Page";
import { RequireAuth } from "@/components/RequireAuth";
import { useForm } from "@/components/useForm";
import { post } from "@/lib/api";
import { TYPE_LABEL, VISIBILITY_LABEL, type Visibility } from "@/lib/projects";

function NewProject() {
  const router = useRouter();
  const [name, setName] = useState("");
  const [kind, setKind] = useState<"website" | "documents">("website");
  const [url, setUrl] = useState("");
  const [visibility, setVisibility] = useState<Visibility>("organisation");
  const form = useForm();
  return (
    <div className="flex max-w-2xl flex-col gap-5">
      <ErrorSummary errors={form.errors} />
      <Form
        className="flex flex-col gap-5"
        onSubmit={async (e) => {
          e.preventDefault();
          let id = "";
          const ok = await form.submit(async () => {
            const r = await post<{ id: string }>("/projects", { name, type: kind, ...(kind === "website" ? { url } : {}), visibility });
            if (r.ok) { id = r.data.id; return null; }
            return r.problem;
          });
          if (ok) router.push(`/workspace/projects/view?id=${id}`);
        }}
      >
        <TextField id="field-name" label="Project name" description="For example, the name of the website or product." value={name} onChange={setName} isRequired error={form.fieldError("name")} />
        <Select label="What is it for?" value={kind} onChange={(k) => setKind(String(k) as "website" | "documents")}
          options={(Object.keys(TYPE_LABEL) as Array<keyof typeof TYPE_LABEL>).map((t) => ({ id: t, label: TYPE_LABEL[t] }))} />
        {kind === "website" ? (
          <TextField id="field-url" label="Site address" type="url" inputMode="url" autoComplete="off" value={url} onChange={setUrl} isRequired
            description="For example https://example.com. Only public websites can be audited." error={form.fieldError("url")} />
        ) : <p className="text-sm text-fg-muted">A documents project holds uploaded files (PDF, Word, PowerPoint) and shows how each one checks. It needs no site address.</p>}
        <Select label="Who can see this project" value={visibility} onChange={(k) => setVisibility(String(k) as Visibility)}
          options={(Object.keys(VISIBILITY_LABEL) as Visibility[]).map((v) => ({ id: v, label: VISIBILITY_LABEL[v] }))} />
        <p className="text-sm text-fg-muted">If you choose named people, you add them on the next page. Administrators can always see every project.</p>
        <div className="flex flex-wrap gap-3">
          <Button type="submit" isPending={form.submitting} pendingLabel="Creating project">Create project</Button>
          <NextLink href="/workspace/projects" className="inline-flex min-h-11 items-center underline underline-offset-4">Cancel</NextLink>
        </div>
      </Form>
    </div>
  );
}

export default function NewProjectPage() {
  return (
    <RequireAuth requiredRole="COMPANY_ADMIN">
      {() => (
        <Page title="New project" intro="Three things to start. Everything else has a sensible default you can change later.">
          <NewProject />
        </Page>
      )}
    </RequireAuth>
  );
}
