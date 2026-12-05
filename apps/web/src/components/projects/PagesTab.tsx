"use client";

import NextLink from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { Button, Checkbox, Dialog, ErrorSummary, Form, Select, StatusMessage, TextArea, TextField, notify } from "@a11y/ui";
import { useForm } from "@/components/useForm";
import { get, patch, post, postFile, type Problem } from "@/lib/api";
import { formatDate } from "@/lib/billing";
import {
  SOURCE_LABEL, STATE_LABEL,
  type AddPagesResult, type AuditPreview, type DiscoveryStatus, type PageRow, type PageState, type PagesResponse, type Project, type SelectResult,
} from "@/lib/projects";
import { Section, td, th } from "./shared";

const PAGE = 50;
type StateFilter = PageState | "all" | "new";

function when(iso: string | null) { return iso ? formatDate(iso) : "Never"; }
function path(url: string) { try { const u = new URL(url); return u.pathname + u.search || "/"; } catch { return url; } }
function problemText(p: Problem) {
  return p.code === "quota_exceeded" || p.code === "feature_not_in_plan" ? `${p.detail} See your plan on the Organisation page.` : p.detail;
}

// --- finding pages --------------------------------------------------------------------------------------------------------
function FindPages({ project, canRun, onDone }: { project: Project; canRun: boolean; onDone: () => void }) {
  const [status, setStatus] = useState<DiscoveryStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [announce, setAnnounce] = useState("");
  const lastKey = useRef("");
  const wasActive = useRef(false);

  const load = useCallback(async () => {
    const r = await get<DiscoveryStatus>(`/projects/${project.id}/discovery`);
    if (!r.ok) return;
    setStatus(r.data);
    const a = r.data.active;
    // One polite announcement per milestone, never one per poll.
    const key = a ? `${a.status}:${Math.floor(a.pages_found / 25)}` : `done:${r.data.last?.id ?? ""}:${r.data.last?.status ?? ""}`;
    if (key !== lastKey.current) {
      lastKey.current = key;
      if (a) setAnnounce(a.status === "QUEUED" ? "Waiting to start looking for pages." : `Looking for pages: ${a.pages_found} found so far.`);
      else if (r.data.last && wasActive.current) setAnnounce(r.data.last.status === "SUCCEEDED" ? `Finished. ${r.data.last.pages_found} pages found.` : "The search for pages did not finish.");
    }
    if (wasActive.current && !a) onDone();
    wasActive.current = !!a;
  }, [project.id, onDone]);

  useEffect(() => { void load(); }, [load]);
  const active = status?.active;
  useEffect(() => {
    if (!active) return;
    const t = setInterval(() => void load(), 2500);
    return () => clearInterval(t);
  }, [active, load]);

  const last = status?.last;
  const diff = last?.diff;
  return (
    <Section id="find-h" title="Find pages" intro="Looks through your sitemap and the links on your site to list its pages. It does not run any accessibility checks and uses no audit credits.">
      {error && <StatusMessage>{error}</StatusMessage>}
      <div className="flex flex-wrap items-center gap-4">
        {canRun ? (
          <Button isPending={starting || !!active} pendingLabel={active ? "Looking for pages" : "Starting"} isDisabled={!!active}
            onPress={async () => {
              setStarting(true); setError(null);
              const r = await post(`/projects/${project.id}/discovery`);
              setStarting(false);
              if (r.ok) { lastKey.current = ""; await load(); } else setError(problemText(r.problem));
            }}>
            {last ? "Find pages again" : "Find pages"}
          </Button>
        ) : <p className="text-fg-muted">Contributors and managers can look for pages.</p>}
        {active && <p>{active.status === "QUEUED" ? "Waiting to start." : `Looking for pages: ${active.pages_found} found so far.`}</p>}
      </div>
      <p role="status" className="a11y-sr-only">{announce}</p>
      {status && !status.verified && (
        <p className="a11y-note max-w-2xl">Until you verify that you own {project.host}, up to {active?.max_pages ?? 50} pages can be listed. Open the Settings tab and find “Site and verification” to lift that limit.</p>
      )}
      {last?.status === "FAILED" && !active && <StatusMessage>The last search did not finish. {last.error_detail}</StatusMessage>}
      {last?.status === "SUCCEEDED" && !active && (
        <div className="flex max-w-3xl flex-col gap-2">
          <p><span className="font-semibold">Last search:</span> {when(last.finished_at)}. {last.pages_found} {last.pages_found === 1 ? "page" : "pages"} looked at: {last.pages_new} new, {last.pages_removed} gone from the site, {last.pages_changed} changed.</p>
          {last.capped && <p className="a11y-note">The search stopped at the limit of {last.max_pages} pages{last.verified ? " that your plan allows" : ", which is the limit until you verify the site"}. Pages it did not reach were not marked as gone.</p>}
          {diff && (diff.new.length + diff.removed.length + diff.changed.length > 0) && (
            <details className="border-2 border-fg p-3">
              <summary className="min-h-6 cursor-default font-bold">What changed since the search before</summary>
              <div className="mt-2 flex flex-col gap-3">
                {diff.new.length > 0 && <div><h3 className="font-bold">New ({last.pages_new})</h3><ul className="list-disc pl-6 [overflow-wrap:anywhere]">{diff.new.map((u) => <li key={u}>{path(u)}</li>)}</ul></div>}
                {diff.removed.length > 0 && <div><h3 className="font-bold">Gone from the site ({last.pages_removed})</h3><ul className="list-disc pl-6 [overflow-wrap:anywhere]">{diff.removed.map((u) => <li key={u}>{path(u)}</li>)}</ul></div>}
                {diff.changed.length > 0 && <div><h3 className="font-bold">Changed ({last.pages_changed})</h3><ul className="list-disc pl-6 [overflow-wrap:anywhere]">{diff.changed.map((c) => <li key={c.url}>{path(c.url)}: {c.what.join(", ")}</li>)}</ul></div>}
              </div>
              {(diff.skipped_for_plan_cap > 0 || diff.robots_blocked > 0) && <p className="mt-2 text-sm text-fg-muted">{diff.skipped_for_plan_cap > 0 ? `${diff.skipped_for_plan_cap} pages were not added because of your plan's limit. ` : ""}{diff.robots_blocked > 0 ? `${diff.robots_blocked} pages were skipped because robots.txt asks visitors like us not to open them.` : ""}</p>}
            </details>
          )}
        </div>
      )}
    </Section>
  );
}

