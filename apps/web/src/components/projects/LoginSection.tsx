"use client";

import { useEffect, useRef, useState } from "react";
import { Button, Checkbox, Dialog, DialogTrigger, ErrorSummary, Form, StatusMessage, TextField, notify } from "@a11y/ui";
import { useAuth } from "@/components/AuthProvider";
import { ReauthFields } from "@/components/security/ReauthFields";
import { useForm } from "@/components/useForm";
import { patch, post, put } from "@/lib/api";
import type { LoginInfo, LoginResponse, Project } from "@/lib/projects";
import { useApi } from "@/lib/useApi";
import { Section } from "./shared";

const STATUS_WORDS: Record<string, string> = {
  WORKING: "Working: the last test or audit signed in.",
  UNTESTED: "Not tested yet. Choose Test sign-in.",
  FAILING: "Paused: signing in failed three times in a row. Audits do not use it until a test passes.",
};

function statusLine(l: LoginInfo): string {
  if (l.testing) return "Testing now. This takes up to a minute.";
  if (l.status === "UNTESTED" && l.last_test_ok === false && l.message) return `Not working: ${l.message}`;
  if (l.status === "FAILING" && l.message) return `${STATUS_WORDS.FAILING} ${l.message}`;
  return STATUS_WORDS[l.status] ?? l.status;
}

