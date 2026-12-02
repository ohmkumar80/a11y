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
  id: string; name: string; slug: string; type: "website"; url: string | null; host: string | null;
  standards: string[]; crawl_settings: Partial<CrawlSettings>; product_info: ProductInfo; branding: Branding;
  has_logo: boolean; visibility: Visibility; archived: boolean; archived_at: string | null;
  created_at: string; updated_at: string; role: ProjectRole | null;
  member_count: number; audit_count: number; health: Health;
}
export interface ProjectList { can_create: boolean; projects: Project[] }

export interface Overview {
  role: ProjectRole;
  health: Health;
  trend: Array<{ audit_id: string; finished_at: string | null; pages: number; violations: number }>;
  top_issues: Array<{ cluster_key: string; rule: string; title: string; occurrences: number; pages: number; severity: Severity }>;
  next_step: { code: string; text: string };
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
export interface AuditsResponse { total: number; scans: ScanRow[] }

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
