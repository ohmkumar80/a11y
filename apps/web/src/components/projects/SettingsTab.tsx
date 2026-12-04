"use client";

import { useEffect, useRef, useState } from "react";
import { Button, Checkbox, Dialog, DialogTrigger, ErrorSummary, Form, Select, StatusMessage, TextArea, TextField, notify } from "@a11y/ui";
import { useForm } from "@/components/useForm";
import { del, patch, post, put, putFile } from "@/lib/api";
import {
  ACTION_LABEL, ROLE_HELP, ROLE_LABEL, VISIBILITY_LABEL,
  type ActivityEvent, type DomainStatus, type MembersResponse, type Project, type ProjectRole, type Visibility,
} from "@/lib/projects";
import type { StandardInfo } from "@/lib/scans";
import { useApi } from "@/lib/useApi";
import { formatDate } from "@/lib/billing";
import { LoginSection } from "./LoginSection";
import { Section, td, th } from "./shared";

type Props = { project: Project; isAdmin: boolean; reload: () => void };

// --- site and verification ---------------------------------------------------------------------------------------
function DomainSection({ project, isAdmin }: Pick<Props, "project" | "isAdmin">) {
  const { data, reload } = useApi<DomainStatus>(`/projects/${project.id}/domain`);
  const [msg, setMsg] = useState<string | null>(null);
  if (!project.host) return <Section id="site-h" title="Site and verification"><p>This project has no site address.</p></Section>;
  const verify = async (domainId: string) => {
    const r = await post(`/domains/${domainId}/verify`);
    if (r.ok) { notify({ title: "Site verified", description: project.host ?? "", kind: "success" }); setMsg(null); reload(); }
    else setMsg(r.problem.detail);
  };
  return (
    <Section id="site-h" title="Site and verification" intro="Larger audits and page discovery of a site need proof that you own it. It is done once, here, and covers every audit of the site.">
      <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1">
        <dt className="font-semibold">Site address</dt><dd className="[overflow-wrap:anywhere]">{project.url}</dd>
        <dt className="font-semibold">Ownership</dt>
        <dd>{!data ? "Checking" : data.verified ? `Verified (${data.method === "file" ? "file" : "meta tag"})` : data.registered ? "Not verified yet" : "Not started"}</dd>
      </dl>
      {msg && <StatusMessage>{msg}</StatusMessage>}
      {data && !data.verified && (
        <>
          {!data.registered && isAdmin && (
            <div><Button onPress={async () => { const r = await post("/domains", { host: project.host }); if (r.ok) reload(); else setMsg(r.problem.detail); }}>Start verification</Button></div>
          )}
          {!data.registered && !isAdmin && <p>An administrator needs to start the verification. Ask one to open this page.</p>}
          {data.registered && data.instructions && (
            <ol className="flex min-w-0 max-w-3xl list-decimal flex-col gap-3 pl-6">
              <li>
                Choose one way to prove you own {data.host}. Either publish a text file at <code className="[overflow-wrap:anywhere]">{data.instructions.file.url}</code> that contains exactly:
                <pre className="mt-2 overflow-x-auto rounded border border-border p-2"><code>{data.instructions.file.content}</code></pre>
                or add this tag to your home page:
                <pre className="mt-2 overflow-x-auto rounded border border-border p-2"><code>{data.instructions.meta.tag}</code></pre>
              </li>
              <li>
                {data.can_verify && data.domain_id
                  ? <>Then check it. <Button variant="secondary" onPress={() => void verify(data.domain_id!)}>Check now</Button></>
                  : "Then ask an administrator to check it. Only administrators can run the check."}
              </li>
            </ol>
          )}
          {data.registered && !data.instructions && <p>An administrator or a manager of this project can see the steps.</p>}
        </>
      )}
    </Section>
  );
}

