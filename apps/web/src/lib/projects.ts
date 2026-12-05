import type { ScanRow, Severity } from "./scans";

export type ProjectRole = "manager" | "contributor" | "viewer";
export type Visibility = "organisation" | "members";
export type Attention = "none_yet" | "critical" | "serious" | "minor_only" | "none_found";

export interface Health {
  attention: Attention;
  last_audit_id: string | null;
  last_audit_at: string | null;
  pages_audited: number | null;
  issues: Record<Severity | "total", number>;
}
export interface CrawlSettings { max_depth: number; exclude: string[]; politeness_delay_ms: number }
export interface ProductInfo { name?: string; version?: string; contact?: string; vendor?: string }
export interface Branding { report_title?: string; organisation_name?: string }

export interface Project {
  id: string; name: string; slug: string; type: "website" | "documents"; url: string | null; host: string | null;
  standards: string[]; crawl_settings: Partial<CrawlSettings>; product_info: ProductInfo; branding: Branding;
  has_logo: boolean; visibility: Visibility; archived: boolean; archived_at: string | null;
  created_at: string; updated_at: string; role: ProjectRole | null;
  member_count: number; audit_count: number; document_count: number; health: Health;
}
export interface ProjectList { can_create: boolean; projects: Project[] }

export interface Overview {
  role: ProjectRole;
  health: Health;
  trend: Array<{ audit_id: string; finished_at: string | null; pages: number; violations: number }>;
  top_issues: Array<{ cluster_key: string; rule: string; title: string; occurrences: number; pages: number; severity: Severity }>;
  next_step: { code: string; text: string };
  /** The last audit's screen reader results (ADR 0037); null when it has none. Counts and generic titles only. */
  screen_reader?: {
    audit_id: string; label: string; pages_read: number; pages_failed: number; pages_cut_short: number;
    counts: { problems: number; to_review: number; dismissed: number };
    by_kind: Array<{ title: string; severity: Severity; criteria: string[]; places: number; pages: number }>;
  } | null;
  disclaimer: string;
}
export interface DomainStatus {
  host: string | null; registered: boolean; verified: boolean; verified_at?: string | null; method?: string | null;
  domain_id?: string | null; can_verify?: boolean;
  instructions?: { file: { url: string; content: string }; meta: { tag: string } };
}
export interface Member { user_id: string; email: string; role: ProjectRole }
export interface Person { user_id: string; email: string; admin: boolean }
export interface MembersResponse { visibility: Visibility; members: Member[]; people: Person[] }
export interface ActivityEvent { id: string; action: string; actor: string | null; detail: Record<string, unknown>; at: string }
/** The screen reader results of one audit (ADR 0037); null when the audit has none. */
export interface AuditScreenReader { problems: number; to_review: number; pages_failed: number }
export interface AuditRow extends ScanRow { failures: number; to_review: number; best_practice: number; screen_reader?: AuditScreenReader | null }
export interface AuditsResponse { total: number; scans: AuditRow[] }

export const ROLE_LABEL: Record<ProjectRole, string> = { manager: "Manager", contributor: "Contributor", viewer: "Viewer" };
export const ROLE_HELP: Record<ProjectRole, string> = {
  manager: "Changes settings and who has access",
  contributor: "Runs audits and saves quick checks into the project",
  viewer: "Reads results and reports",
};
export const VISIBILITY_LABEL: Record<Visibility, string> = {
  organisation: "Everyone in the organisation", members: "Only the people I name",
};
// Words for the health summary. Never "compliant" or "passes": automated tests cover only part of WCAG.
export const ATTENTION_LABEL: Record<Attention, string> = {
  none_yet: "No audit yet",
  critical: "Critical issues found",
  serious: "Serious issues found",
  minor_only: "Only moderate or minor issues found",
  none_found: "No issues found by automated tests",
};
export const ACTION_LABEL: Record<string, string> = {
  "project.create": "created the project",
  "project.update": "changed the project settings",
  "project.members": "changed who has access",
  "project.archive": "archived the project",
  "project.restore": "restored the project",
  "project.logo": "changed the logo",
  "project.scan_saved": "saved a quick check into the project",
};
export const QUICK_CHECKS = "quick-checks";

// --- pages and discovery (slice B) -----------------------------------------------------------------------------------------
export type PageState = "ok" | "redirect" | "error" | "blocked" | "excluded" | "removed" | "unchecked";
export interface PageRow {
  id: string; url: string; canonical_url: string | null; title: string | null; section: string; template_key: string | null;
  http_status: number | null; error_code: string | null; error_detail: string | null; redirect_to: string | null; depth: number | null;
  source: "sitemap" | "link" | "manual" | "csv"; state: PageState; excluded: boolean; excluded_by: "manual" | "pattern" | null;
  first_seen: string; last_seen: string | null; removed_at: string | null; last_audited_at: string | null; last_issues: number | null;
}
export interface TemplateGroup { key: string; pages: number; sample_url: string; sample_title: string | null; sections: number }
export interface PagesResponse {
  total: number; pages: PageRow[];
  counts: Record<PageState | "all", number>;
  sections: Array<{ section: string; pages: number }>;
  templates: TemplateGroup[];
}
export interface DiscoveryRun {
  id: string; status: "QUEUED" | "RUNNING" | "SUCCEEDED" | "FAILED"; max_pages: number; max_depth: number; verified: boolean;
  pages_found: number; pages_new: number; pages_removed: number; pages_changed: number; capped: boolean;
  sources: Record<string, number>; error_code: string | null; error_detail: string | null;
  created_at: string; started_at: string | null; finished_at: string | null;
}
export interface RunDiff {
  new: string[]; removed: string[]; changed: Array<{ url: string; what: string[] }>;
  skipped_for_plan_cap: number; sitemaps_read: number; robots_blocked: number; excluded_by_patterns: number;
}
export interface DiscoveryStatus {
  verified: boolean; active: DiscoveryRun | null; last: (DiscoveryRun & { diff: RunDiff | null }) | null; history: DiscoveryRun[];
}
export interface AddPagesResult {
  added: number; already_in_list: number; rejected: Array<{ url: string; reason: string }>; rejected_count: number; note: string | null;
}

