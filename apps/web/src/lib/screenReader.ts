import type { Severity } from "@/lib/scans";

/** What an anomaly counts as in the report: a problem, still waiting for a person, or ruled out (ADR 0037). */
export type Outcome = "finding" | "needs_review" | "dismissed";

export interface ReadingPage {
  page_id: string; url: string; status: "OK" | "FAILED"; error_code: string | null; steps: number | null;
  truncated: boolean | null; reason: string | null; anomalies: number; tier: number; label: string;
}
export interface Anomaly {
  id: string; title: string; type: string; outcome: Outcome; severity: Severity; sc: string[]; xpath: string;
  step_index: number | null; message: string; spoken: string[]; shown: string | null; has_picture: boolean;
  page_id: string; url: string;
  ai: { status: "pending" | "checked" | "unavailable" | "skipped"; verdict: "confirmed" | "not_a_problem" | "unsure" | null; confidence: number | null; reason: string | null; suggestion: string | null; unavailable_reason: string | null };
  review: { status: "none" | "needed" | "confirmed" | "dismissed"; note: string | null };
}
export interface AnomalyList { counts: Record<Outcome, number>; anomalies: Anomaly[] }
export interface ReadingStep { i: number; phrase: string; kind: "start" | "text" | "end" }
export interface Reading { status: string; label: string; step_count: number; truncated: boolean; reason: string | null; steps: ReadingStep[] }

export const OUTCOME_LABEL: Record<Outcome, string> = { finding: "Problem", needs_review: "To review", dismissed: "Dismissed" };

/** Why the AI check did not decide, in words a tester can use. The same wording as the report and the downloaded log. */
export const WHY_NOT_CHECKED: Record<string, string> = {
  blocked_by_data_policy: "the organisation's data policy does not allow AI on page content",
  not_configured: "no AI model is set up",
  no_eligible_model: "no AI model that can see pictures is available",
  budget_exceeded: "the AI budget for the month was used up",
  own_models_only: "the organisation's own AI models could not be used for this",
  signed_in_page: "pages behind a sign-in are not sent to an AI model unless the project allows pictures of them",
  limit: "the audit reached its limit of AI questions",
  bad_answer: "the AI's answer could not be used",
  error: "the AI service failed",
  time_limit: "the time allowed for the AI check ran out",
};

const VERDICT: Record<string, string> = { confirmed: "a problem", not_a_problem: "not a problem", unsure: "unsure" };

/** How an anomaly came to count as it does. A person's decision comes first, then the AI's answer, then why there is none. */
export function decisionText(a: Anomaly): string {
  if (a.review.status === "confirmed") return `A person confirmed it${a.review.note ? `: "${a.review.note}"` : "."}`;
  if (a.review.status === "dismissed") return `A person dismissed it${a.review.note ? `: "${a.review.note}"` : "."}`;
  if (a.ai.status === "checked") {
    const pct = a.ai.confidence === null ? 0 : Math.round(a.ai.confidence * 100);
    return `The AI check says ${VERDICT[a.ai.verdict ?? "unsure"] ?? "unsure"} (${pct}% sure).`;
  }
  const why = WHY_NOT_CHECKED[a.ai.unavailable_reason ?? ""];
  return `Not checked by the AI${why ? `: ${why}` : ""}.`;
}