// --- adding pages and exclude patterns -------------------------------------------------------------------------------------------
function AddPages({ project, onAdded }: { project: Project; onAdded: () => void }) {
  const [text, setText] = useState("");
  const [result, setResult] = useState<AddPagesResult | null>(null);
  const form = useForm();
  const show = (r: AddPagesResult) => { setResult(r); if (r.added) { notify({ title: `${r.added} ${r.added === 1 ? "page" : "pages"} added`, kind: "success" }); onAdded(); } };
  return (
    <Section id="add-h" title="Add pages" intro="Pages that are not linked or in your sitemap can be added by hand or from a file. Added pages are checked the next time you look for pages.">
      <ErrorSummary errors={form.errors} />
      <Form className="flex flex-col gap-4" onSubmit={async (e) => {
        e.preventDefault();
        const urls = text.split("\n").map((x) => x.trim()).filter(Boolean);
        await form.submit(async () => { const r = await post<AddPagesResult>(`/projects/${project.id}/pages`, { urls }); if (r.ok) { show(r.data); setText(""); return null; } return { ...r.problem, field: "urls" }; });
      }}>
        <TextArea id="field-urls" label="Web addresses" description="One address per line. They must be on this project's site." value={text} onChange={setText} rows={4} error={form.fieldError("urls")} />
        <div><Button type="submit" variant="secondary" isPending={form.submitting} pendingLabel="Adding pages" isDisabled={!text.trim()}>Add pages</Button></div>
      </Form>
      <label className="flex min-w-0 max-w-full flex-col gap-1">
        <span className="font-semibold">Or upload a CSV file</span>
        <span className="text-sm text-fg-muted">A column named url, address or page, or one address per line. Up to 1 MB.</span>
        <input id="field-file" type="file" accept=".csv,.txt,text/csv,text/plain" className="min-h-11 w-full max-w-full border-2 border-fg p-2"
          onChange={async (e) => {
            const f = e.target.files?.[0]; e.target.value = "";
            if (!f) return;
            await form.submit(async () => { const r = await postFile<AddPagesResult>(`/projects/${project.id}/pages/import`, f); if (r.ok) { show(r.data); return null; } return { ...r.problem, field: "file" }; });
          }} />
      </label>
      {result && (
        <div role="status" className="flex flex-col gap-1">
          <p>{result.added} added{result.already_in_list ? `, ${result.already_in_list} already in the list` : ""}{result.rejected_count ? `, ${result.rejected_count} not added` : ""}.</p>
          {result.rejected.length > 0 && <ul className="list-disc pl-6 text-sm [overflow-wrap:anywhere]">{result.rejected.slice(0, 10).map((r, i) => <li key={i}><span className="font-semibold">{r.url}</span>: {r.reason}</li>)}</ul>}
        </div>
      )}
    </Section>
  );
}

