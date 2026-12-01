"use client";

import NextLink from "next/link";
import { Card, StatusMessage } from "@a11y/ui";
import { Page } from "@/components/Page";
import { RequireAuth } from "@/components/RequireAuth";
import { STATUS_ICON, stamp, type AreaState, type Hub } from "@/lib/security";
import { useApi } from "@/lib/useApi";

const KIND_LABEL: Record<string, string> = { text: "text", image: "image", audio: "audio", video: "video" };

/** A status is always words first; the symbol is decoration (SC 1.4.1). */
function Status({ state, label }: { state: AreaState; label: string }) {
  return <p className="font-semibold"><span aria-hidden="true">{STATUS_ICON[state]} </span>{label}</p>;
}

function Content() {
  const hub = useApi<Hub>("/org/security");
  if (hub.error) return <StatusMessage>{hub.error.detail}</StatusMessage>;
  if (!hub.data) return <p role="status">Loading your security settings.</p>;
  const h = hub.data;
  return (
    <div className="flex flex-col gap-8">
      <ul className="grid list-none gap-5 p-0 lg:grid-cols-3">
        <li>
          <Card className="h-full"><section aria-labelledby="hub-storage" className="flex h-full flex-col gap-3">
            <h2 id="hub-storage" className="text-xl font-bold">Storage</h2>
            <Status state={h.storage.state} label={h.storage.label} />
            <p>{h.storage.bucket ? <>Your bucket: <strong>{h.storage.bucket}</strong>.{h.storage.files_held ? ` ${h.storage.files_held} file${h.storage.files_held === 1 ? " is" : "s are"} stored there.` : ""}</> : "New files are stored on the platform, in the region of your data policy."}</p>
            <p className="mt-auto">
              {h.storage.eligible || h.storage.bucket
                ? <NextLink href="/org/security/storage" className="underline">Manage your own storage</NextLink>
                : <>Using your own bucket is part of the Enterprise plan. <NextLink href={h.upgrade_url} className="underline">See plans</NextLink></>}
            </p>
          </section></Card>
        </li>
        <li>
          <Card className="h-full"><section aria-labelledby="hub-models" className="flex h-full flex-col gap-3">
            <h2 id="hub-models" className="text-xl font-bold">AI models</h2>
            <Status state={h.models.state} label={h.models.label} />
            <p>{h.models.kinds.length ? `Your own models are set for: ${h.models.kinds.map((k) => KIND_LABEL[k] ?? k).join(", ")}.${h.models.own_models_only ? " Only your own models are used." : ""}` : "AI features use the platform's models."}</p>
            <p className="mt-auto">
              {h.models.eligible
                ? <NextLink href="/org/security/models" className="underline">Manage your own AI models</NextLink>
                : <>Using your own models is part of the Enterprise plan. <NextLink href={h.upgrade_url} className="underline">See plans</NextLink></>}
            </p>
          </section></Card>
        </li>
        <li>
          <Card className="h-full"><section aria-labelledby="hub-policy" className="flex h-full flex-col gap-3">
            <h2 id="hub-policy" className="text-xl font-bold">Data policy</h2>
            <p className="font-semibold"><span aria-hidden="true">✓ </span>In force</p>
            <p>Files kept {h.data_policy.retention_days} days, stored in {h.data_policy.region}. AI on documents is {h.data_policy.ai_on_documents ? "on" : "off"}. Human review is {h.data_policy.allow_human_review ? "allowed" : "blocked"}.</p>
            <p className="mt-auto"><NextLink href="/org/data-policy" className="underline">Manage your data policy</NextLink></p>
          </section></Card>
        </li>
      </ul>

      <section aria-labelledby="activity" className="flex flex-col gap-3">
        <h2 id="activity" className="text-xl font-bold">Recent changes</h2>
        {h.activity.length === 0 ? <p>Nothing has changed yet.</p> : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[32rem] border-collapse text-left">
              <caption className="a11y-sr-only">Changes to storage, AI model and data policy settings, newest first</caption>
              <thead><tr><th scope="col" className="border-b-2 border-fg p-2">When</th><th scope="col" className="border-b-2 border-fg p-2">What happened</th><th scope="col" className="border-b-2 border-fg p-2">Who</th></tr></thead>
              <tbody>
                {h.activity.map((a, i) => (
                  <tr key={`${a.at}-${i}`}><td className="border-b border-border p-2 whitespace-nowrap">{stamp(a.at)}</td><td className="border-b border-border p-2">{a.what}</td><td className="border-b border-border p-2">{a.who}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

export default function SecurityPage() {
  return (
    <RequireAuth requiredRole="COMPANY_ADMIN">
      {() => (
        <Page title="Security" intro="Keep your files and your AI in your own accounts, and see every change made to these settings.">
          <p><NextLink href="/org" className="underline">Back to your organisation</NextLink></p>
          <Content />
        </Page>
      )}
    </RequireAuth>
  );
}
