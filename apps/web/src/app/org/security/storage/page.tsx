"use client";

import NextLink from "next/link";
import { useEffect, useRef, useState } from "react";
import { Button, Dialog, DialogTrigger, ErrorSummary, Form, StatusMessage, TextField, notify } from "@a11y/ui";
import { Page } from "@/components/Page";
import { RequireAuth } from "@/components/RequireAuth";
import { ReauthFields } from "@/components/security/ReauthFields";
import { useForm } from "@/components/useForm";
import { post, put, type User } from "@/lib/api";
import { STATUS_ICON, STEP_LABEL, stamp, type StorageState, type StorageTestResult } from "@/lib/security";
import { useApi } from "@/lib/useApi";

/** The result of a test, in words. A failure takes focus so it is read at once, wherever the person was (SC 3.3.1). */
function TestResultView({ result }: { result: StorageTestResult | null }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => { if (result && !result.ok) ref.current?.focus(); }, [result]);
  if (!result) return <div role="status" className="min-h-6" />;
  return (
    <div ref={ref} tabIndex={-1} role={result.ok ? "status" : "alert"} id="test-result" className={`flex max-w-2xl flex-col gap-2 rounded-md border-2 p-4 ${result.ok ? "border-fg" : "border-danger"}`}>
      <p className="font-semibold"><span aria-hidden="true">{result.ok ? "✓ " : "⚠ "}</span>{result.ok ? "The connection works." : "The connection does not work."} {result.message}</p>
      <ul className="m-0 list-none p-0">
        {result.steps.map((s) => (
          <li key={s.name}>{STEP_LABEL[s.name] ?? s.name}: <strong>{s.ok === true ? "passed" : s.ok === false ? "failed" : "not allowed (optional)"}</strong></li>
        ))}
      </ul>
      {result.warnings.map((w) => <p key={w} className="text-sm text-fg-muted">{w}</p>)}
    </div>
  );
}

