import { Page } from "@/components/Page";
import { RELEASES, formatReleaseDate } from "@/lib/releases";

export default function ReleaseNotesPage() {
  return (
    <Page title="Release notes" intro="What has been built and released, newest first. Planned work is not listed here.">
      <div className="flex max-w-prose flex-col gap-10">
        {RELEASES.map((r) => (
          <article key={r.id} aria-labelledby={r.id} className="flex flex-col gap-4">
            <div className="flex flex-col gap-1">
              <h2 id={r.id} className="text-2xl font-bold">{r.name}</h2>
              <p className="text-fg-muted">
                Released <time dateTime={r.date}>{formatReleaseDate(r.date)}</time>. {r.kind}.
              </p>
            </div>
            <p>{r.summary}</p>
            <section aria-labelledby={`${r.id}-included`} className="flex flex-col gap-2">
              <h3 id={`${r.id}-included`} className="text-lg font-bold">Included</h3>
              <ul className="flex list-disc flex-col gap-2 pl-6">
                {r.included.map((i) => (
                  <li key={i.label}><strong>{i.label}.</strong> {i.text}</li>
                ))}
              </ul>
            </section>
            <section aria-labelledby={`${r.id}-gaps`} className="flex flex-col gap-2">
              <h3 id={`${r.id}-gaps`} className="text-lg font-bold">Known gaps, moved to the next release</h3>
              <ul className="flex list-disc flex-col gap-1 pl-6">
                {r.gaps.map((g) => <li key={g}>{g}</li>)}
              </ul>
            </section>
            <section aria-labelledby={`${r.id}-unverified`} className="flex flex-col gap-2">
              <h3 id={`${r.id}-unverified`} className="text-lg font-bold">Not yet verified</h3>
              <p>{r.unverified}</p>
            </section>
          </article>
        ))}
      </div>
    </Page>
  );
}
