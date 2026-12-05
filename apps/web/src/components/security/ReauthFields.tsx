"use client";

import { TextField } from "@a11y/ui";

/** The "prove it is you" step for a risky change (plan 3.22). The password is sent with the change itself, never stored. */
export function ReauthFields({ password, onPassword, code, onCode, needsCode, error, codeError, intro }: {
  password: string; onPassword: (v: string) => void; code: string; onCode: (v: string) => void;
  needsCode: boolean; error?: string; codeError?: string;
  /** What the change is, when it is not about files or AI (the default wording). */
  intro?: string;
}) {
  return (
    <fieldset className="flex max-w-xl flex-col gap-3">
      <legend className="text-xl font-bold">Confirm it is you</legend>
      <p className="text-sm text-fg-muted">{intro ?? "Changes to where your files live or which AI sees them need your password again. They are recorded, and every administrator is told by email."}</p>
      <TextField id="field-current_password" label="Your password" type="password" autoComplete="current-password" value={password} onChange={onPassword} isRequired error={error} />
      {needsCode && <TextField id="field-mfa_code" label="Code from your authenticator app" inputMode="numeric" autoComplete="one-time-code" value={code} onChange={onCode} isRequired error={codeError} />}
    </fieldset>
  );
}