function Content({ user }: { user: User }) {
  const state = useApi<StorageState>("/org/security/storage");
  const [bucket, setBucket] = useState("");
  const [region, setRegion] = useState("");
  const [endpoint, setEndpoint] = useState("");
  const [keyId, setKeyId] = useState("");
  const [secret, setSecret] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [result, setResult] = useState<StorageTestResult | null>(null);
  const [testing, setTesting] = useState(false);
  const [discPassword, setDiscPassword] = useState("");
  const [discCode, setDiscCode] = useState("");
  const [discError, setDiscError] = useState("");
  const form = useForm();
  const s = state.data;
  const seeded = useRef(false);

  useEffect(() => {
    if (!s || seeded.current) return;
    seeded.current = true;
    setBucket(s.bucket ?? ""); setRegion(s.aws_region ?? ""); setEndpoint(s.endpoint_url ?? "");
  }, [s]);

  if (state.error) return <StatusMessage>{state.error.detail}</StatusMessage>;
  if (!s) return <p role="status">Loading your storage settings.</p>;
  if (!s.eligible && !s.connected) {
    return <StatusMessage>Using your own storage is part of the Enterprise plan. <NextLink href={s.upgrade_url} className="underline">See plans</NextLink> or contact us to upgrade.</StatusMessage>;
  }

  const fields = () => ({ bucket, aws_region: region, endpoint_url: endpoint.trim() || null, access_key_id: keyId.trim() || null, secret_access_key: secret.trim() || null });
  const haveSaved = s.connected;

  async function test() {
    setTesting(true); setResult(null);
    const r = await post<{ test: StorageTestResult }>("/org/security/storage/test", fields());
    setTesting(false);
    setResult(r.ok ? r.data.test : { ok: false, code: "error", message: r.problem.detail, steps: [], warnings: [] , latency_ms: 0 });
    if (r.ok) void state.reload();
  }

  async function disconnect(close: () => void) {
    setDiscError("");
    const r = await post<{ files_held: number }>("/org/security/storage/disconnect", { current_password: discPassword, mfa_code: discCode });
    if (!r.ok) { setDiscError(r.problem.detail); return; }
    close();
    setDiscPassword(""); setDiscCode("");
    notify({ title: "Disconnected", description: r.data.files_held ? `${r.data.files_held} existing file${r.data.files_held === 1 ? " stays" : "s stay"} in your bucket until ${r.data.files_held === 1 ? "it expires" : "they expire"}. New files go to the platform's storage.` : "New files go to the platform's storage.", kind: "success" });
    void state.reload();
  }

  const killed = s.killed;
  // The policy as the server wrote it, with the bucket name the person has typed (so it can be copied before saving).
  const was = s.bucket ?? "YOUR-BUCKET";
  const policyText = s.policy.split(`arn:aws:s3:::${was}`).join(`arn:aws:s3:::${bucket.trim() || was}`);
  return (
    <div className="flex flex-col gap-8">
      <section aria-labelledby="status" className="flex max-w-3xl flex-col gap-2 border border-border p-4">
        <h2 id="status" className="text-xl font-bold">Status</h2>
        <p className="font-semibold"><span aria-hidden="true">{STATUS_ICON[s.state]} </span>{s.label}</p>
        {s.connected ? (
          <dl className="grid grid-cols-[1fr_max-content] gap-x-6 gap-y-1">
            <div className="contents"><dt>Bucket</dt><dd className="font-semibold">{s.bucket} ({s.aws_region}){s.endpoint_url ? `, ${s.endpoint_url}` : ""}</dd></div>
            <div className="contents"><dt>Access key</dt><dd className="font-semibold">ending {s.key_hint}</dd></div>
            <div className="contents"><dt>New files are written there</dt><dd className="font-semibold">{s.write_enabled ? "Yes" : "No, disconnected"}</dd></div>
            <div className="contents"><dt>Files held in your bucket</dt><dd className="font-semibold">{s.files_held}</dd></div>
            {s.last_test && <div className="contents"><dt>Last test</dt><dd className="font-semibold">{s.last_test.ok ? "Passed" : "Failed"}, {stamp(s.last_test.at)}</dd></div>}
            {s.last_failure && <div className="contents"><dt>Last failure</dt><dd className="font-semibold">{stamp(s.last_failure.at)}</dd></div>}
          </dl>
        ) : <p>Not connected. New files are stored on the platform.</p>}
        {killed && <p role="alert" className="font-semibold text-danger">The platform team has switched your own storage off. Nothing is read from or written to your bucket until they switch it back on. Contact support.</p>}
        {s.status === "FAILING" && !killed && <p role="alert" className="font-semibold text-danger">We could not reach your bucket recently. Jobs that need it fail with a reason and their pages are returned. Nothing is stored on our servers instead. Choose Test connection to check it again.</p>}
        <p className="text-sm text-fg-muted">Everything of ours is kept under <code>{s.prefix}</code> in your bucket, so you can limit access to that one folder. Files are still encrypted by us before they are stored, so only the platform can open them.</p>
      </section>

      {s.write_enabled !== false && (
        <section aria-labelledby="connect" className="flex max-w-3xl flex-col gap-4">
          <h2 id="connect" className="text-xl font-bold">{haveSaved ? "Change or re-test the connection" : "Connect your bucket"}</h2>
          <p>New uploads and fixed copies go only to your bucket. If it cannot be reached the job fails with a reason; files are never quietly kept on our servers instead. The key is stored encrypted and is never shown again.</p>
          <ErrorSummary errors={form.errors} />
          <Form
            className="flex flex-col gap-4"
            onSubmit={async (e) => {
              e.preventDefault();
              setResult(null);
              let saved = false;
              await form.submit(async () => {
                const r = await put<{ saved: boolean; test: StorageTestResult }>("/org/security/storage", { ...fields(), current_password: password, mfa_code: code });
                if (!r.ok) return r.problem;
                setResult(r.data.test);
                saved = r.data.saved;
                return null;
              });
              if (saved) {
                notify({ title: "Connected", description: "New files are stored in your bucket.", kind: "success" });
                setKeyId(""); setSecret(""); setPassword(""); setCode("");
                void state.reload();
              }
            }}
          >
            <TextField id="field-bucket" label="Bucket name" value={bucket} onChange={setBucket} isRequired autoComplete="off" description="The name only, like acme-accessibility-files." error={form.fieldError("bucket")} />
            <TextField id="field-aws_region" label="Region" value={region} onChange={setRegion} isRequired autoComplete="off" description="Like eu-west-1 or ap-south-1." error={form.fieldError("aws_region")} />
            <TextField id="field-endpoint_url" label="Endpoint (only for an S3-compatible store)" value={endpoint} onChange={setEndpoint} autoComplete="off" description="Leave empty for Amazon S3. Must be a public HTTPS address." error={form.fieldError("endpoint_url")} />
            <TextField id="field-access_key_id" label="Access key ID" value={keyId} onChange={setKeyId} autoComplete="off" description={haveSaved ? `Saved, ending ${s.key_hint}. Leave blank to keep it (not possible if you change the bucket, region or endpoint).` : "From an IAM user that can use only your bucket's a11y/ folder."} error={form.fieldError("access_key_id")} />
            <TextField id="field-secret_access_key" label="Secret access key" type="password" value={secret} onChange={setSecret} autoComplete="off" description="Never shown again after you save." error={form.fieldError("secret_access_key")} />
            <ReauthFields password={password} onPassword={setPassword} code={code} onCode={setCode} needsCode={!!user.mfa_enabled} error={form.fieldError("current_password")} codeError={form.fieldError("mfa_code")} />
            <div className="flex flex-wrap gap-3">
              <Button variant="secondary" isPending={testing} pendingLabel="Testing" onPress={() => void test()}>Test connection</Button>
              <Button type="submit" isPending={form.submitting} pendingLabel="Saving">{haveSaved ? "Save connection" : "Test and connect"}</Button>
            </div>
            <p className="text-sm text-fg-muted">Test connection writes a small file under your a11y/ folder, reads it back and deletes it, and changes nothing. Saving runs the same test and saves only if it passes.</p>
          </Form>
          <TestResultView result={result} />
        </section>
      )}

      <section aria-labelledby="policy" className="flex max-w-3xl flex-col gap-3">
        <h2 id="policy" className="text-xl font-bold">Permissions to give the key</h2>
        <p>Attach this policy to the IAM user. It allows only what we need, only under our folder{bucket ? ` in ${bucket}` : ""}.</p>
        {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- a scrollable region must be focusable so keyboard users can scroll it (axe: scrollable-region-focusable) */}
        <pre tabIndex={0} aria-label="Policy to copy" className="max-h-72 overflow-auto rounded-md border border-border bg-bg-subtle p-3 text-sm">{policyText}</pre>
        <div>
          <Button variant="secondary" onPress={async () => { try { await navigator.clipboard.writeText(policyText); notify({ title: "Policy copied", kind: "success" }); } catch { notify({ title: "Could not copy. Select the text above and copy it.", kind: "error" }); } }}>Copy the policy</Button>
        </div>
      </section>

      {s.connected && (
        <section aria-labelledby="disconnect" className="flex max-w-3xl flex-col gap-3 border border-border p-4">
          <h2 id="disconnect" className="text-xl font-bold">Disconnect</h2>
          <p>Stops new files going to your bucket. Files already there stay there, and we keep the encrypted key to read and delete them until they expire. New files then go to the platform's storage.{s.files_held ? ` ${s.files_held} file${s.files_held === 1 ? " is" : "s are"} held now.` : ""}</p>
          <DialogTrigger>
            <Button variant="danger" isDisabled={s.write_enabled === false}>Disconnect my bucket</Button>
            <Dialog title="Disconnect your bucket?">
              {(close) => (
                <>
                  <p>New files will go to the platform's storage. Enter your password to confirm.</p>
                  {discError && <p role="alert" className="font-semibold text-danger">{discError}</p>}
                  <TextField label="Your password" type="password" autoComplete="current-password" value={discPassword} onChange={setDiscPassword} isRequired />
                  {user.mfa_enabled && <TextField label="Code from your authenticator app" inputMode="numeric" autoComplete="one-time-code" value={discCode} onChange={setDiscCode} isRequired />}
                  <div className="flex gap-3"><Button variant="danger" onPress={() => void disconnect(close)}>Disconnect</Button></div>
                </>
              )}
            </Dialog>
          </DialogTrigger>
        </section>
      )}
    </div>
  );
}

export default function StoragePage() {
  return (
    <RequireAuth requiredRole="COMPANY_ADMIN">
      {(user) => (
        <Page title="Your own storage" intro="Keep your documents in a bucket in your own cloud account.">
          <p><NextLink href="/org/security" className="underline">Back to security</NextLink></p>
          <Content user={user} />
        </Page>
      )}
    </RequireAuth>
  );
}
