"use client";

import NextLink from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { Button, Select, StatusMessage } from "@a11y/ui";
import { FixSuggestion } from "@/components/FixSuggestion";
import { Page } from "@/components/Page";
import { PageShot } from "@/components/PageShot";
import { RequireAuth } from "@/components/RequireAuth";
import { RuleGuidance } from "@/components/RuleGuidance";
import { get } from "@/lib/api";
import { useFlags } from "@/lib/flags";
import { formatDate } from "@/lib/billing";
import type { AuditsResponse, ProjectList } from "@/lib/projects";
import { useApi } from "@/lib/useApi";
import { CONFIDENCE_LABEL, KIND_LABEL, SEVERITY_ICON, SEVERITY_LABEL, pagePath, type Finding, type Kind, type ScanDetail, type Severity } from "@/lib/scans";

const BATCH = 100;
const SEVERITIES: Severity[] = ["critical", "serious", "moderate", "minor"];
const KINDS: Kind[] = ["violation", "needs_review"];

function Workbench({ id, initialPage }: { id: string; initialPage: string }) {
  const router = useRouter();
  const [scan, setScan] = useState<ScanDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [kind, setKind] = useState<Kind>("violation");
  const [severity, setSeverity] = useState("all");
  const [pageId, setPageId] = useState(initialPage);
  const [items, setItems] = useState<Finding[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  const [current, setCurrent] = useState<string | null>(null);
  const [whole, setWhole] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const buttons = useRef<Record<string, HTMLButtonElement | null>>({});

  useEffect(() => { void get<ScanDetail>(`/scans/${id}`).then((r) => (r.ok ? setScan(r.data) : setError(r.problem.detail))); }, [id]);

  const fetchPage = useCallback(async (offset: number) => {
    const q = new URLSearchParams({ kind, limit: String(BATCH), offset: String(offset) });
    if (severity !== "all") q.set("severity", severity);
    if (pageId !== "all") q.set("page_id", pageId);
    const r = await get<{ total: number; findings: Finding[] }>(`/scans/${id}/findings?${q}`);
    if (!r.ok) { setError(r.problem.detail); return; }
    setTotal(r.data.total);
    setItems((prev) => (offset === 0 ? r.data.findings : [...prev, ...r.data.findings]));
  }, [id, kind, severity, pageId]);

  const done = scan?.status === "SUCCEEDED";
  const flags = useFlags();
  const projects = useApi<ProjectList>(flags.projects ? "/projects?archived=all" : null);
  const project = projects.data?.projects.find((x) => x.id === scan?.project_id) ?? null;
  // Projects that have a finished audit to open. Choosing one opens the workbench for its latest audit.
  const withAudit = (projects.data?.projects ?? []).filter((x) => x.type === "website" && x.health.last_audit_id && (!x.archived || x.id === scan?.project_id));
  const audits = useApi<AuditsResponse>(scan?.project_id ? `/projects/${scan.project_id}/audits?limit=50` : null);
  const finished = (audits.data?.scans ?? []).filter((a) => a.status === "SUCCEEDED");
  useEffect(() => { if (done) { setCurrent(null); setItems([]); setTotal(null); void fetchPage(0); } }, [done, fetchPage]);

  const index = items.findIndex((f) => f.id === current);
  const f = index >= 0 ? items[index] : null;
  const pageInfo = f && scan ? scan.pages.find((p) => p.id === f.page.id) : undefined;

  function select(next: Finding) {
    setCurrent(next.id);
    setWhole(false);
    // Move focus to the details so a keyboard or screen reader user lands on what they chose, at any screen width.
    requestAnimationFrame(() => heading.current?.focus());
  }
  function step(delta: number) {
    const n = items[index + delta];
    if (n) select(n);
  }

  if (error) return <StatusMessage>{error}</StatusMessage>;
  if (!scan) return <p>Loading the scan.</p>;
  if (!done) return <StatusMessage>This scan has not finished, so there is nothing to fix yet. <NextLink href={`/workspace/scan?id=${id}`} className="underline">Back to the scan</NextLink>.</StatusMessage>;

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-1 border-2 border-fg bg-bg-subtle p-4">
        <p><span className="font-semibold">{project ? "Project:" : "Scan of:"}</span> {project ? <NextLink href={`/workspace/projects/view?id=${project.id}&tab=audits`} className="underline underline-offset-4">{project.name}</NextLink> : <span className="[overflow-wrap:anywhere]">{scan.url}</span>}</p>
        <p><span className="font-semibold">Audit:</span> {scan.mode === "pages" ? `${scan.max_pages} chosen ${scan.max_pages === 1 ? "page" : "pages"}` : `${scan.pages.length} ${scan.pages.length === 1 ? "page" : "pages"} scanned`}, started {formatDate(scan.created_at)}. <NextLink href={`/workspace/scan?id=${id}`} className="underline underline-offset-4">See the full results</NextLink></p>
      </div>
      <div className="grid gap-4 border-2 border-fg bg-bg-subtle p-4 sm:grid-cols-2 lg:grid-cols-[repeat(5,minmax(0,16rem))]">
        {withAudit.length > 1 && (
          <Select label="Project" value={scan.project_id ?? "none"} onChange={(k) => { const next = withAudit.find((x) => x.id === String(k)); if (next?.health.last_audit_id) router.push(`/workspace/scan/workbench?id=${next.health.last_audit_id}`); }}
            options={[...(scan.project_id ? [] : [{ id: "none", label: "Quick check (not in a project)" }]), ...withAudit.map((x) => ({ id: x.id, label: x.name }))]} />
        )}
        {finished.length > 1 && (
          <Select label="Audit" value={id} onChange={(k) => router.push(`/workspace/scan/workbench?id=${String(k)}`)}
            options={finished.map((a) => ({ id: a.id, label: `${formatDate(a.created_at)}: ${a.mode === "pages" ? `${a.max_pages} chosen ${a.max_pages === 1 ? "page" : "pages"}` : a.url}, ${a.failures} ${a.failures === 1 ? "failure" : "failures"}` }))} />
        )}
        {scan.pages.length > 1 && (
          <Select label="Page" value={pageId} onChange={(k) => setPageId(String(k))}
            options={[{ id: "all", label: "All pages" }, ...[...scan.pages].sort((a, b) => a.url.localeCompare(b.url)).map((x) => ({ id: x.id, label: pagePath(x.url) }))]} />
        )}
        <Select label="Show" value={kind} onChange={(k) => setKind(String(k) as Kind)} options={KINDS.map((k) => ({ id: k, label: KIND_LABEL[k] }))} />
        <Select label="Severity" value={severity} onChange={(k) => setSeverity(String(k))} options={[{ id: "all", label: "All" }, ...SEVERITIES.map((s) => ({ id: s, label: SEVERITY_LABEL[s] }))]} />
      </div>
      <p role="status">{total === null ? "Loading problems." : `${total} ${total === 1 ? "problem" : "problems"}${items.length < total ? `, showing ${items.length}` : ""}.`}</p>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,22rem)_minmax(0,1fr)]">
        <nav aria-label="Problems to fix" className="flex flex-col gap-2 self-start border-2 border-fg bg-bg-subtle p-3">
          {total === 0 && <p>Nothing to fix here.</p>}
          {/* `relative` makes this scrolling box the containing block of the visually-hidden text inside each item (it is positioned absolutely).
              Without it those spans sit far down the page, outside the scroller, and stretch the whole page with blank space. */}
          <ul className="relative flex max-h-[32rem] flex-col gap-1 overflow-auto lg:max-h-[75vh]">
            {items.map((x, i) => (
              <li key={x.id}>
                <button
                  type="button"
                  ref={(el) => { buttons.current[x.id] = el; }}
                  aria-current={x.id === current ? "true" : undefined}
                  onClick={() => select(x)}
                  className={`w-full border-2 px-3 py-2 text-left transition-colors ${x.id === current ? "border-accent bg-accent-subtle font-semibold" : "border-border bg-bg hover:bg-bg-inset"}`}
                >
                  <span className="block">{SEVERITY_ICON[x.severity]} {SEVERITY_LABEL[x.severity]}: {x.title}</span>
                  <span className="a11y-sr-only">, problem {i + 1} of {total}.</span>
                  <span className="block text-sm text-fg-muted [overflow-wrap:anywhere]">{x.element.tag} on {new URL(x.page.url).pathname || "/"}</span>
                </button>
              </li>
            ))}
          </ul>
          {total !== null && items.length < total && <Button variant="secondary" onPress={() => void fetchPage(items.length)}>Show more problems</Button>}
        </nav>

        <section aria-labelledby="wb-h" className="min-w-0 border-2 border-fg bg-bg-subtle p-5 sm:p-6">
          {!f ? (
            <>
              <h2 id="wb-h" className="text-xl font-bold">Choose a problem</h2>
              <p>Pick one from the list to see where it is on the page, why it matters and a checked code fix.</p>
            </>
          ) : (
            <div className="flex flex-col gap-3">
              <h2 id="wb-h" ref={heading} tabIndex={-1} className="text-xl font-bold">{f.title}</h2>
              <p className="text-sm">Problem {index + 1} of {total}.</p>
              <div className="flex flex-wrap gap-2">
                <Button variant="secondary" isDisabled={index <= 0} onPress={() => step(-1)}>Previous problem</Button>
                <Button variant="secondary" isDisabled={index >= items.length - 1} onPress={() => step(1)}>Next problem</Button>
                <Button variant="secondary" onPress={() => buttons.current[f.id]?.focus()}>Back to the list</Button>
              </div>
              <dl className="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-4 gap-y-1">
                <dt className="font-semibold">Type</dt><dd>{KIND_LABEL[f.kind]}, {SEVERITY_LABEL[f.severity].toLowerCase()}</dd>
                <dt className="font-semibold">Criteria</dt><dd>{f.criteria.length ? f.criteria.map((c) => `${c.clause} ${c.name} (level ${c.level})`).join("; ") : "Best practice (not a WCAG requirement)"}</dd>
                <dt className="font-semibold">Confidence</dt><dd>{CONFIDENCE_LABEL[f.confidence]}</dd>
                <dt className="font-semibold">Page</dt><dd className="[overflow-wrap:anywhere]">{f.page.url}</dd>
                <dt className="font-semibold">Element</dt><dd><code className="[overflow-wrap:anywhere]">{f.element.css}</code></dd>
              </dl>
              {f.message && <p>{f.message}</p>}

              <section aria-labelledby="wb-where" className="flex flex-col gap-2">
                <h3 id="wb-where" className="text-base font-semibold">Where it is</h3>
                {pageInfo?.screenshot ? (
                  <>
                    <PageShot key={`${f.id}-${whole}`} scanId={id} pageId={f.page.id} pageUrl={f.page.url} shot={pageInfo.screenshot} rect={f.element.rect} whole={whole} />
                    <div><Button variant="secondary" onPress={() => setWhole((w) => !w)}>{whole ? "Zoom in on the problem" : "Show the whole saved page"}</Button></div>
                  </>
                ) : (
                  <p>No screenshot was saved for this page. The element&apos;s HTML below shows what is wrong.</p>
                )}
                <p className="font-semibold">HTML of the element</p>
                <pre className="overflow-x-auto border border-border bg-bg-inset p-3"><code>{f.element.html}</code></pre>
              </section>

              <RuleGuidance key={`g-${f.id}`} rule={f.rule} />
              {f.kind !== "best_practice" && <FixSuggestion key={`f-${f.id}`} scanId={id} findingId={f.id} />}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}

function Content() {
  const params = useSearchParams();
  const id = params.get("id");
  return id ? <Workbench key={id} id={id} initialPage={params.get("page") ?? "all"} /> : <StatusMessage>No scan was chosen. <NextLink href="/workspace" className="underline">Go to your scans</NextLink>.</StatusMessage>;
}

export default function WorkbenchPage() {
  return (
    <RequireAuth>
      {() => (
        <Page title="Fix Workbench" intro="Work through the problems one at a time: see where each one is on the page, why it matters and a checked code fix.">
          <p><NextLink href="/workspace" className="underline">Back to your scans</NextLink></p>
          <Suspense><Content /></Suspense>
        </Page>
      )}
    </RequireAuth>
  );
}
