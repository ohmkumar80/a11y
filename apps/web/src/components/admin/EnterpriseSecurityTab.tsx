"use client";

import { useState } from "react";
import { Button, Dialog, DialogTrigger, StatusMessage, TextField, notify } from "@a11y/ui";
import { put } from "@/lib/api";
import { stamp } from "@/lib/security";
import { useApi } from "@/lib/useApi";

interface Item {
  organization_id: string; organization: string;
  storage: { bucket: string; region: string; endpoint: string | null; status: "HEALTHY" | "FAILING"; write_enabled: boolean; last_test_at: string | null; last_test_ok: boolean | null; last_failure_at: string | null; last_failure_code: string | null; files: number } | null;
  models: { enabled: boolean; kinds: string[]; own_models_only: boolean; calls_7d: number; errors_7d: number };
  kill: { storage: boolean; models: boolean; reason: string };
}

/** Which organisations keep files or AI in their own accounts, how they are doing, and the switches that stop either one.
 *  Keys and file contents are never shown here. */
export function EnterpriseSecurityTab() {
  const list = useApi<{ items: Item[] }>("/admin/org-security");
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  if (list.error) return <StatusMessage>{list.error.detail}</StatusMessage>;
  if (!list.data) return <p role="status">Loading organisations that use their own storage or AI.</p>;
  const items = list.data.items;

  async function set(it: Item, storage: boolean, models: boolean, close: () => void) {
    setError("");
    const r = await put(`/admin/org-security/${it.organization_id}/kill`, { storage, models, reason });
    if (!r.ok) { setError(r.problem.detail); return; }
    close(); setReason("");
    notify({ title: storage || models ? "Switched off. The organisation has been told." : "Switched back on.", kind: "success" });
    void list.reload();
  }

  return (
    <div className="a11y-page-body flex flex-col gap-6">
      <section aria-labelledby="ent-intro" className="flex max-w-3xl flex-col gap-2">
        <h2 id="ent-intro" className="text-xl font-bold">Organisations with their own storage or AI models</h2>
        <p role="status">{items.length === 0 ? "No organisation has connected its own storage or models yet." : `${items.length} organisation${items.length === 1 ? "" : "s"}.`}</p>
        <p className="text-fg-muted">Switching storage off stops all reads and writes there; jobs fail with a reason and nothing moves to platform storage. Switching models off stops the organisation's own models; if it chose “own models only”, AI steps are skipped rather than using ours. The organisation is told, and the change is audited.</p>
      </section>
      {items.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[48rem] border-collapse text-left">
            <caption className="a11y-sr-only">Organisations using their own storage or AI models</caption>
            <thead><tr>{["Organisation", "Own storage", "Own AI models", "Safety switches"].map((h) => <th key={h} scope="col" className="border-b-2 border-fg p-2">{h}</th>)}</tr></thead>
            <tbody>
              {items.map((it) => (
                <tr key={it.organization_id}>
                  <th scope="row" className="border-b border-border p-2 align-top">{it.organization}</th>
                  <td className="border-b border-border p-2 align-top">
                    {it.storage ? (
                      <>
                        <strong>{it.storage.status === "HEALTHY" ? "Healthy" : "Warning: failing"}</strong>{it.storage.write_enabled ? "" : ", disconnected"}<br />
                        {it.storage.bucket} ({it.storage.region}){it.storage.endpoint ? `, ${it.storage.endpoint}` : ""}<br />
                        {it.storage.files} file{it.storage.files === 1 ? "" : "s"} held{it.storage.last_failure_at ? `. Last failure ${stamp(it.storage.last_failure_at)}${it.storage.last_failure_code ? ` (${it.storage.last_failure_code.replaceAll("_", " ")})` : ""}` : ""}
                      </>
                    ) : "Not connected"}
                  </td>
                  <td className="border-b border-border p-2 align-top">
                    {it.models.kinds.length ? (
                      <>
                        {it.models.enabled ? "On" : "Off"}: {it.models.kinds.join(", ")}{it.models.own_models_only ? ". Own models only" : ""}<br />
                        Last 7 days: {it.models.calls_7d} {it.models.calls_7d === 1 ? "call" : "calls"}, {it.models.errors_7d} {it.models.errors_7d === 1 ? "error" : "errors"}
                      </>
                    ) : "None set"}
                  </td>
                  <td className="border-b border-border p-2 align-top">
                    <p className="m-0 mb-2">Storage: <strong>{it.kill.storage ? "switched off" : "on"}</strong>. Models: <strong>{it.kill.models ? "switched off" : "on"}</strong>.{it.kill.reason ? ` Reason: ${it.kill.reason}` : ""}</p>
                    <DialogTrigger>
                      <Button variant="secondary">Change switches<span className="a11y-sr-only"> for {it.organization}</span></Button>
                      <Dialog title={`Safety switches for ${it.organization}`}>
                        {(close) => (
                          <>
                            <p>Switching something off tells the organisation's administrators and is audited. Say why.</p>
                            {error && <p role="alert" className="font-semibold text-danger">{error}</p>}
                            <TextField label="Reason" value={reason} onChange={setReason} autoComplete="off" />
                            <div className="flex flex-wrap gap-3">
                              <Button variant="danger" onPress={() => void set(it, true, it.kill.models, close)} isDisabled={it.kill.storage}>Switch storage off</Button>
                              <Button variant="danger" onPress={() => void set(it, it.kill.storage, true, close)} isDisabled={it.kill.models}>Switch models off</Button>
                              <Button variant="secondary" onPress={() => void set(it, false, false, close)} isDisabled={!it.kill.storage && !it.kill.models}>Switch everything back on</Button>
                            </div>
                          </>
                        )}
                      </Dialog>
                    </DialogTrigger>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
