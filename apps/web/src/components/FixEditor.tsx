"use client";

import NextLink from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { Button, Checkbox, Select, StatusMessage, TextArea, TextField } from "@a11y/ui";
import { get, post, put, type Problem, type Result } from "@/lib/api";
import { LANGUAGES, aiActive, fixActive, type AISuggestions, type AIState, type FixPlan, type FixRow, type FixState } from "@/lib/documents";
import { SEVERITY_LABEL } from "@/lib/scans";

const LEVELS = [1, 2, 3, 4, 5, 6].map((n) => ({ id: String(n), label: `Level ${n}` }));
const SEV = ["critical", "serious", "moderate", "minor"] as const;

function Counts({ by }: { by: Record<string, number> }) {
  return <>{SEV.map((s) => `${SEVERITY_LABEL[s]}: ${by[s] ?? 0}`).join(", ")}</>;
}

export interface FixEditorProps {
  /** Where the editor reads its state (and re-reads it while a build runs). */
  load: () => Promise<Result<FixState>>;
  /** `PUT` here saves the plan; `POST` to `${base}/build` starts the build. */
  base: string;
  /** Customers pay in document pages and download the copy from their documents; a reviewer's work is covered by the review. */
  variant: "customer" | "reviewer";
  /** Download the fixed copy once it is ready. */
  downloadCopy: (fix: FixRow) => void;
  onState?: (s: FixState) => void;
}