/** Test-account login for audits of pages behind a sign-in (ADR 0036). The password is write-only: nothing here is ever filled in from the server. */
export function LoginSection({ project }: { project: Project }) {
  const { user } = useAuth();
  const { data, error, reload } = useApi<LoginResponse>(`/projects/${project.id}/login`);
  const [loginUrl, setLoginUrl] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [uSel, setUSel] = useState("");
  const [pSel, setPSel] = useState("");
  const [sSel, setSSel] = useState("");
  const [okSel, setOkSel] = useState("");
  const [shots, setShots] = useState(false);
  const [enabled, setEnabled] = useState(true);
  const [mine, setMine] = useState("");
  const [mfa, setMfa] = useState("");
  const [removePw, setRemovePw] = useState("");
  const [removeCode, setRemoveCode] = useState("");
  const [removeError, setRemoveError] = useState("");
  const [testMsg, setTestMsg] = useState("");
  const form = useForm();
  const seeded = useRef(false);
  const login = data?.login ?? null;

  useEffect(() => {
    if (!data || seeded.current) return;
    seeded.current = true;
    const l = data.login;
    setLoginUrl(l?.login_url ?? `https://${data.site ?? ""}/login`);
    setUSel(l?.username_selector ?? ""); setPSel(l?.password_selector ?? ""); setSSel(l?.submit_selector ?? ""); setOkSel(l?.success_selector ?? "");
    setShots(l?.screenshots ?? false); setEnabled(l?.enabled ?? true);
  }, [data]);

  // While a test runs the page asks again every few seconds, and says the result in words when it arrives.
  const testing = !!login?.testing;
  const wasTesting = useRef(false);
  useEffect(() => {
    if (!testing) return;
    const t = setInterval(() => void reload(), 3000);
    return () => clearInterval(t);
  }, [testing, reload]);
  useEffect(() => {
    if (wasTesting.current && !testing && login) setTestMsg(login.last_test_ok ? "Sign-in works." : `Sign-in did not work. ${login.message ?? ""}`);
    wasTesting.current = testing;
  }, [testing, login]);

  if (error) {
    return <Section id="login-h" title="Signed-in audits"><StatusMessage>{error.detail}</StatusMessage></Section>;
  }
  if (!data) return <Section id="login-h" title="Signed-in audits"><p role="status">Loading.</p></Section>;
  const needsDomain = !data.domain_verified;
  const fields = () => ({
    login_url: loginUrl, username: username || null, password: password || null,
    username_selector: uSel || null, password_selector: pSel || null, submit_selector: sSel || null, success_selector: okSel || null,
    screenshots: shots, enabled,
  });

  return (
    <Section id="login-h" title="Signed-in audits" intro="Audit pages that need a sign-in. We sign in with a test account at the start of each audit, open only the pages you chose, and click nothing else.">
      <div className="flex max-w-2xl flex-col gap-2 rounded-md border-2 border-fg p-4">
        <p className="font-semibold">Use a test account that holds no real personal data.</p>
        <p className="text-sm">Pages you audit while signed in can show that account&apos;s details. Findings keep a short piece of each page&apos;s code, and share links show it too. Screenshots of signed-in pages are off unless you turn them on below. Two-step verification, CAPTCHAs and signing in through another company&apos;s page (single sign-on) are not supported: use an account that does not need them.</p>
      </div>
      {needsDomain && <StatusMessage>Confirm that you own {data.site} first (see “Site and verification” above). A login is only used on a site you have verified.</StatusMessage>}
      {login && (
        <div className="flex flex-col gap-1" aria-live="polite">
          <p><span className="font-semibold">Saved account:</span> {login.username_hint}. <span className="font-semibold">Sign-in page:</span> <span className="[overflow-wrap:anywhere]">{login.login_url}</span></p>
          <p role="status" className="font-semibold">{statusLine(login)}</p>
          {login.last_test_at && <p className="text-sm text-fg-muted">Last tried {new Date(login.last_test_at).toLocaleString("en-GB", { dateStyle: "long", timeStyle: "short" })}{login.last_landed_path ? `, landed on ${login.last_landed_path}` : ""}.</p>}
          {!login.enabled && <p className="text-sm">Switched off: audits do not sign in unless you ask them to.</p>}
        </div>
      )}
      <div className="sr-only" role="status">{testMsg}</div>
      <ErrorSummary errors={form.errors} />
      <Form
        className="flex flex-col gap-4"
        onSubmit={async (e) => {
          e.preventDefault();
          const ok = await form.submit(async () => {
            const r = await put<{ login: LoginInfo }>(`/projects/${project.id}/login`, { ...fields(), current_password: mine, mfa_code: mfa });
            return r.ok ? null : r.problem;
          });
          if (ok) {
            notify({ title: "Login saved", description: "Choose Test sign-in to check it.", kind: "success" });
            setPassword(""); setMine(""); setMfa(""); setTestMsg("");
            void reload();
          }
        }}
      >
        <TextField id="field-login_url" label="Sign-in page address" value={loginUrl} onChange={setLoginUrl} isRequired autoComplete="off" description={`On ${data.site}, using https.`} error={form.fieldError("login_url")} />
        <TextField id="field-username" label="Test account username or email" value={username} onChange={setUsername} autoComplete="off" isRequired={!login} description={login ? `Saved as ${login.username_hint}. Leave blank to keep it.` : undefined} error={form.fieldError("username")} />
        <TextField id="field-password" label="Test account password" type="password" value={password} onChange={setPassword} autoComplete="new-password" isRequired={!login} description={login ? "Saved. Leave blank to keep it. It is stored encrypted and never shown again." : "Stored encrypted and never shown again."} error={form.fieldError("password")} />
        <fieldset className="flex flex-col gap-3">
          <legend className="font-bold">Fields (only if sign-in cannot find them by itself)</legend>
          <p className="text-sm text-fg-muted">CSS selectors, like <code>#email</code>. Leave empty and we look for the username box, the password box and the sign-in button. Sign-ins that ask for the username first and the password on the next screen work without any of this.</p>
          <TextField id="field-username_selector" label="Username field" value={uSel} onChange={setUSel} autoComplete="off" error={form.fieldError("username_selector")} />
          <TextField id="field-password_selector" label="Password field" value={pSel} onChange={setPSel} autoComplete="off" error={form.fieldError("password_selector")} />
          <TextField id="field-submit_selector" label="Sign-in button" value={sSel} onChange={setSSel} autoComplete="off" error={form.fieldError("submit_selector")} />
          <TextField id="field-success_selector" label="Something that shows you are signed in" value={okSel} onChange={setOkSel} autoComplete="off" description="Optional. For example a Sign out button. Without it, signing in worked when the password box has gone and the page is no longer the sign-in page." error={form.fieldError("success_selector")} />
        </fieldset>
        <Checkbox label="Sign in when auditing this project" isSelected={enabled} onChange={setEnabled} />
        <Checkbox label="Take screenshots of signed-in pages" isSelected={shots} onChange={setShots} />
        <ReauthFields intro="Saving a test-account login needs your password again. The change is recorded, and every administrator is told by email." password={mine} onPassword={setMine} code={mfa} onCode={setMfa} needsCode={!!user?.mfa_enabled} error={form.fieldError("current_password")} codeError={form.fieldError("mfa_code")} />
        <div className="flex flex-wrap gap-3">
          <Button type="submit" isPending={form.submitting} pendingLabel="Saving" isDisabled={needsDomain}>{login ? "Save changes" : "Save login"}</Button>
          {login && (
            <Button
              variant="secondary"
              isDisabled={testing || needsDomain}
              onPress={async () => {
                setTestMsg("");
                const r = await post(`/projects/${project.id}/login/test`);
                if (r.ok) void reload();
                else notify({ title: "Could not start the test", description: r.problem.detail, kind: "error" });
              }}
            >
              Test sign-in
            </Button>
          )}
        </div>
      </Form>
      {login && (
        <div className="flex flex-wrap gap-3">
          <Button variant="secondary" onPress={async () => { const r = await patch(`/projects/${project.id}/login`, { enabled: !login.enabled }); if (r.ok) { setEnabled(!login.enabled); void reload(); } }}>
            {login.enabled ? "Switch off" : "Switch on"}
          </Button>
          <DialogTrigger>
            <Button variant="danger">Remove login</Button>
            <Dialog title="Remove the saved login?">
              {(close) => (
                <>
                  <p>The saved username and password are deleted. Audits of this project then audit as a visitor. Enter your password to confirm.</p>
                  {removeError && <p role="alert" className="font-semibold text-danger">{removeError}</p>}
                  <TextField label="Your password" type="password" autoComplete="current-password" value={removePw} onChange={setRemovePw} isRequired />
                  {user?.mfa_enabled && <TextField label="Code from your authenticator app" inputMode="numeric" autoComplete="one-time-code" value={removeCode} onChange={setRemoveCode} isRequired />}
                  <div className="flex gap-3">
                    <Button
                      variant="danger"
                      onPress={async () => {
                        const r = await post(`/projects/${project.id}/login/remove`, { current_password: removePw, mfa_code: removeCode });
                        if (r.ok) { close(); setRemovePw(""); setRemoveCode(""); setRemoveError(""); seeded.current = false; notify({ title: "Login removed", kind: "success" }); void reload(); }
                        else setRemoveError(r.problem.detail);
                      }}
                    >
                      Remove login
                    </Button>
                  </div>
                </>
              )}
            </Dialog>
          </DialogTrigger>
        </div>
      )}
    </Section>
  );
}