// --- defaults ----------------------------------------------------------------------------------------------------------
function DefaultsSection({ project, canEdit, reload }: { project: Project; canEdit: boolean; reload: () => void }) {
  const standards = useApi<{ standards: StandardInfo[] }>("/standards");
  const cs = project.crawl_settings, pi = project.product_info, br = project.branding;
  const [name, setName] = useState(project.name);
  const [picked, setPicked] = useState<string[]>(project.standards.length ? project.standards : ["WCAG_2_2_AA"]);
  const [depth, setDepth] = useState(String(cs.max_depth ?? 3));
  const [delay, setDelay] = useState(String(cs.politeness_delay_ms ?? 250));
  const [exclude, setExclude] = useState((cs.exclude ?? []).join("\n"));
  const [prodName, setProdName] = useState(pi.name ?? "");
  const [version, setVersion] = useState(pi.version ?? "");
  const [vendor, setVendor] = useState(pi.vendor ?? "");
  const [contact, setContact] = useState(pi.contact ?? "");
  const [title, setTitle] = useState(br.report_title ?? "");
  const [orgName, setOrgName] = useState(br.organisation_name ?? "");
  const form = useForm();
  const logo = useForm();
  const list = standards.data?.standards ?? [];
  const label = (id: string) => list.find((s) => s.id === id)?.label ?? id.replace(/_/g, " ");

  if (!canEdit) {
    return (
      <Section id="defaults-h" title="Project defaults" intro="Only a manager of this project or an administrator can change these.">
        <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1">
          <dt className="font-semibold">Standards</dt><dd>{project.standards.map(label).join(", ") || "WCAG 2.2 AA"}</dd>
          <dt className="font-semibold">Product</dt><dd>{[pi.name, pi.version].filter(Boolean).join(" ") || "Not set"}</dd>
        </dl>
      </Section>
    );
  }
  return (
    <Section id="defaults-h" title="Project defaults" intro="Used by every audit and report of this project, so nobody enters them again.">
      <ErrorSummary errors={form.errors} />
      <Form
        className="flex flex-col gap-5"
        onSubmit={async (e) => {
          e.preventDefault();
          const ok = await form.submit(async () => {
            const r = await patch(`/projects/${project.id}`, {
              name, standards: picked,
              crawl_settings: { max_depth: Number(depth), politeness_delay_ms: Number(delay), exclude: exclude.split("\n").map((x) => x.trim()).filter(Boolean) },
              product_info: { name: prodName, version, vendor, contact },
              branding: { report_title: title, organisation_name: orgName },
            });
            return r.ok ? null : r.problem;
          });
          if (ok) { notify({ title: "Project settings saved", kind: "success" }); reload(); }
        }}
      >
        <TextField id="field-name" label="Project name" value={name} onChange={setName} isRequired error={form.fieldError("name")} />
        <fieldset className="flex flex-col gap-1">
          <legend className="font-bold">Standards to check against</legend>
          <p className="text-sm text-fg-muted">Choose at least one. You can still view results against any standard later.</p>
          <div className="max-h-72 overflow-y-auto border-2 border-fg p-2">
            {list.map((s) => (
              <Checkbox key={s.id} label={s.label} isSelected={picked.includes(s.id)} onChange={(on) => setPicked(on ? [...picked, s.id] : picked.filter((x) => x !== s.id))} />
            ))}
          </div>
          {picked.length === 0 && <p role="status" className="font-bold text-danger">Choose at least one standard.</p>}
        </fieldset>
        <fieldset className="flex flex-col gap-4">
          <legend className="font-bold">Crawl rules</legend>
          <TextField id="field-max_depth" label="How many links deep to follow" type="number" inputMode="numeric" value={depth} onChange={setDepth} description="From 1 to 10." error={form.fieldError("max_depth")} />
          <TextField id="field-politeness" label="Pause between pages (milliseconds)" type="number" inputMode="numeric" value={delay} onChange={setDelay} description="Keeps load on your site low. From 0 to 5000." error={form.fieldError("politeness_delay_ms")} />
          <TextArea label="Leave out addresses that match" description="One pattern per line, for example /admin/*" value={exclude} onChange={setExclude} rows={4} error={form.fieldError("exclude")} />
        </fieldset>
        <fieldset className="flex flex-col gap-4">
          <legend className="font-bold">Product details for the VPAT cover</legend>
          <TextField label="Product name" value={prodName} onChange={setProdName} />
          <TextField label="Version" value={version} onChange={setVersion} />
          <TextField label="Vendor or company" value={vendor} onChange={setVendor} />
          <TextField label="Contact for accessibility questions" value={contact} onChange={setContact} />
        </fieldset>
        <fieldset className="flex flex-col gap-4">
          <legend className="font-bold">Report branding</legend>
          <TextField label="Report title" value={title} onChange={setTitle} />
          <TextField label="Organisation name on reports" value={orgName} onChange={setOrgName} />
        </fieldset>
        <div><Button type="submit" isPending={form.submitting} pendingLabel="Saving settings" isDisabled={picked.length === 0}>Save settings</Button></div>
      </Form>

      <h3 className="mt-4 text-lg font-bold">Logo</h3>
      <p className="text-fg-muted">{project.has_logo ? "A logo is saved. It will be placed on the cover of reports." : "No logo yet. A PNG or JPEG of at most 256 KB; it will be placed on the cover of reports."}</p>
      <ErrorSummary errors={logo.errors} />
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex min-w-0 max-w-full flex-col gap-1">
          <span className="font-semibold">{project.has_logo ? "Replace the logo" : "Upload a logo"}</span>
          <input id="field-logo" type="file" accept="image/png,image/jpeg" className="min-h-11 w-full max-w-full border-2 border-fg p-2"
            onChange={async (e) => {
              const f = e.target.files?.[0];
              e.target.value = "";
              if (!f) return;
              const ok = await logo.submit(async () => { const r = await putFile(`/projects/${project.id}/logo`, f); return r.ok ? null : { ...r.problem, field: "logo" }; });
              if (ok) { notify({ title: "Logo saved", kind: "success" }); reload(); }
            }} />
        </label>
        {project.has_logo && <Button variant="secondary" onPress={async () => { const r = await del(`/projects/${project.id}/logo`); if (r.ok) { notify({ title: "Logo removed", kind: "success" }); reload(); } }}>Remove logo</Button>}
      </div>
    </Section>
  );
}

