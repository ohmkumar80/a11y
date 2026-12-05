import type { Role } from "./fixtures";

// Every route x every role that can reach it. Add new routes here: CI fails if a route in the
// app is missing (see routes.spec.ts).
export const ROUTES: Array<{ path: string; roles: Role[] }> = [
  { path: "/", roles: ["ANON", "COMPANY_ADMIN"] },
  { path: "/login", roles: ["ANON"] },
  { path: "/login?verified=1", roles: ["ANON"] },
  { path: "/signup", roles: ["ANON"] },
  { path: "/verify-email?token=abc", roles: ["ANON"] },
  { path: "/forgot-password", roles: ["ANON"] },
  { path: "/reset-password?token=abc", roles: ["ANON"] },
  { path: "/accept-invite?token=abc", roles: ["ANON"] },
  { path: "/legal/terms", roles: ["ANON", "COMPANY_ADMIN"] },
  { path: "/help", roles: ["ANON", "STANDARD_USER"] },
  { path: "/developers", roles: ["ANON", "COMPANY_ADMIN"] },
  { path: "/accessibility", roles: ["ANON"] },
  { path: "/release-notes", roles: ["ANON", "COMPANY_ADMIN"] },
  { path: "/share?v=1#a11yshare_22222222222242228222222222222222_0123456789abcdefghijklmnopqrstuvwxyzABCDEF", roles: ["ANON", "COMPANY_ADMIN"] }, // a read-only share link
  { path: "/workspace", roles: ["COMPANY_ADMIN", "STANDARD_USER"] },
  { path: "/workspace/scan?id=11111111-aaaa-4bbb-8ccc-111111111111", roles: ["COMPANY_ADMIN", "STANDARD_USER"] },
  { path: "/workspace/scan?id=88888888-aaaa-4bbb-8ccc-888888888888", roles: ["COMPANY_ADMIN", "STANDARD_USER"] }, // an audit of chosen pages
  { path: "/workspace/scan/workbench?id=11111111-aaaa-4bbb-8ccc-111111111111", roles: ["COMPANY_ADMIN", "STANDARD_USER"] },
  { path: "/workspace/vpat?id=33333333-aaaa-4bbb-8ccc-333333333333", roles: ["COMPANY_ADMIN", "STANDARD_USER"] },
  { path: "/workspace/projects", roles: ["COMPANY_ADMIN", "STANDARD_USER"] },
  { path: "/workspace/projects/new", roles: ["COMPANY_ADMIN", "STANDARD_USER"] }, // standard user sees the no-access page
  { path: "/workspace/projects/view?id=44444444-aaaa-4bbb-8ccc-444444444444", roles: ["COMPANY_ADMIN", "STANDARD_USER"] },
  { path: "/workspace/vpat?id=abababab-aaaa-4bbb-8ccc-abababababab", roles: ["COMPANY_ADMIN", "STANDARD_USER"] }, // a project VPAT
  { path: "/workspace/tools", roles: ["COMPANY_ADMIN", "STANDARD_USER"] },
  { path: "/workspace/tools/run?tool=text", roles: ["COMPANY_ADMIN", "STANDARD_USER"] },
  { path: "/workspace/tools/run?tool=assessments", roles: ["COMPANY_ADMIN"] },
  { path: "/workspace/documents", roles: ["COMPANY_ADMIN", "STANDARD_USER"] },
  { path: "/workspace/documents/audit?doc=d1&audit=a1", roles: ["COMPANY_ADMIN", "STANDARD_USER"] },
  { path: "/workspace/documents/fix?doc=d1", roles: ["COMPANY_ADMIN", "STANDARD_USER"] },
  { path: "/review", roles: ["REVIEWER", "SUPER_ADMIN"] },
  { path: "/review/item?id=q9", roles: ["REVIEWER", "SUPER_ADMIN"] },
  { path: "/notifications", roles: ["COMPANY_ADMIN", "STANDARD_USER"] },
  { path: "/org", roles: ["COMPANY_ADMIN", "STANDARD_USER"] }, // standard user sees the no-access page
  { path: "/org/ai", roles: ["COMPANY_ADMIN", "STANDARD_USER"] }, // standard user sees the no-access page
  { path: "/org/api", roles: ["COMPANY_ADMIN", "STANDARD_USER"] }, // standard user sees the no-access page
  { path: "/org/data-policy", roles: ["COMPANY_ADMIN", "STANDARD_USER"] }, // standard user sees the no-access page
  { path: "/org/ai-usage", roles: ["COMPANY_ADMIN", "STANDARD_USER"] }, // standard user sees the no-access page
  { path: "/org/security", roles: ["COMPANY_ADMIN", "STANDARD_USER"] }, // standard user sees the no-access page
  { path: "/org/security/storage", roles: ["COMPANY_ADMIN", "STANDARD_USER"] },
  { path: "/org/security/models", roles: ["COMPANY_ADMIN", "STANDARD_USER"] },
  { path: "/org/webhooks", roles: ["COMPANY_ADMIN", "STANDARD_USER"] }, // standard user sees the no-access page
  { path: "/admin", roles: ["SUPER_ADMIN", "COMPANY_ADMIN"] }, // company admin sees the no-access page
  { path: "/does-not-exist", roles: ["ANON"] },
];
