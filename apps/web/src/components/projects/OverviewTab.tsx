"use client";

import NextLink from "next/link";
import { StatusMessage } from "@a11y/ui";
import { SeverityBadge } from "@/components/SeverityBadge";
import { formatDate } from "@/lib/billing";
import type { Overview, Project } from "@/lib/projects";
import { useApi } from "@/lib/useApi";
import { HealthSummary, Section, linkButtonSecondary, td, th } from "./shared";

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** What the screen reader simulation found in the last audit (ADR 0037): the counts, what kind of problems, and where to decide the rest. */
function ScreenReaderSection({ sr }: { sr: NonNullable<Overview["screen_reader"]> }) {
  const { problems, to_review: toReview, dismissed } = sr.counts;
  const total = sr.pages_read + sr.pages_failed;
  return (
    <Section id="screen-reader" title="Screen reader audit in the last audit" intro={`This is an ${sr.label}: a virtual screen reader read the pages and an AI checked what looked wrong. It is not a test with NVDA, JAWS, VoiceOver or TalkBack.`}>
      <p>
        {problems === 0 ? "No screen reader problems are confirmed." : `${plural(problems, "screen reader problem is", "screen reader problems are")} confirmed.`}{" "}
        {toReview > 0 ? `${plural(toReview, "item waits", "items wait")} for a person to decide. ` : ""}
        {dismissed > 0 ? `${plural(dismissed, "item was", "items were")} settled as not a problem. ` : ""}
        It read {sr.pages_read} of {plural(total, "page", "pages")}
        {sr.pages_failed > 0 ? `; ${plural(sr.pages_failed, "page", "pages")} could not be read` : ""}
        {sr.pages_cut_short > 0 ? `; ${plural(sr.pages_cut_short, "page was", "pages were")} read only in part` : ""}.
      </p>
      {sr.by_kind.length > 0 && (
        <div className="relative overflow-x-auto">
          <table className="w-full min-w-[28rem] border-collapse text-left">
            <caption className="a11y-sr-only">Confirmed screen reader problems in the last audit</caption>
            <thead><tr><th scope="col" className={th}>Severity</th><th scope="col" className={th}>Problem</th><th scope="col" className={th}>Where</th></tr></thead>
            <tbody>
              {sr.by_kind.map((k) => (
                <tr key={k.title}>
                  <td className={td}><SeverityBadge severity={k.severity} /></td>
                  <th scope="row" className={`${td} font-normal`}>{k.title}<span className="block text-sm text-fg-muted">{k.criteria.join(", ")}</span></th>
                  <td className={td}>{plural(k.places, "place", "places")} on {plural(k.pages, "page", "pages")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p>
        <NextLink href={`/workspace/scan?id=${sr.audit_id}`} className="underline underline-offset-4">
          {toReview > 0 ? "Open the audit's results to decide the items that wait" : "Open the audit's results for the details and the log"}
        </NextLink>
      </p>
    </Section>
  );
}

export function OverviewTab({ project }: { project: Project }) {
  const { data, error } = useApi<Overview>(`/projects/${project.id}/overview`);
  if (error) return <StatusMessage>{error.detail}</StatusMessage>;
  if (!data) return <p role="status">Loading overview.</p>;
  const last = data.health.last_audit_id;
  return (
    <div className="flex flex-col gap-8">
      <Section id="health" title="Health">
        <HealthSummary health={data.health} />
        {data.health.last_audit_at && last && (
          <p>
            Last audit finished on {formatDate(data.health.last_audit_at)}.{" "}
            <NextLink href={`/workspace/scan?id=${last}`} className="underline underline-offset-4">Open its results</NextLink>
          </p>
        )}
        <p className="text-sm text-fg-muted">{data.disclaimer}</p>
      </Section>

      <Section id="next" title="What to do next">
        <p className="a11y-note max-w-2xl text-lg">{data.next_step.text}</p>
        {data.next_step.code === "first_audit" && <div><NextLink href="/workspace#new-scan" className={linkButtonSecondary}>Run a quick check</NextLink></div>}
        {data.next_step.code === "verify_domain" && <p>Open the Settings tab and find “Site and verification”.</p>}
      </Section>

      <Section id="top" title="Top issues in the last audit" intro={data.top_issues.length ? "The same problem repeated on a page or across pages is counted once here." : undefined}>
        {data.top_issues.length === 0 ? <p>{last ? "No failures were found by automated tests in the last audit." : "Nothing to show until there is an audit."}</p> : (
          <div className="relative overflow-x-auto">
            <table className="w-full min-w-[28rem] border-collapse text-left">
              <caption className="a11y-sr-only">The most important issues in the last audit</caption>
              <thead><tr><th scope="col" className={th}>Severity</th><th scope="col" className={th}>Problem</th><th scope="col" className={th}>Where</th></tr></thead>
              <tbody>
                {data.top_issues.map((t) => (
                  <tr key={t.cluster_key}>
                    <td className={td}><SeverityBadge severity={t.severity} /></td>
                    <th scope="row" className={`${td} font-normal`}>{t.title}</th>
                    <td className={td}>{t.occurrences} {t.occurrences === 1 ? "time" : "times"} on {t.pages} {t.pages === 1 ? "page" : "pages"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>

      {data.screen_reader && <ScreenReaderSection sr={data.screen_reader} />}

      <Section id="trend" title="Failures in recent audits" intro="Failures reported by automated tests in each finished audit, oldest first.">
        {data.trend.length === 0 ? <p>No finished audits yet.</p> : (
          <div className="relative overflow-x-auto">
            <table className="w-full min-w-[24rem] max-w-xl border-collapse text-left">
              <caption className="a11y-sr-only">Failures in each recent audit</caption>
              <thead><tr><th scope="col" className={th}>Finished</th><th scope="col" className={th}>Pages</th><th scope="col" className={th}>Failures</th></tr></thead>
              <tbody>
                {data.trend.map((t) => (
                  <tr key={t.audit_id}>
                    <th scope="row" className={`${td} font-normal`}><NextLink href={`/workspace/scan?id=${t.audit_id}`} className="underline underline-offset-4">{t.finished_at ? formatDate(t.finished_at) : "Unknown date"}</NextLink></th>
                    <td className={td}>{t.pages}</td>
                    <td className={td}>{t.violations}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>
    </div>
  );
}
