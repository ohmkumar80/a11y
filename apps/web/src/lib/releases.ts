export type Release = {
  id: string;
  name: string;
  /** ISO date (YYYY-MM-DD) the release was marked released. */
  date: string;
  /** What kind of release this is, said in words so it never relies on colour or an icon. */
  kind: string;
  summary: string;
  included: Array<{ label: string; text: string }>;
  gaps: string[];
  unverified: string;
};

/**
 * Released versions, newest first. Only released work belongs here; planned work does not.
 * The text matches the notes recorded on the same version in the project tracker (A11Y project).
 */
export const RELEASES: Release[] = [
  {
    id: "stage-0-foundations",
    name: "Stage 0 Foundations",
    date: "2026-12-04",
    kind: "Foundations milestone, not a production release",
    summary: "The base platform is built.",
    included: [
      {
        label: "Project setup",
        text: "Monorepo with one-command docker compose up, .env.example and Makefile; CI pipeline; UI package with tokens, React Aria components and Storybook; ADRs for the main architecture choices.",
      },
      {
        label: "Accounts and safety",
        text: "Sign-up, email verification, login, password reset and invites; row-level security with an isolation test suite; template system with versioned storage and a sandboxed renderer.",
      },
      {
        label: "Our own accessibility",
        text: "WCAG 2.2 AA target; accessibility checks that block a merge; app shell with skip link, landmarks, one h1, unique page titles and route announcements; accessible forms with labels, inline errors and an error summary.",
      },
      {
        label: "Admin settings",
        text: "Typed settings with global, plan and organisation scopes, versions, audit and rollback; write-only encrypted secrets; forms generated from each setting's schema; draft, publish and high-risk guards.",
      },
      {
        label: "Decisions made",
        text: "UI library, production cloud, AI providers and data policy, task broker.",
      },
    ],
    gaps: [
      "The forced-colours check is not yet a gate.",
      "The same help link is not yet confirmed on every page.",
      "There is no dead-letter queue yet.",
      "There is no tracing or metrics stack.",
      "The PaymentProvider interface is not built.",
    ],
    unverified: "CI had not run on GitHub as of the last doc update, and no manual screen-reader pass has been done.",
  },
];

/** "4 December 2026", in UTC so the day never shifts with the reader's time zone. */
export function formatReleaseDate(iso: string): string {
  return new Intl.DateTimeFormat("en-GB", { dateStyle: "long", timeZone: "UTC" }).format(new Date(`${iso}T00:00:00Z`));
}