function ExcludePatterns({ project, canEdit, reload }: { project: Project; canEdit: boolean; reload: () => void }) {
  const cs = project.crawl_settings;
  const [text, setText] = useState((cs.exclude ?? []).join("\n"));
  const form = useForm();
  return (
    <Section id="exclude-h" title="Leave pages out" intro="Addresses that match a pattern are left out of the list and of audits. For example /admin/* leaves out everything under /admin. You can also exclude a single page in the table.">
      {canEdit ? (
        <>
          <ErrorSummary errors={form.errors} />
          <Form className="flex flex-col gap-4" onSubmit={async (e) => {
            e.preventDefault();
            const ok = await form.submit(async () => {
              const r = await patch(`/projects/${project.id}`, { crawl_settings: { max_depth: cs.max_depth ?? 3, politeness_delay_ms: cs.politeness_delay_ms ?? 250, exclude: text.split("\n").map((x) => x.trim()).filter(Boolean) } });
              return r.ok ? null : { ...r.problem, field: "exclude" };
            });
            if (ok) { notify({ title: "Patterns saved", kind: "success" }); reload(); }
          }}>
            <TextArea id="field-exclude" label="Patterns to leave out" description="One per line. Matched against the path and query of each address." value={text} onChange={setText} rows={3} error={form.fieldError("exclude")} />
            <div><Button type="submit" variant="secondary" isPending={form.submitting} pendingLabel="Saving patterns">Save patterns</Button></div>
          </Form>
        </>
      ) : <p>{(cs.exclude ?? []).length ? `Left out: ${(cs.exclude ?? []).join(", ")}` : "No patterns."}</p>}
    </Section>
  );
}

// --- the list -----------------------------------------------------------------------------------------------------------------
function describe(p: PageRow) {
  if (p.state === "error") return p.error_detail ?? "Could not be read";
  if (p.state === "redirect") return `Redirects to ${path(p.redirect_to ?? "")}`;
  if (p.state === "excluded") return p.excluded_by === "pattern" ? "Excluded by a pattern" : "Excluded by hand";
  return STATE_LABEL[p.state];
}

const auditable = (p: PageRow) => p.state === "ok" || p.state === "unchecked";