/** One editor for both people who fix a document: the customer, and a reviewer working on the customer's behalf. */
export function FixEditor({ load: loadState, base, variant, downloadCopy, onState }: FixEditorProps) {
  const [state, setState] = useState<FixState | null>(null);
  const [error, setError] = useState<Problem | null>(null);
  const [title, setTitle] = useState("");
  const [lang, setLang] = useState("keep");
  const [otherLang, setOtherLang] = useState("");
  const [alt, setAlt] = useState<Record<string, string>>({});
  const [levels, setLevels] = useState<Record<string, number>>({});
  const [tables, setTables] = useState<Record<string, boolean>>({});
  const [slideTitles, setSlideTitles] = useState<Record<string, string>>({});
  /** Which fields hold an AI draft the person has not touched yet: field key -> how it was made. Shown in words, never colour alone. */
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [ai, setAi] = useState<AIState | null>(null);
  const [aiMessage, setAiMessage] = useState("");
  const [aiUsed, setAiUsed] = useState<AISuggestions | null>(null);
  const appliedRun = useRef<string | null>(null);
  const [message, setMessage] = useState("");
  const [problem, setProblem] = useState<Problem | null>(null);
  const [busy, setBusy] = useState(false);
  const loaded = useRef(false);
  const loadRef = useRef(loadState);
  loadRef.current = loadState;
  const stateRef = useRef(onState);
  stateRef.current = onState;

  const load = useCallback(async () => {
    const r = await loadRef.current();
    if (!r.ok) { setError(r.problem); return; }
    setState(r.data);
    stateRef.current?.(r.data);
    if (!loaded.current) { // fill the form once, from a saved draft if there is one
      loaded.current = true;
      const p = r.data.fix?.status === "DRAFT" ? r.data.fix.plan : {};
      setTitle(p.title ?? ""); setAlt(p.alt ?? {}); setLevels(p.heading_levels ?? {});
      setTables(Object.fromEntries((p.table_headers ?? []).map((t) => [t, true]))); setSlideTitles(p.slide_titles ?? {});
      const known = LANGUAGES.some((l) => l.id === p.language);
      setLang(p.language ? (known ? p.language : "__other") : "keep"); setOtherLang(known ? "" : (p.language ?? ""));
    }
  }, []);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (!fixActive(state?.fix?.status)) return;
    const t = setInterval(() => void load(), 3000);
    return () => clearInterval(t);
  }, [state, load]);

  const customerAi = state?.ai;
  const loadAi = useCallback(async () => {
    const r = await get<AIState>(`${base}/ai`);
    if (r.ok) setAi(r.data);
    return r.ok ? r.data : null;
  }, [base]);
  useEffect(() => { if (customerAi) void loadAi(); }, [customerAi, loadAi]);
  const aiRunning = aiActive(ai?.run?.status);
  const applyRef = useRef<(s: AISuggestions) => number>(() => 0);
  useEffect(() => {
    if (!aiRunning) return;
    const t = setInterval(() => {
      void loadAi().then((a) => {
        const run = a?.run;
        if (run?.status === "READY" && appliedRun.current !== run.id) {
          appliedRun.current = run.id;
          const n = applyRef.current(run.result as AISuggestions);
          setAiMessage(n > 0 ? `AI drafted ${n} change${n === 1 ? "" : "s"}. Each one is marked “AI draft” in the form below: read them, change what is wrong, then build the fixed copy.` : "AI had nothing it could suggest. See the notes below.");
        } else if (run?.status === "FAILED") setAiMessage("");
      });
    }, 3000);
    return () => clearInterval(t);
  }, [aiRunning, loadAi]);

  if (error) return <StatusMessage>{error.detail} {error.code === "needs_audit" && <NextLink href="/workspace/documents" className="underline">Go to your documents</NextLink>}</StatusMessage>;
  if (!state) return <p role="status">Loading.</p>;
  const st = state.structure;
  const fix = state.fix;
  const building = fixActive(fix?.status);
  const done = fix?.status === "READY";
  const reviewer = variant === "reviewer";

  const office = st.kind === "docx" || st.kind === "pptx";
  const chosenTables = (st.tables ?? []).filter((t) => t.editable && tables[t.id]).map((t) => t.id);
  const titledSlides = Object.fromEntries((st.slides ?? []).filter((x) => x.editable && (slideTitles[x.id] ?? "").trim() !== "").map((x) => [x.id, slideTitles[x.id]!.trim()]));
  const fig = (id: string) => st.figures.find((f) => f.id === id);
  /** A person typing into a field takes it over: it is no longer "AI draft". */
  const own = (key: string) => setDrafts((d) => { if (!(key in d)) return d; const rest = { ...d }; delete rest[key]; return rest; });

  /** Put AI drafts into the form, only where the person has not already written something. Returns how many fields were filled. */
  function applySuggestions(sug: AISuggestions): number {
    let n = 0;
    const marks: Record<string, string> = {};
    if (sug.title && !title.trim()) { setTitle(sug.title); marks.title = "AI"; n++; }
    if (sug.language && lang === "keep") {
      const known = LANGUAGES.some((l) => l.id === sug.language);
      setLang(known ? sug.language : "__other"); if (!known) setOtherLang(sug.language); marks.language = "AI"; n++;
    }
    const newAlt: Record<string, string> = {};
    for (const [id, a] of Object.entries(sug.alt ?? {})) if (!(alt[id] ?? "").trim()) { newAlt[id] = a.text; marks[`alt:${id}`] = a.source; n++; }
    if (Object.keys(newAlt).length) setAlt((cur) => ({ ...cur, ...newAlt }));
    const newLevels: Record<string, number> = {};
    for (const [id, lv] of Object.entries(sug.heading_levels ?? {})) if (!levels[id]) { newLevels[id] = lv; marks[`level:${id}`] = "rule"; n++; }
    if (Object.keys(newLevels).length) setLevels((cur) => ({ ...cur, ...newLevels }));
    const newTables: Record<string, boolean> = {};
    for (const id of sug.table_headers ?? []) if (!tables[id]) { newTables[id] = true; marks[`table:${id}`] = "rule"; n++; }
    if (Object.keys(newTables).length) setTables((cur) => ({ ...cur, ...newTables }));
    const newSlides: Record<string, string> = {};
    for (const [id, t] of Object.entries(sug.slide_titles ?? {})) if (!(slideTitles[id] ?? "").trim()) { newSlides[id] = t; marks[`slide:${id}`] = "AI"; n++; }
    if (Object.keys(newSlides).length) setSlideTitles((cur) => ({ ...cur, ...newSlides }));
    setDrafts((d) => ({ ...d, ...marks }));
    setAiUsed(sug);
    return n;
  }
  applyRef.current = applySuggestions;

  async function onSuggest() {
    setProblem(null); setAiMessage("");
    const r = await post<{ id: string }>(`${base}/ai`);
    if (!r.ok) { setProblem(r.problem); return; }
    setAiMessage("AI is reading your document. This usually takes under a minute, and the page updates by itself.");
    await loadAi();
  }
  const note = (key: string, what: string) => key in drafts
    ? `AI draft${drafts[key] === "picture" ? ", written from looking at the picture" : drafts[key] === "text" ? ", written from the words around it (the picture itself was not seen)" : drafts[key] === "rule" ? ", suggested by a fixed rule, not AI" : ""}. ${what}`
    : what;

  function plan(): FixPlan {
    const language = lang === "__other" ? otherLang.trim() : lang === "keep" ? "" : lang;
    return {
      title: title.trim() || undefined,
      language: language || undefined,
      alt: Object.fromEntries(Object.entries(alt).filter(([, v]) => v.trim() !== "")),
      heading_levels: Object.fromEntries(st.headings.filter((h) => h.id && levels[h.id] && levels[h.id] !== h.level).map((h) => [h.id as string, levels[h.id as string] as number])),
      ...(chosenTables.length > 0 && { table_headers: chosenTables }),
      ...(Object.keys(titledSlides).length > 0 && { slide_titles: titledSlides }),
    };
  }

  async function save(): Promise<boolean> {
    setProblem(null);
    const r = await put(base, plan());
    if (!r.ok) { setProblem(r.problem); return false; }
    return true;
  }
  async function onSave() {
    setBusy(true);
    if (await save()) setMessage("Your changes are saved. Nothing has been changed in the file yet.");
    setBusy(false);
  }
  async function onBuild() {
    setBusy(true); setMessage("");
    if (await save()) {
      const r = await post(`${base}/build`);
      if (r.ok) { setMessage("Building the fixed copy. This usually takes under a minute, and the page updates by itself."); await load(); }
      else setProblem(r.problem);
    }
    setBusy(false);
  }

  return (
    <div className="flex flex-col gap-8">
      <p className="max-w-3xl">
        Changes are made to a <strong>copy</strong> of <span className="[overflow-wrap:anywhere]">{state.document.filename}</span>. The original is never changed.
        {reviewer ? " Building the copy checks it again. It does not use any of the customer's document pages." : ` Building the copy checks it again and uses ${state.document.page_count ?? 1} of your document pages.`}
      </p>
      <p className="max-w-3xl text-fg-muted">{reviewer ? "Page previews are not available yet: open the original to find an image by its page number." : office ? "Page previews are not available yet: each image is named by where it is in the file, and the words around it are shown to help you find it." : "You can describe images and change heading levels because this file has tags. Page previews are not available yet: to find an image, open the original and look at the page shown."}</p>

      {(building || done || fix?.status === "FAILED") && (
        <section aria-labelledby="result" className="flex max-w-3xl flex-col gap-3 border border-border p-4">
          <h2 id="result" className="text-xl font-bold">{building ? "Building your fixed copy" : done ? "Your fixed copy is ready" : "The fixed copy could not be made"}</h2>
          {building && <p role="status">Working on it.</p>}
          {fix?.status === "FAILED" && <p>{fix.error_detail}</p>}
          {done && fix.result.before && fix.result.after && (
            <>
              <p>Before: {fix.result.before.findings} problem{fix.result.before.findings === 1 ? "" : "s"} (<Counts by={fix.result.before.by_severity} />).</p>
              <p>After: {fix.result.after.findings} problem{fix.result.after.findings === 1 ? "" : "s"} (<Counts by={fix.result.after.by_severity} />).</p>
              {(fix.result.resolved ?? []).length > 0 && (
                <div><h3 className="font-semibold">Fixed</h3><ul className="list-disc pl-6">{fix.result.resolved!.map((r) => <li key={r.rule_id}>{r.title}</li>)}</ul></div>
              )}
              {(fix.result.remaining ?? []).length > 0 && (
                <div><h3 className="font-semibold">Still to do</h3><ul className="list-disc pl-6">{fix.result.remaining!.map((r) => <li key={r.rule_id}>{SEVERITY_LABEL[r.severity]}: {r.title}</li>)}</ul></div>
              )}
              <p><strong>Not a guarantee.</strong> A person still needs to check that the alternative text is meaningful and the reading order makes sense.</p>
              <div className="flex flex-wrap gap-3">
                <Button onPress={() => downloadCopy(fix)}>{reviewer ? "Download the fixed copy to check it" : "Download the fixed copy"}</Button>
                {!reviewer && <NextLink href="/workspace/documents" className="inline-flex min-h-11 items-center underline">Back to your documents</NextLink>}
              </div>
            </>
          )}
        </section>
      )}

      {customerAi && !reviewer && (
        <section aria-labelledby="ai-fix" className="flex max-w-3xl flex-col gap-3 border border-border p-4">
          <h2 id="ai-fix" className="text-xl font-bold">Fix with AI</h2>
          <p>AI reads your document and drafts a title and language, a description for each image{st.kind === "pptx" ? ", and a title for each untitled slide" : ""}. It describes a picture by looking at it when a model that can see is set up; otherwise it uses the words around it. It also offers to put skipped heading levels back in order and to give tables a header row. Every draft appears in the form below, marked “AI draft”.</p>
          <p><strong>You stay in charge.</strong> Nothing changes in your file until you build the fixed copy, you can change or clear any draft, and drafts can be wrong, so read each one. Drafting uses none of your document pages.</p>
          {!customerAi.available && <p>{customerAi.why}</p>}
          {customerAi.available && (
            <div>
              <Button onPress={() => void onSuggest()} isDisabled={aiRunning || building} isPending={aiRunning} pendingLabel="AI is working">Suggest fixes with AI</Button>
            </div>
          )}
          <div role="status" className="min-h-6">{aiMessage}</div>
          {ai?.run?.status === "FAILED" && <p role="alert" className="font-semibold text-danger">{ai.run.error_detail}</p>}
          {ai?.run?.status === "READY" && !aiRunning && appliedRun.current !== ai.run.id && !aiUsed && (
            <div>
              <Button variant="secondary" onPress={() => { appliedRun.current = ai.run!.id; const n = applySuggestions(ai.run!.result as AISuggestions); setAiMessage(n > 0 ? `Filled ${n} field${n === 1 ? "" : "s"} from the last AI suggestions. Fields you had already filled in were left alone.` : "Nothing to fill: you have already filled in everything the AI suggested."); }}>Use the last AI suggestions</Button>
            </div>
          )}
          {aiUsed && ((aiUsed.notes ?? []).length > 0 || (aiUsed.skipped ?? []).length > 0) && (
            <div>
              <h3 className="font-semibold">Things AI could not do</h3>
              <ul className="list-disc pl-6">
                {(aiUsed.notes ?? []).map((n) => <li key={n}>{n}</li>)}
                {(aiUsed.skipped ?? []).map((k, i) => { const f = fig(k.id); const label = f?.where ?? (f?.page ? `Image on page ${f.page}` : ""); return <li key={`${k.id}-${i}`}>{label ? `${label}: ` : ""}{k.why}</li>; })}
              </ul>
            </div>
          )}
        </section>
      )}

      <div role="status" className="min-h-6">{message}</div>
      {problem && (
        <p role="alert" className="font-semibold text-danger">
          {problem.detail} {(problem.code === "quota_exceeded" || problem.code === "subscription_locked") && <NextLink href="/org" className="underline">See your plan</NextLink>}
        </p>
      )}

      <form className="flex max-w-3xl flex-col gap-8" onSubmit={(e) => { e.preventDefault(); void onBuild(); }}>
        <fieldset className="flex flex-col gap-3" disabled={building}>
          <legend className="text-xl font-bold">Document properties</legend>
          <TextField id="field-title" label="Title" value={title} onChange={(v) => { setTitle(v); own("title"); }} description={note("title", st.title ? `Now: ${st.title}` : "Not set. A screen reader announces the title when the file opens.")} />
          <Select label="Language" value={lang} onChange={(k) => { setLang(String(k ?? "keep")); own("language"); }} options={LANGUAGES} />
          {"language" in drafts && <p className="text-sm text-fg-muted">AI draft: check that the language is right.</p>}
          {lang === "__other" && <TextField id="field-language" label="Language code" value={otherLang} onChange={setOtherLang} description="For example fr-CA or pa." />}
          <p className="text-sm text-fg-muted">{st.language ? `The file currently says it is in: ${st.language}.` : "The file does not say what language it is in."}</p>
        </fieldset>

        {!st.has_structure && (
          <StatusMessage>This file has no tags, so image descriptions and heading levels cannot be changed here. Re-export it from the original document with tagging switched on, or use a PDF accessibility tool.</StatusMessage>
        )}

        {st.has_structure && (
          <fieldset className="flex flex-col gap-4" disabled={building}>
            <legend className="text-xl font-bold">Images ({st.figures.length})</legend>
            {st.figures.length === 0 && <p>{office ? "No images or charts need a description in this file." : "No images are tagged in this file."}</p>}
            {st.figures.map((f, i) => f.editable && f.id && (
              <TextArea key={f.id} label={`Alternative text for ${f.where ? f.where.toLowerCase().replace(/^image/, "image") : `image ${i + 1}${f.page ? `, on page ${f.page}` : ""}`}`} value={alt[f.id] ?? ""}
                onChange={(v) => { setAlt({ ...alt, [f.id as string]: v }); own(`alt:${f.id}`); }}
                description={note(`alt:${f.id}`, `${f.state === "filename" ? `Now: “${f.alt}”, which is a label, not a description. ` : f.alt ? `Now: “${f.alt}”. ` : "No description yet. "}Say what the image shows or what it is for, in a short sentence. Leave blank to keep as it is.`)} />
            ))}
          </fieldset>
        )}

        {st.has_structure && st.kind !== "pptx" && (
          <fieldset className="flex flex-col gap-4" disabled={building}>
            <legend className="text-xl font-bold">Headings ({st.headings.length})</legend>
            <p className="text-sm text-fg-muted">Headings should go in order: level 1, then 2, then 3, without skipping. {st.kind === "docx" ? "Changing a level gives that paragraph the matching Heading style, so its font and size may change to match that style." : "Change the level here; the text and layout stay as they are."}</p>
            {st.headings.length === 0 && <p>{office ? "No headings were found in this document." : "No headings are tagged in this file."}</p>}
            {st.headings.map((h) => h.id && h.editable && (
              <div key={h.id} className="flex flex-col gap-1">
                <Select label={`Level of the heading “${h.text || "text not available"}”${h.page ? `, page ${h.page}` : ""}`}
                  value={String(levels[h.id] ?? h.level)} onChange={(k) => { setLevels({ ...levels, [h.id as string]: Number(k) }); own(`level:${h.id}`); }} options={LEVELS} />
                {`level:${h.id}` in drafts && <p className="text-sm text-fg-muted">Suggested: this level follows the one before it, with none skipped. Change it if it is not right.</p>}
              </div>
            ))}
          </fieldset>
        )}

        {(st.tables ?? []).some((t) => t.editable) && (
          <fieldset className="flex flex-col gap-2" disabled={building}>
            <legend className="text-xl font-bold">Table header rows</legend>
            <p className="text-sm text-fg-muted">A screen reader needs to know which row holds the column headings. Tick a table only if its first row is headings, not data.</p>
            {(st.tables ?? []).filter((t) => t.editable).map((t) => (
              <Checkbox key={t.id} label={`Use the first row as the header row: ${t.where}`} description={`table:${t.id}` in drafts ? "Suggested because this table has no header row. Untick it if its first row is data." : undefined}
                isSelected={!!tables[t.id]} onChange={(v) => { setTables({ ...tables, [t.id]: v }); own(`table:${t.id}`); }} />
            ))}
          </fieldset>
        )}

        {(st.slides ?? []).some((x) => x.editable) && (
          <fieldset className="flex flex-col gap-4" disabled={building}>
            <legend className="text-xl font-bold">Slides without a title</legend>
            <p className="text-sm text-fg-muted">Every slide needs a title so a screen reader user can find their way. The title is placed where a screen reader reads it first (just above the slide, or in the slide&apos;s empty title box if it has one), so the slide looks the same. Leave blank to keep as it is.</p>
            {(st.slides ?? []).filter((x) => x.editable).map((x) => (
              <TextField key={x.id} id={`slide-${x.number}`} label={`Title for slide ${x.number}`} value={slideTitles[x.id] ?? ""}
                onChange={(v) => { setSlideTitles({ ...slideTitles, [x.id]: v }); own(`slide:${x.id}`); }}
                description={note(`slide:${x.id}`, x.text ? `Text on the slide: “${x.text}”` : "This slide has no text.")} />
            ))}
          </fieldset>
        )}

        <div className="flex flex-wrap gap-3">
          <Button type="submit" isPending={busy} pendingLabel="Working" isDisabled={building}>Build the fixed copy</Button>
          <Button variant="secondary" isDisabled={busy || building} onPress={() => void onSave()}>Save for later</Button>
        </div>
      </form>
    </div>
  );
}