export const STATE_LABEL: Record<PageState, string> = {
  ok: "Found", redirect: "Redirects", error: "Problem", blocked: "Blocked by robots.txt", excluded: "Excluded",
  removed: "Gone from the site", unchecked: "Not checked yet",
};
export const SOURCE_LABEL: Record<PageRow["source"], string> = {
  sitemap: "Sitemap", link: "Link on the site", manual: "Added by hand", csv: "Added from a file",
};

// --- choosing and auditing pages (slice C) -----------------------------------------------------------------------------------
export interface SelectResult {
  ids: string[]; count: number; matching: number; not_auditable: number; without_known_template: number;
  max_per_audit: number; over_audit_limit: boolean;
}
export interface AuditPreview {
  pages: number; credits: number; max_per_audit: number; can_start: boolean; note: string; standards: string[];
  balance: { unlimited: boolean; limit: number | null; used: number; left: number | null; left_after: number | null };
  skipped: Array<{ id: string; url: string | null; reason: string }>; skipped_count: number;
  problems: Array<{ code: string; detail: string }>;
  /** What the audit does about signing in (ADR 0036). */
  sign_in?: "none" | "off" | "ready" | "paused" | "not_available";
  page_list: Array<{ id?: string; url: string; title: string | null }>;
}

// --- reports (slice D) ------------------------------------------------------------------------------------------------------------
export interface ScopeBody { mode: "audit" | "latest" | "pages"; audit_id?: string; days?: number; page_ids?: string[] }
export interface ScopePreview {
  mode: string; days: number | null; pages_found: number; results: number; audits: number; first_at: string | null; last_at: string | null; stale: number;
}
export interface ProjectVpat { id: string; standard: string; edition: string; status: "DRAFT" | "SIGNED_OFF"; updated_at: string; pages: number; audits: number }

// --- issues (slice E) ----------------------------------------------------------------------------------------------------------------
export type IssueStatus = "open" | "fixed" | "ignored" | "accepted_risk";
export interface Issue {
  id: string; rule: string; title: string; criteria: string[]; severity: Severity; status: IssueStatus; status_note: string | null;
  assignee: { id: string; email: string } | null; first_seen_at: string; last_seen_at: string; fixed_at: string | null;
  pages_now: number; pages_ever: number; first_audit_id: string | null; last_audit_id: string | null;
}
export interface IssueList {
  total: number; issues: Issue[];
  counts: Record<IssueStatus | "all" | "mine", number>;
  last_audit: Partial<Record<"detected" | "resolved" | "reopened", number>>;
}
export interface IssueEvent { id: string; kind: "detected" | "resolved" | "reopened" | "status" | "assigned" | "comment"; actor: string | null; audit_id: string | null; detail: Record<string, string | number | null>; at: string }
export interface IssueDetail extends Issue {
  pages: Array<{ url: string; found: boolean; first_seen_at: string; last_seen_at: string }>;
  events: IssueEvent[];
  example: { html: string; css: string; message: string; url: string; scan_id: string; finding_id: string } | null;
  fix: { id: string; fixed_html: string; original_html: string; explanation: string; made_at: string | null; scan_id: string; finding_id: string; reused: boolean } | null;
  guidance: { summary: string; steps: string[]; draft: boolean } | null;
}
export const ISSUE_STATUS_LABEL: Record<IssueStatus, string> = { open: "Open", fixed: "Fixed", ignored: "Ignored", accepted_risk: "Accepted risk" };
export const ISSUE_STATUS_HELP: Record<IssueStatus, string> = {
  open: "Still a problem to fix.",
  fixed: "Not found on any page it was on, after those pages were audited again.",
  ignored: "Not going to be fixed; a reason is kept.",
  accepted_risk: "Known and accepted by the organisation; a reason is kept.",
};

// --- schedules (slice E) -------------------------------------------------------------------------------------------------------------
export interface Schedule {
  id: string; name: string; frequency: "daily" | "weekly" | "monthly"; pages: number; enabled: boolean; created_by: string | null;
  next_run_at: string | null; last_run_at: string | null; last_error: string | null; runs: number; standards: string[];
  last_audit: { id: string; status: string; finished_at: string | null; pages_audited: number; pages_chosen: number } | null;
  changes: { new: number; no_longer_found: number; found_again: number } | null;
}
export const FREQUENCY_LABEL = { daily: "Every day", weekly: "Every week", monthly: "Every month" } as const;

export const TYPE_LABEL = { website: "A website", documents: "Documents" } as const;

/** The test-account login of a project (ADR 0036). The server never sends the username or the password: only a masked hint. */
export interface LoginInfo {
  login_url: string;
  username_hint: string;
  username_selector: string | null;
  password_selector: string | null;
  submit_selector: string | null;
  success_selector: string | null;
  screenshots: boolean;
  enabled: boolean;
  status: "UNTESTED" | "WORKING" | "FAILING";
  consecutive_failures: number;
  testing: boolean;
  usable: boolean;
  paused: boolean;
  last_test_at: string | null;
  last_test_ok: boolean | null;
  last_test_code: string | null;
  last_test_detail: string | null;
  last_landed_path: string | null;
  last_used_at: string | null;
  message: string | null;
}
export interface LoginResponse { login: LoginInfo | null; site: string | null; domain_verified: boolean; lock_after: number }
