"use client";

import NextLink from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { useAuth } from "../AuthProvider";
import { ORG_SECTIONS, isCurrentSection, tipsFor } from "@/lib/orgSettings";
import { Icon } from "../Icon";
import { useTips } from "../Tip";

const link =
  "inline-flex min-h-11 items-center border-b-4 border-transparent px-3 py-1 font-semibold text-fg-muted transition-colors hover:text-fg hover:border-border aria-[current=page]:border-fg aria-[current=page]:text-fg";

/** The tips panel: guidance for the page that is open, set beside the work. Plain text in the page, not a pop-up
 *  (SC 1.4.13), and hidden for everyone with the "Tips" control in the side navigation. It is a labelled region rather
 *  than an <aside>, because a complementary landmark must not sit inside <main>. */
function TipsPanel({ path }: { path: string }) {
  const tips = tipsFor(path);
  if (tips.length === 0) return null;
  return (
    <section aria-labelledby="org-tips" className="a11y-note flex h-fit flex-col gap-4">
      <h2 id="org-tips" className="a11y-kicker flex items-center gap-2 !text-fg"><Icon name="tip" className="size-4" />Tips for this page</h2>
      <ul className="m-0 flex list-none flex-col gap-4 p-0">
        {tips.map((t) => (
          <li key={t.title} className="flex flex-col gap-0.5">
            <h3 className="text-lg font-bold leading-snug">{t.title}</h3>
            <p className="text-fg">{t.body}</p>
          </li>
        ))}
      </ul>
      <p className="border-t border-border pt-3 text-sm text-fg-muted">Not needed? Switch tips off with the Tips button in the side navigation.</p>
    </section>
  );
}

/** Wraps every organisation settings page: a bar to move between settings areas, the page itself, and a tips panel on
 *  the right. On narrow screens and at high zoom the panel drops below the page, so nothing is cut off (SC 1.4.10). */
export function SettingsShell({ children }: { children: ReactNode }) {
  const path = usePathname();
  const { on } = useTips();
  const { user } = useAuth();
  // Only administrators can open these pages; anyone else sees the no-access page without links to more of the same.
  if (user?.role !== "COMPANY_ADMIN") return <>{children}</>;
  const showTips = on && tipsFor(path).length > 0;

  return (
    <div className="flex flex-col gap-6">
      <nav aria-label="Organisation settings" className="border-b-2 border-border">
        <ul className="m-0 flex list-none flex-wrap gap-x-1 p-0">
          {ORG_SECTIONS.map((s) => (
            <li key={s.href}>
              <NextLink href={s.href} aria-current={isCurrentSection(path, s) ? "page" : undefined} className={link}>{s.label}</NextLink>
            </li>
          ))}
        </ul>
      </nav>
      <div className={showTips ? "grid gap-10 xl:grid-cols-[minmax(0,1fr)_20rem] xl:items-start" : ""}>
        <div className="min-w-0">{children}</div>
        {showTips && <TipsPanel path={path} />}
      </div>
    </div>
  );
}
