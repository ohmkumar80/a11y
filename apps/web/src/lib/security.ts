/** Shapes returned by /org/security/* (plan 3.22). No secret is ever part of these. */
export type AreaState = "healthy" | "warning" | "not_set_up" | "not_in_plan" | "switched_off" | "disconnected";

export interface Activity { at: string; what: string; action: string; who: string }

export interface Hub {
  storage: { eligible: boolean; state: AreaState; label: string; bucket: string | null; files_held: number };
  models: { eligible: boolean; state: AreaState; label: string; kinds: string[]; own_models_only: boolean };
  data_policy: { retention_days: number; region: string; ai_on_documents: boolean; allow_human_review: boolean };
  activity: Activity[];
  upgrade_url: string;
}

export interface StepResult { name: string; ok: boolean | null }
export interface StorageTestResult { ok: boolean; code: string; message: string; steps: StepResult[]; warnings: string[]; latency_ms: number }

export interface StorageState {
  eligible: boolean; state: AreaState; label: string; connected: boolean; killed: boolean;
  prefix: string; policy: string; files_held: number; upgrade_url: string;
  bucket?: string; aws_region?: string; endpoint_url?: string | null; key_hint?: string | null;
  write_enabled?: boolean; status?: "HEALTHY" | "FAILING"; status_since?: string;
  last_test?: { at: string; ok: boolean; code: string; message: string } | null;
  last_failure?: { at: string; code: string } | null;
}

export const STATUS_ICON: Record<AreaState, string> = {
  healthy: "✓", warning: "⚠", not_set_up: "○", not_in_plan: "○", switched_off: "⛔", disconnected: "○",
};

export const STEP_LABEL: Record<string, string> = {
  endpoint: "Address is allowed", write: "Write a test file", read: "Read it back", delete: "Delete it", list: "List files (optional)",
};

export const stamp = (iso: string) => new Date(iso).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });
