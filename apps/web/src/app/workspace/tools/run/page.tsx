"use client";

import NextLink from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { Button, Checkbox, ErrorSummary, Form, Select, StatusMessage, TextArea, TextField, notify } from "@a11y/ui";
import { Page } from "@/components/Page";
import { RequireAuth } from "@/components/RequireAuth";
import { ToolOutput, outputAsText } from "@/components/tools/ToolOutput";
import { useForm } from "@/components/useForm";
import { del, post } from "@/lib/api";
import { FORMS, stamp, type Catalogue, type Field, type RunResult, type RunRow } from "@/lib/tools";
import { useApi } from "@/lib/useApi";

const MAX_IMAGE = 4 * 1024 * 1024;
const IMAGE_TYPES = ["image/png", "image/jpeg", "image/webp", "image/gif"];

function readImage(file: File): Promise<{ b64: string; type: string }> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve({ b64: String(r.result).split(",")[1] ?? "", type: file.type });
    r.onerror = () => reject(new Error("read"));
    r.readAsDataURL(file);
  });
}

function Runner({ id, cat }: { id: string; cat: ReturnType<typeof useApi<Catalogue>> }) {
  const form = FORMS[id];
  const history = useApi<{ items: RunRow[] }>(`/tools/runs?tool=${id}`);
  const [values, setValues] = useState<Record<string, unknown>>(form?.defaults ?? {});
  const [image, setImage] = useState<{ b64: string; type: string; name: string } | null>(null);
  const [result, setResult] = useState<{ output: Record<string, unknown>; meta: string } | null>(null);
  const f = useForm();
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { if (result) heading.current?.focus(); }, [result]);

  if (!form) return <StatusMessage>There is no such tool. <NextLink href="/workspace/tools" className="underline">Back to AI tools</NextLink></StatusMessage>;
  if (cat.error) return <StatusMessage>{cat.error.detail}</StatusMessage>;
  if (!cat.data) return <p role="status">Loading.</p>;
  const card = cat.data.tools.find((t) => t.id === id);
  const def = form;
  const set = (name: string, v: unknown) => setValues((x) => ({ ...x, [name]: v }));

  if (!card || (!card.available && !(id === "accessibility"))) {
    return (
      <StatusMessage>
        <strong>{card?.label ?? "This tool"} is not available.</strong> {card?.message ?? ""}{" "}
        {card?.reason === "not_in_plan" && <NextLink href={cat.data.upgrade_url} className="underline">See plans</NextLink>}
      </StatusMessage>
    );
  }

  async function submit() {
    setResult(null);
    const ok = await f.submit(async () => {
      let inputs: Record<string, unknown> = { ...values };
      if (id === "accessibility") {
        if (!image) return { detail: "Choose a picture first.", field: "image" };
        inputs = { image_base64: image.b64, media_type: image.type, context: values.context ?? "" };
      }
      for (const fld of def.fields) if (fld.kind === "number") inputs[fld.name] = Number(values[fld.name]);
      const r = await post<RunResult>(`/tools/${id}/run`, { inputs });
      if (!r.ok) return { ...r.problem, field: r.problem.field === "image_base64" ? "image" : r.problem.field };
      setResult({ output: r.data.output, meta: `${r.data.byok ? "Your own model" : "Platform model"} · ${r.data.tokens_in + r.data.tokens_out} tokens · ${(r.data.latency_ms / 1000).toFixed(1)} s` });
      void history.reload();
      void cat.reload();
      return null;
    });
    return ok;
  }

  function fieldView(fld: Field) {
    const err = f.fieldError(fld.name);
    const key = `field-${fld.name}`;
    switch (fld.kind) {
      case "textarea":
        return <TextArea key={fld.name} id={key} className="max-w-3xl" label={fld.label} description={fld.description} rows={fld.rows} value={String(values[fld.name] ?? "")} onChange={(v) => set(fld.name, v)} isRequired={fld.required} error={err} />;
      case "text":
        return <TextField key={fld.name} id={key} label={fld.label} description={fld.description} value={String(values[fld.name] ?? "")} onChange={(v) => set(fld.name, v)} isRequired={fld.required} autoComplete="off" error={err} />;
      case "number":
        return <TextField key={fld.name} id={key} label={fld.label} description={fld.description ?? `From ${fld.min} to ${fld.max}.`} type="number" inputMode="numeric" value={String(values[fld.name] ?? "")} onChange={(v) => set(fld.name, v)} error={err} />;
      case "select":
        return <Select key={fld.name} label={fld.label} value={String(values[fld.name] ?? "")} onChange={(k) => set(fld.name, String(k))} options={fld.options} error={err} />;
      case "checkbox":
        return <Checkbox key={fld.name} label={fld.label} isSelected={Boolean(values[fld.name])} onChange={(on) => set(fld.name, on)} />;
      case "checkboxes": {
        const cur = (values[fld.name] as string[]) ?? [];
        return (
          <fieldset key={fld.name} className="flex flex-col gap-1">
            <legend className="font-semibold">{fld.label}</legend>
            {fld.options.map((o) => <Checkbox key={o.id} label={o.label} isSelected={cur.includes(o.id)} onChange={(on) => set(fld.name, on ? [...cur, o.id] : cur.filter((x) => x !== o.id))} />)}
            {err && <p role="alert" className="font-semibold text-danger">{err}</p>}
          </fieldset>
        );
      }
      case "framework": {
        const opts = cat.data!.frameworks.map((x) => ({ id: x.id, label: x.verified ? x.label : `${x.label} (codes not checked against a list)` }));
        const cur = String(values[fld.name] || opts[0]?.id || "");
        if (values[fld.name] !== cur && cur) queueMicrotask(() => set(fld.name, cur));
        return <Select key={fld.name} label={fld.label} value={cur} onChange={(k) => set(fld.name, String(k))} options={opts} error={err} />;
      }
      case "image":
        return (
          <div key={fld.name} className="flex max-w-xl flex-col gap-1">
            <label htmlFor={key} className="font-semibold">{fld.label}</label>
            {fld.description && <p id={`${key}-d`} className="m-0 text-sm text-fg-muted">{fld.description}</p>}
            <input id={key} type="file" accept={IMAGE_TYPES.join(",")} aria-describedby={fld.description ? `${key}-d` : undefined} className="min-h-11 rounded-md border-2 border-fg bg-bg p-2"
              onChange={async (e) => {
                const file = e.target.files?.[0];
                if (!file) { setImage(null); return; }
                if (!IMAGE_TYPES.includes(file.type)) { notify({ title: "Choose a PNG, JPEG, WebP or GIF picture.", kind: "error" }); e.target.value = ""; return; }
                if (file.size > MAX_IMAGE) { notify({ title: "That picture is larger than 4 MB.", kind: "error" }); e.target.value = ""; return; }
                const r = await readImage(file);
                setImage({ ...r, name: file.name });
              }} />
            {image && <p className="m-0 text-sm" role="status">Chosen: {image.name}</p>}
            {err && <p role="alert" className="font-semibold text-danger">{err}</p>}
          </div>
        );
    }
  }

  async function remove(row: RunRow) {
    const r = await del(`/tools/runs/${row.id}`);
    if (r.ok) { notify({ title: "Deleted", kind: "success" }); void history.reload(); } else notify({ title: r.problem.detail, kind: "error" });
  }

  return (
    <div className="flex flex-col gap-8">
      <p className="max-w-prose">{form.intro}</p>
      {id === "accessibility" && (
        <section aria-labelledby="a11y-links" className="flex max-w-3xl flex-col gap-2 border border-border p-4">
          <h2 id="a11y-links" className="text-xl font-bold">Check and fix</h2>
          <ul className="m-0 pl-6">
            <li><NextLink href="/workspace" className="underline">Scan a website</NextLink> for accessibility problems and get checked fixes.</li>
            <li><NextLink href="/workspace/documents" className="underline">Check a document</NextLink> (PDF, Word or PowerPoint) and fix what is found.</li>
          </ul>
        </section>
      )}
      <ErrorSummary errors={f.errors} />
      <Form className="flex max-w-3xl flex-col gap-4" onSubmit={(e) => { e.preventDefault(); void submit(); }}>
        {id === "accessibility" && <h2 className="text-xl font-bold">Alternative text for a picture</h2>}
        {form.fields.map(fieldView)}
        <div><Button type="submit" isPending={f.submitting} pendingLabel="Working. This can take up to a minute">{form.submit}</Button></div>
      </Form>

      {result && (
        <section aria-labelledby="result" className="flex max-w-3xl flex-col gap-3 border-2 border-fg p-4">
          <h2 id="result" ref={heading} tabIndex={-1} className="text-xl font-bold outline-none">Result</h2>
          <p role="status" className="m-0 text-sm text-fg-muted">{result.meta}. AI can be wrong: read it before you use it.</p>
          <ToolOutput tool={id} output={result.output} />
        </section>
      )}

      <section aria-labelledby="recent" className="flex max-w-3xl flex-col gap-3">
        <h2 id="recent" className="text-xl font-bold">Recent results</h2>
        {!history.data ? <p role="status">Loading.</p> : history.data.items.length === 0 ? <p>Nothing yet. Results are kept for your organisation&apos;s retention period.</p> : (
          <ul className="m-0 flex list-none flex-col gap-3 p-0">
            {history.data.items.map((row) => (
              <li key={row.id} className="flex flex-col gap-2 rounded-md border border-border p-3">
                <p className="m-0 text-sm text-fg-muted">{stamp(row.created_at)}</p>
                <p className="m-0 line-clamp-2">{outputAsText(id, row.output).slice(0, 200)}</p>
                <div className="flex flex-wrap gap-3">
                  <Button variant="secondary" onPress={() => { setResult({ output: row.output, meta: `Made ${stamp(row.created_at)}` }); }}>Show<span className="a11y-sr-only"> the result from {stamp(row.created_at)}</span></Button>
                  <Button variant="secondary" onPress={() => void remove(row)}>Delete<span className="a11y-sr-only"> the result from {stamp(row.created_at)}</span></Button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

function Inner() {
  const id = useSearchParams().get("tool") ?? "";
  const cat = useApi<Catalogue>("/tools");
  // The name people see is the one the administrator chose (or the built-in one), so a renamed tool is renamed everywhere.
  const title = cat.data?.tools.find((t) => t.id === id)?.label ?? FORMS[id]?.title ?? "AI tool";
  return (
    <Page title={title}>
      <p><NextLink href="/workspace/tools" className="underline">Back to AI tools</NextLink></p>
      <Runner key={id} id={id} cat={cat} />
    </Page>
  );
}

export default function RunPage() {
  return (
    <RequireAuth requiredRole={["COMPANY_ADMIN", "STANDARD_USER"]}>
      {() => <Suspense><Inner /></Suspense>}
    </RequireAuth>
  );
}
