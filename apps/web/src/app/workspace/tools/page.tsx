"use client";

import NextLink from "next/link";
import { Card, StatusMessage } from "@a11y/ui";
import { Page } from "@/components/Page";
import { RequireAuth } from "@/components/RequireAuth";
import { REASON_LABEL, type Catalogue, type ToolCard } from "@/lib/tools";
import { useApi } from "@/lib/useApi";

function Tile({ t, upgrade }: { t: ToolCard; upgrade: string }) {
  const usage = t.limit !== null ? `${t.used} of ${t.limit} runs used this month` : t.used ? `${t.used} run${t.used === 1 ? "" : "s"} this month` : "";
  return (
    <li>
      <Card className={`relative flex h-full flex-col gap-2 ${t.available ? "hover:bg-accent-subtle" : ""}`}>
        <h2 className="text-xl font-bold">
          {t.available
            ? <NextLink href={`/workspace/tools/run?tool=${t.id}`} className="underline-offset-4 after:absolute after:inset-0 hover:underline">{t.label}</NextLink>
            : t.label}
        </h2>
        <p>{t.blurb}</p>
        {t.available ? (usage && <p className="mt-auto text-sm text-fg-muted">{usage}</p>) : (
          <p className="mt-auto text-sm font-semibold">
            <span aria-hidden="true">○ </span>{REASON_LABEL[t.reason ?? ""] ?? "Not available"}.{" "}
            <span className="font-normal text-fg-muted">{t.message}</span>
            {t.reason === "not_in_plan" && <> <NextLink href={upgrade} className="relative underline">See plans</NextLink></>}
          </p>
        )}
      </Card>
    </li>
  );
}

function Content() {
  const cat = useApi<Catalogue>("/tools");
  if (cat.error) return <StatusMessage>{cat.error.detail}</StatusMessage>;
  if (!cat.data) return <p role="status">Loading the AI tools.</p>;
  const c = cat.data;
  const open = c.tools.filter((t) => t.available).length;
  return (
    <div className="flex flex-col gap-6">
      {!c.enabled && <StatusMessage>AI tools are switched off for your account at the moment.</StatusMessage>}
      <p role="status">{open} of {c.tools.length} tools are available on your plan.</p>
      <ul className="grid list-none gap-5 p-0 sm:grid-cols-2 xl:grid-cols-3">
        {c.tools.map((t) => <Tile key={t.id} t={t} upgrade={c.upgrade_url} />)}
      </ul>
      <p className="max-w-prose text-sm text-fg-muted">Administrators can see usage in <NextLink href="/org/ai-usage" className="underline">AI usage</NextLink>. AI makes mistakes. Read and check everything before you use it. Your requests are sent to the AI model your administrator chose, or to your organisation's own model if you use one.</p>
    </div>
  );
}

export default function ToolsPage() {
  return (
    <RequireAuth requiredRole={["COMPANY_ADMIN", "STANDARD_USER"]}>
      {() => <Page title="AI tools" intro="Write, translate, edit, assess and check content, with the AI your organisation has chosen."><Content /></Page>}
    </RequireAuth>
  );
}