// --- a documents project has a name and people, and nothing that belongs to a site ----------------------------------------
function NameSection({ project, canEdit, reload }: { project: Project; canEdit: boolean; reload: () => void }) {
  const [name, setName] = useState(project.name);
  const form = useForm();
  return (
    <Section id="defaults-h" title="Project details" intro={canEdit ? "The name people see. Documents are checked against the standard for their kind; there is nothing else to set." : "Only a manager of this project or an administrator can change these."}>
      <ErrorSummary errors={form.errors} />
      <Form className="flex flex-col gap-4" onSubmit={async (e) => {
        e.preventDefault();
        const ok = await form.submit(async () => { const r = await patch(`/projects/${project.id}`, { name }); return r.ok ? null : r.problem; });
        if (ok) { notify({ title: "Project saved", kind: "success" }); reload(); }
      }}>
        <TextField id="field-name" label="Project name" value={name} onChange={setName} isReadOnly={!canEdit} isRequired error={form.fieldError("name")} />
        {canEdit && <div><Button type="submit" isPending={form.submitting} pendingLabel="Saving">Save</Button></div>}
      </Form>
    </Section>
  );
}

// --- sharing -----------------------------------------------------------------------------------------------------------
function SharingSection({ project, canEdit, reload }: { project: Project; canEdit: boolean; reload: () => void }) {
  const { data, reload: reloadMembers } = useApi<MembersResponse>(`/projects/${project.id}/members`);
  const [visibility, setVisibility] = useState<Visibility>(project.visibility);
  const [members, setMembers] = useState<MembersResponse["members"] | null>(null);
  const [addId, setAddId] = useState<string>("");
  const [addRole, setAddRole] = useState<ProjectRole>("viewer");
  const [status, setStatus] = useState("");
  const form = useForm();
  const rows = members ?? data?.members ?? [];
  const people = (data?.people ?? []).filter((p) => !rows.some((m) => m.user_id === p.user_id));
  if (!data) return <Section id="sharing-h" title="Sharing"><p role="status">Loading people.</p></Section>;

  if (!canEdit) {
    return (
      <Section id="sharing-h" title="Sharing" intro="Only a manager of this project or an administrator can change who has access.">
        <p>{VISIBILITY_LABEL[project.visibility]} can see this project{project.visibility === "organisation" ? " and read its results" : ""}.</p>
        {data.members.length > 0 && (
          <ul className="list-disc pl-6">{data.members.map((m) => <li key={m.user_id}>{m.email}: {ROLE_LABEL[m.role]}</li>)}</ul>
        )}
      </Section>
    );
  }
  const setRole = (id: string, role: ProjectRole) => setMembers(rows.map((m) => (m.user_id === id ? { ...m, role } : m)));
  return (
    <Section id="sharing-h" title="Sharing" intro="Administrators can always see and manage every project. Anyone named here also needs to be a user of your organisation.">
      <ErrorSummary errors={form.errors} />
      <Select label="Who can see this project" value={visibility} onChange={(k) => setVisibility(String(k) as Visibility)}
        options={(Object.keys(VISIBILITY_LABEL) as Visibility[]).map((v) => ({ id: v, label: VISIBILITY_LABEL[v] }))} />
      <p className="text-sm text-fg-muted">{visibility === "organisation" ? "Everyone in the organisation can read results. Name people below to let them run audits or manage the project." : "Only the people named below, and administrators, can see this project."}</p>
      <dl className="grid gap-1 text-sm text-fg-muted">
        {(Object.keys(ROLE_LABEL) as ProjectRole[]).map((r) => <div key={r}><dt className="inline font-semibold text-fg">{ROLE_LABEL[r]}: </dt><dd className="inline">{ROLE_HELP[r]}.</dd></div>)}
      </dl>
      {rows.length > 0 ? (
        <div className="relative overflow-x-auto">
          <table className="w-full min-w-[26rem] border-collapse text-left">
            <caption className="a11y-sr-only">People named in this project</caption>
            <thead><tr><th scope="col" className={th}>Person</th><th scope="col" className={th}>Role</th><th scope="col" className={th}>Remove</th></tr></thead>
            <tbody>
              {rows.map((m) => (
                <tr key={m.user_id}>
                  <th scope="row" className={`${td} font-normal [overflow-wrap:anywhere]`}>{m.email}</th>
                  <td className={td}>
                    <Select label={`Role of ${m.email}`} labelHidden value={m.role} onChange={(k) => setRole(m.user_id, String(k) as ProjectRole)}
                      options={(Object.keys(ROLE_LABEL) as ProjectRole[]).map((r) => ({ id: r, label: ROLE_LABEL[r] }))} />
                  </td>
                  <td className={td}><Button variant="secondary" onPress={() => { setMembers(rows.filter((x) => x.user_id !== m.user_id)); setStatus(`${m.email} removed from the list. Save sharing to apply.`); }}>Remove<span className="a11y-sr-only"> {m.email}</span></Button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <p>No one is named yet.</p>}
      <fieldset className="flex flex-wrap items-end gap-3">
        <legend className="mb-1 font-bold">Add a person</legend>
        <Select label="Person" value={addId || null} onChange={(k) => setAddId(String(k))} options={people.map((p) => ({ id: p.user_id, label: p.admin ? `${p.email} (administrator)` : p.email }))} />
        <Select label="Role" value={addRole} onChange={(k) => setAddRole(String(k) as ProjectRole)} options={(Object.keys(ROLE_LABEL) as ProjectRole[]).map((r) => ({ id: r, label: ROLE_LABEL[r] }))} />
        <Button variant="secondary" isDisabled={!addId} onPress={() => {
          const p = people.find((x) => x.user_id === addId);
          if (!p) return;
          setMembers([...rows, { user_id: p.user_id, email: p.email, role: addRole }]);
          setAddId("");
          setStatus(`${p.email} added to the list as ${ROLE_LABEL[addRole].toLowerCase()}. Save sharing to apply.`);
        }}>Add to list</Button>
      </fieldset>
      <p role="status" className="min-h-6">{status}</p>
      <div>
        <Button isPending={form.submitting} pendingLabel="Saving sharing" onPress={async () => {
          const ok = await form.submit(async () => {
            if (visibility !== project.visibility) { const v = await patch(`/projects/${project.id}`, { visibility }); if (!v.ok) return v.problem; }
            const r = await put(`/projects/${project.id}/members`, { members: rows.map((m) => ({ user_id: m.user_id, role: m.role })) });
            return r.ok ? null : r.problem;
          });
          if (ok) { setMembers(null); setStatus(""); notify({ title: "Sharing saved", kind: "success" }); reloadMembers(); reload(); }
        }}>Save sharing</Button>
      </div>
    </Section>
  );
}


// --- share links -------------------------------------------------------------------------------------------------------
interface ShareLink { id: string; label: string; state: "active" | "expired" | "revoked"; created_at: string; expires_at: string; last_used_at: string | null; use_count: number; created_by: string | null }
const STATE_LABEL = { active: "Active", expired: "Expired", revoked: "Withdrawn" } as const;

function ShareSection({ project }: { project: Project }) {
  const { data, reload } = useApi<{ max_days: number; max_active: number; signed_in_notice?: string | null; links: ShareLink[] }>(`/projects/${project.id}/share-links`);
  const [label, setLabel] = useState("");
  const [days, setDays] = useState("30");
  const [fresh, setFresh] = useState<{ url: string; expires_at: string; notice: string } | null>(null);
  const [message, setMessage] = useState("");
  const form = useForm();
  const head = useRef<HTMLHeadingElement>(null);
  useEffect(() => { if (fresh) head.current?.focus(); }, [fresh]);
  return (
    <Section id="share-h" title="Share links" intro="Give someone outside your organisation, such as an auditor or a client, a read-only view of this project: its health, its issues with their status, and its finished reports. It never shows people, comments, assignees or settings. A link stops working on the date you choose, and you can withdraw it at any time.">
      {fresh && (
        <div className="a11y-boxed flex max-w-3xl flex-col gap-3 p-4">
          <h3 ref={head} tabIndex={-1} className="text-lg font-bold">Your new link: copy it now</h3>
          <p>{fresh.notice}</p>
          <p><code className="block select-all rounded border border-border p-3 [overflow-wrap:anywhere]">{fresh.url}</code></p>
          <p className="text-sm text-fg-muted">It works until {formatDate(fresh.expires_at)}.</p>
          <div className="flex flex-wrap gap-3">
            <Button variant="secondary" onPress={async () => { await navigator.clipboard?.writeText(fresh.url); setMessage("Link copied."); }}>Copy link</Button>
            <Button variant="secondary" onPress={() => { setFresh(null); setMessage("The link is no longer shown."); }}>I have copied it</Button>
          </div>
        </div>
      )}
      {data?.signed_in_notice && <p className="max-w-3xl rounded-md border-2 border-fg p-3 font-semibold">{data.signed_in_notice}</p>}
      <ErrorSummary errors={form.errors} />
      <Form className="flex flex-wrap items-end gap-3" onSubmit={async (e) => {
        e.preventDefault();
        let made: { token: string; path: string; expires_at: string; notice: string } | null = null;
        const ok = await form.submit(async () => { const r = await post<{ token: string; path: string; expires_at: string; notice: string }>(`/projects/${project.id}/share-links`, { label, days: Number(days) }); if (r.ok) { made = r.data; return null; } return r.problem; });
        if (ok && made) { const m = made as { path: string; expires_at: string; notice: string }; setFresh({ url: `${window.location.origin}${m.path}`, expires_at: m.expires_at, notice: m.notice }); setLabel(""); setMessage(""); reload(); }
      }}>
        <TextField id="field-label" label="Who is it for?" description="For example the auditor's name" value={label} onChange={setLabel} isRequired error={form.fieldError("label")} />
        <Select label="Works for" value={days} onChange={(k) => setDays(String(k))} options={[{ id: "7", label: "7 days" }, { id: "30", label: "30 days" }, { id: "90", label: "90 days" }]} />
        <Button type="submit" isPending={form.submitting} pendingLabel="Creating link">Create link</Button>
      </Form>
      <p role="status" className="min-h-6">{message}</p>
      {data && data.links.length > 0 && (
        <div className="relative overflow-x-auto">
          <table className="w-full min-w-[34rem] border-collapse text-left">
            <caption className="a11y-sr-only">Share links of this project</caption>
            <thead><tr><th scope="col" className={th}>For</th><th scope="col" className={th}>Status</th><th scope="col" className={th}>Works until</th><th scope="col" className={th}>Opened</th><th scope="col" className={th}>Withdraw</th></tr></thead>
            <tbody>
              {data.links.map((l) => (
                <tr key={l.id}>
                  <th scope="row" className={`${td} font-normal [overflow-wrap:anywhere]`}>{l.label}{l.created_by ? <span className="block text-sm text-fg-muted">Made by {l.created_by}</span> : null}</th>
                  <td className={td}>{STATE_LABEL[l.state]}</td>
                  <td className={td}>{formatDate(l.expires_at)}</td>
                  <td className={td}>{l.use_count} {l.use_count === 1 ? "time" : "times"}{l.last_used_at ? `, last on ${formatDate(l.last_used_at)}` : ""}</td>
                  <td className={td}>{l.state === "active" ? <Button variant="secondary" onPress={async () => { const r = await del(`/projects/${project.id}/share-links/${l.id}`); if (r.ok) { setMessage(`The link for ${l.label} was withdrawn. It stopped working at once.`); reload(); } else setMessage(r.problem.detail); }}>Withdraw<span className="a11y-sr-only"> the link for {l.label}</span></Button> : null}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Section>
  );
}

// --- archive -----------------------------------------------------------------------------------------------------------
function ArchiveSection({ project, reload }: Pick<Props, "project" | "reload">) {
  const [problem, setProblem] = useState<string | null>(null);
  const act = async (what: "archive" | "restore", close?: () => void) => {
    const r = await post(`/projects/${project.id}/${what}`);
    if (r.ok) { close?.(); notify({ title: what === "archive" ? "Project archived" : "Project restored", kind: "success" }); reload(); }
    else { setProblem(r.problem.detail); close?.(); }
  };
  return (
    <Section id="archive-h" title={project.archived ? "Restore" : "Archive"} intro={project.archived ? "This project is archived: it is read-only and hidden from the list. Restoring it brings it back." : "Archiving hides the project from the list and makes it read-only. Nothing is deleted, and you can restore it."}>
      {problem && <StatusMessage>{problem}</StatusMessage>}
      {project.archived ? (
        <div><Button variant="secondary" onPress={() => void act("restore")}>Restore project</Button></div>
      ) : (
        <DialogTrigger>
          <div><Button variant="danger">Archive project</Button></div>
          <Dialog title={`Archive ${project.name}?`}>
            {(close) => (
              <>
                <p>The project becomes read-only and leaves the project list. Its audits and reports are kept. You can restore it at any time.</p>
                <div className="flex gap-3"><Button variant="danger" onPress={() => void act("archive", close)}>Archive project</Button></div>
              </>
            )}
          </Dialog>
        </DialogTrigger>
      )}
    </Section>
  );
}

// --- activity ----------------------------------------------------------------------------------------------------------
function ActivitySection({ project, version }: { project: Project; version: string }) {
  const { data } = useApi<{ events: ActivityEvent[] }>(`/projects/${project.id}/activity?v=${encodeURIComponent(version)}`);
  return (
    <Section id="activity-h" title="Activity" intro="Who changed what in this project, newest first.">
      {!data ? <p role="status">Loading activity.</p> : data.events.length === 0 ? <p>Nothing has happened yet.</p> : (
        <ol className="flex flex-col gap-2">
          {data.events.map((e) => (
            <li key={e.id} className="border-b border-border pb-2">
              <span className="font-semibold">{e.actor ?? "The system"}</span> {ACTION_LABEL[e.action] ?? e.action}
              <span className="block text-sm text-fg-muted">{new Date(e.at).toLocaleString("en-GB", { dateStyle: "long", timeStyle: "short" })}</span>
            </li>
          ))}
        </ol>
      )}
    </Section>
  );
}

export function SettingsTab({ project, isAdmin, reload }: Props) {
  const canEdit = (project.role === "manager" || isAdmin) && !project.archived;
  return (
    <div className="flex flex-col gap-10">
      {project.archived && <StatusMessage>This project is archived and read-only.</StatusMessage>}
      {project.type === "website" && <DomainSection project={project} isAdmin={isAdmin} />}
      {canEdit && project.type === "website" && project.slug !== "quick-checks" && <LoginSection project={project} />}
      {project.type === "website" ? <DefaultsSection key={project.updated_at} project={project} canEdit={canEdit} reload={reload} /> : <NameSection key={project.updated_at} project={project} canEdit={canEdit} reload={reload} />}
      <SharingSection key={`s-${project.updated_at}`} project={project} canEdit={canEdit} reload={reload} />
      {canEdit && project.type === "website" && project.slug !== "quick-checks" && <ShareSection project={project} />}
      {isAdmin && project.slug !== "quick-checks" && <ArchiveSection project={project} reload={reload} />}
      <ActivitySection project={project} version={project.updated_at} />
    </div>
  );
}