function PageList({ project, canEdit, version, refresh, selected, setSelected, announce }: {
  project: Project; canEdit: boolean; version: number; refresh: () => void;
  selected: Set<string>; setSelected: (s: Set<string>, why?: string) => void; announce: string;
}) {
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const [state, setState] = useState<StateFilter>("all");
  const [section, setSection] = useState("__all");
  const [template, setTemplate] = useState("__all");
  const [sort, setSort] = useState("address");
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<PagesResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState("");
  const [picking, setPicking] = useState(false);

  useEffect(() => { const t = setTimeout(() => { setSearch(q); setOffset(0); }, 300); return () => clearTimeout(t); }, [q]);
  useEffect(() => {
    const qs = new URLSearchParams({ limit: String(PAGE), offset: String(offset), sort });
    if (search) qs.set("q", search);
    if (state !== "all") qs.set("state", state);
    if (section !== "__all") qs.set("section", section === "" ? "(home)" : section);
    if (template !== "__all") qs.set("template", template);
    let live = true;
    void get<PagesResponse>(`/projects/${project.id}/pages?${qs}`).then((r) => { if (!live) return; if (r.ok) { setData(r.data); setError(null); } else setError(r.problem.detail); });
    return () => { live = false; };
  }, [project.id, search, state, section, template, sort, offset, version]);

  if (error) return <StatusMessage>{error}</StatusMessage>;
  if (!data) return <p role="status">Loading pages.</p>;
  const c = data.counts;
  const filtered = search || state !== "all" || section !== "__all" || template !== "__all";
  const reset = () => { setQ(""); setSearch(""); setState("all"); setSection("__all"); setTemplate("__all"); setOffset(0); };
  const toggle = async (p: PageRow) => {
    const r = await patch(`/projects/${project.id}/pages/${p.id}`, { excluded: !p.excluded });
    if (r.ok) { setMessage(`${path(p.url)} ${p.excluded ? "will be included again" : "is now excluded"}.`); refresh(); } else setError(r.problem.detail);
  };
  const rowsOk = data.pages.filter(auditable);
  const onPage = rowsOk.filter((p) => selected.has(p.id)).length;
  const toggleAll = (on: boolean) => {
    const next = new Set(selected);
    for (const p of rowsOk) { if (on) next.add(p.id); else next.delete(p.id); }
    setSelected(next, on ? `${rowsOk.length} pages on this page of the list selected.` : undefined);
  };
  const toggleOne = (p: PageRow, on: boolean) => {
    const next = new Set(selected);
    if (on) next.add(p.id); else next.delete(p.id);
    setSelected(next);
  };
  // "Select all that match" and "one page per template" ask the server, so they cover every page of the filter, not only this page of the list.
  const pick = async (onePer: boolean) => {
    setPicking(true);
    const qs = new URLSearchParams();
    if (search) qs.set("q", search);
    if (state === "ok" || state === "unchecked" || state === "new") qs.set("state", state);
    if (section !== "__all") qs.set("section", section === "" ? "(home)" : section);
    if (template !== "__all") qs.set("template", template);
    if (onePer) qs.set("one_per_template", "true");
    const r = await get<SelectResult>(`/projects/${project.id}/pages/select?${qs}`);
    setPicking(false);
    if (!r.ok) { setError(r.problem.detail); return; }
    const d = r.data;
    const extra = [
      d.not_auditable ? `${d.not_auditable} could not be chosen because they cannot be audited` : "",
      d.without_known_template ? `${d.without_known_template} were left out because their layout is not known yet` : "",
      d.over_audit_limit ? `One audit can cover ${d.max_per_audit} pages, so choose fewer before starting` : "",
    ].filter(Boolean).join(". ");
    setSelected(new Set(d.ids), `${d.count} ${d.count === 1 ? "page" : "pages"} selected${onePer ? ", one for each layout" : ""}.${extra ? ` ${extra}.` : ""}`);
  };
  const stateOptions: Array<{ id: StateFilter; label: string }> = [
    { id: "all", label: `All pages (${c.all})` }, { id: "ok", label: `Found (${c.ok})` }, { id: "redirect", label: `Redirects (${c.redirect})` },
    { id: "error", label: `Problems (${c.error})` }, { id: "blocked", label: `Blocked by robots.txt (${c.blocked})` },
    { id: "excluded", label: `Excluded (${c.excluded})` }, { id: "unchecked", label: `Not checked yet (${c.unchecked})` },
    { id: "removed", label: `Gone from the site (${c.removed})` }, { id: "new", label: "New since the last search" },
  ];
  return (
    <Section id="list-h" title="Pages">
      <div className="grid max-w-5xl gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <TextField label="Search" description="Address or title" type="search" value={q} onChange={setQ} />
        <Select label="Show" value={state} onChange={(k) => { setState(String(k) as StateFilter); setOffset(0); }} options={stateOptions} />
        <Select label="Section" value={section} onChange={(k) => { setSection(String(k)); setOffset(0); }}
          options={[{ id: "__all", label: "All sections" }, ...data.sections.map((s) => ({ id: s.section, label: `${s.section || "Home"} (${s.pages})` }))]} />
        <Select label="Sort by" value={sort} onChange={(k) => { setSort(String(k)); setOffset(0); }}
          options={[{ id: "address", label: "Address" }, { id: "title", label: "Title" }, { id: "section", label: "Section" }, { id: "depth", label: "Depth" }, { id: "seen", label: "Last seen" }, { id: "added", label: "Newest first" }]} />
      </div>
      {data.templates.length > 0 && (
        <details className="max-w-5xl border-2 border-fg p-3">
          <summary className="min-h-6 cursor-default font-bold">Template groups ({data.templates.length})</summary>
          <p className="mt-2 text-fg-muted">Pages built from the same layout share a group. Auditing one page of each group covers most of what the others would show.</p>
          <div className="relative mt-2 overflow-x-auto">
            <table className="w-full min-w-[28rem] border-collapse text-left">
              <caption className="a11y-sr-only">Groups of pages that share a layout</caption>
              <thead><tr><th scope="col" className={th}>Example page</th><th scope="col" className={th}>Pages</th><th scope="col" className={th}>Show</th></tr></thead>
              <tbody>
                {data.templates.map((t, i) => (
                  <tr key={t.key}>
                    <th scope="row" className={`${td} font-normal [overflow-wrap:anywhere]`}>{t.sample_title || path(t.sample_url)}<span className="block text-sm text-fg-muted">{path(t.sample_url)}</span></th>
                    <td className={td}>{t.pages}</td>
                    <td className={td}><Button variant="secondary" onPress={() => { setTemplate(t.key); setOffset(0); setMessage(`Showing the ${t.pages} pages of group ${i + 1}.`); }}>Show pages<span className="a11y-sr-only"> in group {i + 1}, like {t.sample_title || path(t.sample_url)}</span></Button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
      {template !== "__all" && <p>Showing one template group. <Button variant="secondary" onPress={() => { setTemplate("__all"); setOffset(0); }}>Show all templates</Button></p>}
      {canEdit && (
        <div role="group" aria-label="Choose pages to audit" className="flex flex-wrap items-center gap-3">
          <Button variant="secondary" isPending={picking} pendingLabel="Choosing pages" onPress={() => void pick(false)}>
            Select all that match{filtered ? " the filters" : ""}
          </Button>
          <Button variant="secondary" isPending={picking} pendingLabel="Choosing pages" onPress={() => void pick(true)}>One page per template</Button>
          <Button variant="secondary" isDisabled={selected.size === 0} onPress={() => setSelected(new Set(), "Selection cleared.")}>Clear selection</Button>
        </div>
      )}
      <p role="status" className="min-h-6 font-semibold">{announce}</p>
      <p role="status">{message || (data.total === 0 ? (filtered ? "No pages match." : "No pages yet.") : `${data.total} ${data.total === 1 ? "page" : "pages"}${filtered ? " match" : ""}.`)}</p>
      {filtered && <div><Button variant="secondary" onPress={reset}>Clear filters</Button></div>}
      {data.pages.length > 0 && (
        <div className="relative overflow-x-auto">
          <table className="w-full min-w-[48rem] border-collapse text-left">
            <caption className="a11y-sr-only">Pages of {project.name}</caption>
            <thead><tr>
              {canEdit && (
                <th scope="col" className={th}>
                  <Checkbox label="Select every page shown that can be audited" labelHidden isDisabled={rowsOk.length === 0}
                    isSelected={rowsOk.length > 0 && onPage === rowsOk.length} isIndeterminate={onPage > 0 && onPage < rowsOk.length}
                    onChange={toggleAll} />
                </th>
              )}
              <th scope="col" className={th}>Page</th><th scope="col" className={th}>Section</th><th scope="col" className={th}>Status</th>
              <th scope="col" className={th}>Depth</th><th scope="col" className={th}>Last audit</th><th scope="col" className={th}>Source</th>
              {canEdit && <th scope="col" className={th}>Action</th>}
            </tr></thead>
            <tbody>
              {data.pages.map((p) => (
                <tr key={p.id} className="scroll-mb-28">
                  {canEdit && (
                    <td className={td}>
                      <Checkbox label={auditable(p) ? `Select ${p.title || path(p.url)}` : `${p.title || path(p.url)} cannot be audited: ${describe(p)}`} labelHidden
                        isDisabled={!auditable(p)} isSelected={selected.has(p.id)} onChange={(on) => toggleOne(p, on)} />
                    </td>
                  )}
                  <th scope="row" className={`${td} font-normal [overflow-wrap:anywhere]`}>
                    <span className="font-semibold">{p.title || "No title"}</span>
                    <span className="block text-sm text-fg-muted">{path(p.url)}</span>
                  </th>
                  <td className={td}>{p.section || "Home"}</td>
                  <td className={td}>{describe(p)}{p.http_status ? <span className="block text-sm text-fg-muted">HTTP {p.http_status}</span> : null}</td>
                  <td className={td}>{p.depth ?? "Not known"}</td>
                  <td className={td}>{p.last_audited_at ? `${p.last_issues ?? 0} ${p.last_issues === 1 ? "issue" : "issues"}, ${formatDate(p.last_audited_at)}` : "Not audited"}</td>
                  <td className={td}>{SOURCE_LABEL[p.source]}</td>
                  {canEdit && <td className={td}>{p.state === "removed" ? null : <Button variant="secondary" onPress={() => void toggle(p)}>{p.excluded ? "Include" : "Exclude"}<span className="a11y-sr-only"> {path(p.url)}</span></Button>}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data.total > PAGE && (
        <nav aria-label="Pages of the page list" className="flex flex-wrap items-center gap-3">
          <Button variant="secondary" isDisabled={offset === 0} onPress={() => setOffset(Math.max(0, offset - PAGE))}>Previous page</Button>
          <span>Showing {offset + 1} to {Math.min(offset + PAGE, data.total)} of {data.total}</span>
          <Button variant="secondary" isDisabled={offset + PAGE >= data.total} onPress={() => setOffset(offset + PAGE)}>Next page</Button>
        </nav>
      )}
      {data.total === 0 && !filtered && <p><NextLink href="#find-h" className="underline underline-offset-4">Find pages</NextLink> to fill this list.</p>}
    </Section>
  );
}

function Money({ n, one, many }: { n: number; one: string; many: string }) { return <>{n} {n === 1 ? one : many}</>; }

/** The cost preview: pages, credits, the balance now and after, and anything that stops the audit. Nothing is reserved until Start audit. */
function AuditDialog({ project, ids, isOpen, onOpenChange }: { project: Project; ids: string[]; isOpen: boolean; onOpenChange: (o: boolean) => void }) {
  const router = useRouter();
  const [preview, setPreview] = useState<AuditPreview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [asVisitor, setAsVisitor] = useState(false);
  useEffect(() => {
    if (!isOpen) return;
    setPreview(null); setError(null); setAsVisitor(false);
    let live = true;
    void post<AuditPreview>(`/projects/${project.id}/audits/preview`, { page_ids: ids }).then((r) => { if (!live) return; if (r.ok) setPreview(r.data); else setError(r.problem.detail); });
    return () => { live = false; };
  }, [isOpen, project.id, ids]);
  const b = preview?.balance;
  const signIn = preview?.sign_in ?? "none";
  const blocked = (signIn === "paused" || signIn === "not_available") && !asVisitor;
  return (
    <Dialog title="Audit the chosen pages" isOpen={isOpen} onOpenChange={onOpenChange}>
      <div className="flex flex-col gap-3">
        {error && <StatusMessage>{error}</StatusMessage>}
        {!preview && !error && <p role="status">Working out the cost.</p>}
        {preview && b && (
          <>
            <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1">
              <dt className="font-semibold">Pages to audit</dt><dd>{preview.pages}</dd>
              <dt className="font-semibold">Credits needed</dt><dd>{preview.credits}</dd>
              <dt className="font-semibold">Credits left this month</dt><dd>{b.unlimited ? "No monthly limit" : b.left}</dd>
              {!b.unlimited && <><dt className="font-semibold">Left after this audit</dt><dd>{b.left_after}</dd></>}
            </dl>
            <p className="text-sm text-fg-muted">{preview.note}</p>
            {preview.skipped_count > 0 && (
              <details className="border-2 border-fg p-2">
                <summary className="min-h-6 cursor-default font-bold"><Money n={preview.skipped_count} one="chosen page is" many="chosen pages are" /> not included</summary>
                <ul className="mt-2 list-disc pl-6 text-sm [overflow-wrap:anywhere]">{preview.skipped.map((x) => <li key={x.id}>{x.url ? path(x.url) : "A page"}: {x.reason}</li>)}</ul>
              </details>
            )}
            {preview.problems.length > 0 && (
              <div role="alert" className="border-2 border-danger bg-danger-bg p-3 text-danger-fg">
                <ul className="list-disc pl-5">{preview.problems.map((x) => <li key={x.code}>{x.detail}{x.code === "not_enough_credits" && <> <NextLink href="/org" className="underline">See your plan</NextLink>.</>}</li>)}</ul>
              </div>
            )}
            {signIn === "ready" && <p><span className="font-semibold">Signed in.</span> The audit signs in with this project&apos;s test account first, then opens only the chosen pages.</p>}
            {(signIn === "paused" || signIn === "not_available") && (
              <div role="alert" className="border-2 border-danger bg-danger-bg p-3 text-danger-fg">
                {signIn === "paused" ? "This project's login is paused because signing in failed three times in a row. Test it in Settings, or audit as a visitor." : "Signed-in audits are not available for your account at the moment. You can audit as a visitor."}
              </div>
            )}
            {signIn !== "none" && signIn !== "off" && <Checkbox label="Audit as a visitor instead (do not sign in)" isSelected={asVisitor} onChange={setAsVisitor} />}
            <p className="text-sm">Checked against: {preview.standards.map((x) => x.replace(/_/g, " ")).join(", ")}. You can change the project&apos;s standards in its settings.</p>
            <div>
              <Button isDisabled={!preview.can_start || blocked} isPending={starting} pendingLabel="Starting the audit" onPress={async () => {
                setStarting(true); setError(null);
                const r = await post<{ id: string }>(`/projects/${project.id}/audits`, { page_ids: ids, ...(signIn !== "none" && signIn !== "off" ? { signed_in: asVisitor ? false : signIn === "ready" ? true : undefined } : {}) });
                setStarting(false);
                if (r.ok) router.push(`/workspace/scan?id=${r.data.id}`); else setError(r.problem.detail);
              }}>Start audit of {preview.pages} {preview.pages === 1 ? "page" : "pages"}</Button>
            </div>
          </>
        )}
      </div>
    </Dialog>
  );
}

/** Stays at the bottom of the window while pages are chosen. The page keeps room below so that a focused row is never hidden behind it (SC 2.4.11). */
function ActionBar({ count, onReview, onClear }: { count: number; onReview: () => void; onClear: () => void }) {
  useEffect(() => {
    const root = document.documentElement;
    const before = root.style.scrollPaddingBottom;
    root.style.scrollPaddingBottom = "7rem";
    return () => { root.style.scrollPaddingBottom = before; };
  }, []);
  return (
    <div role="region" aria-label="Chosen pages" className="sticky bottom-0 z-10 -mx-1 flex flex-wrap items-center gap-3 border-t-4 border-fg bg-bg px-4 py-3 shadow-lift">
      <p className="font-bold">{count} {count === 1 ? "page" : "pages"} chosen</p>
      <Button onPress={onReview}>Review cost and audit</Button>
      <Button variant="secondary" onPress={onClear}>Clear selection</Button>
    </div>
  );
}

export function PagesTab({ project, reload, selected, setSelectedRaw }: { project: Project; reload: () => void; selected: Set<string>; setSelectedRaw: (s: Set<string>) => void }) {
  const [version, setVersion] = useState(0);
  const bump = useCallback(() => setVersion((v) => v + 1), []);
  const [announce, setAnnounce] = useState("");
  const [open, setOpen] = useState(false);
  // Every change says how many pages are chosen now, politely, so a screen reader hears the count without moving focus.
  const setSelected = useCallback((next: Set<string>, why?: string) => {
    setSelectedRaw(next);
    setAnnounce(why ?? `${next.size} ${next.size === 1 ? "page" : "pages"} selected.`);
  }, [setSelectedRaw]);
  const ids = useMemo(() => [...selected], [selected]);
  const canRun = (project.role === "manager" || project.role === "contributor") && !project.archived;
  return (
    <div className="flex flex-col gap-10">
      {project.archived && <StatusMessage>This project is archived and read-only.</StatusMessage>}
      {!project.url ? <StatusMessage>This project has no site address, so there are no pages to look for.</StatusMessage> : (
        <>
          <FindPages project={project} canRun={canRun} onDone={bump} />
          <PageList project={project} canEdit={canRun} version={version} refresh={bump} selected={selected} setSelected={setSelected} announce={announce} />
          {canRun && selected.size > 0 && <ActionBar count={selected.size} onReview={() => setOpen(true)} onClear={() => setSelected(new Set(), "Selection cleared.")} />}
          {canRun && <AuditDialog project={project} ids={ids} isOpen={open} onOpenChange={setOpen} />}
          {canRun && <AddPages project={project} onAdded={bump} />}
          <ExcludePatterns key={project.updated_at} project={project} canEdit={canRun && project.role === "manager"} reload={() => { reload(); bump(); }} />
        </>
      )}
    </div>
  );
}
