import type { ReactNode } from "react";
import { SEVERITY_ICON, SEVERITY_LABEL, type Severity } from "@/lib/scans";
import { ATTENTION_LABEL, type Health } from "@/lib/projects";

export const th = "border-b-2 border-fg p-2 text-left";
export const td = "border-b border-border p-2 align-top";
/** A link that looks like the primary button (it navigates, so it is a link). */
export const linkButton =
  "inline-flex min-h-11 min-w-11 items-center justify-center gap-2 rounded-xl border-2 border-fg bg-accent px-4 py-2 font-bold text-accent-fg shadow-glow transition-[background-color,box-shadow] hover:bg-accent-hover hover:shadow-lift";
export const linkButtonSecondary = linkButton.replace("bg-accent px-4", "bg-bg px-4").replace("text-accent-fg", "text-fg").replace("hover:bg-accent-hover", "hover:bg-bg-inset");

/** Plain-words state of a project's last audit. Never "compliant": automated tests cover only part of WCAG. */
export function HealthSummary({ health }: { health: Health }) {
  const i = health.issues;
  const parts = (["critical", "serious", "moderate", "minor"] as Severity[]).filter((s) => i[s] > 0);
  return (
    <div className="flex flex-col gap-1">
      <p className="font-bold">{ATTENTION_LABEL[health.attention]}</p>
      {health.attention !== "none_yet" && (
        <p className="text-sm">
          {parts.length > 0
            ? parts.map((s) => <span key={s} className="mr-3 inline-block whitespace-nowrap"><span aria-hidden="true">{SEVERITY_ICON[s]} </span>{i[s]} {SEVERITY_LABEL[s].toLowerCase()}</span>)
            : "0 failures"}
          {health.pages_audited ? <span className="text-fg-muted"> on {health.pages_audited} {health.pages_audited === 1 ? "page" : "pages"}</span> : null}
        </p>
      )}
    </div>
  );
}

export function Section({ id, title, children, intro }: { id: string; title: string; children: ReactNode; intro?: string }) {
  return (
    <section aria-labelledby={id} className="flex max-w-3xl flex-col gap-3">
      <h2 id={id} className="text-xl font-bold">{title}</h2>
      {intro && <p className="text-fg-muted">{intro}</p>}
      {children}
    </section>
  );
}
