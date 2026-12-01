# ADR 0027: An Enterprise organisation's own storage and own AI models

- **Status:** Accepted (demo slice built; follow-on listed below)
- **Date:** 2026-12-01
- **Plan:** section 3.22. Stories US-290 to US-307.

## Why
Large customers ask where their files live and which AI sees them. The answer has to be "in our own accounts". Before this, every
file went to the platform's bucket (regions shared the platform's credentials) and an organisation could use its own AI keys only for
three fixed providers.

## Decisions

**Storage**
- **A connection is one row** (`org_storage_connections`, one per organisation, RLS-isolated). The access key and secret are
  encrypted with the platform master key (the same `SecretBox` as every other secret) and never returned, logged or sent to the
  browser. The page shows only the last four characters of the key id.
- **A saved connection is a connection that passed.** `connect()` runs the test first (write a probe, read it back, delete it, then
  an optional list) and saves only if it passed. The test reports the failing step and one of a fixed set of codes (bucket not
  found, wrong region, bad key, bad secret, clock skew, access denied for write/read/delete, unreachable, endpoint not allowed). Only
  provider error *codes* are used, never provider text. A key typed for one place is never reused for another: changing the bucket,
  region or endpoint needs the key typed again.
- **Where each file lives is recorded** (`documents.storage_target` = `platform` or `org`). Reads, deletes and the retention sweep go
  to that target and no other. New files go to the organisation's bucket whenever its connection is switched on.
- **No silent fallback.** If the bucket cannot be reached, the upload is refused with a reason ("access denied when writing ...
  nothing was stored on our servers instead"); a scan, audit, fix or AI run fails with the same reason, and the pages are returned
  by the existing system-fault path (`charge=False`). The same holds when the plan no longer includes the feature or the platform
  switch is off: writes are refused with a reason, never redirected. A downgrade still lets the organisation read and delete what is
  already in its bucket. The platform switch stops reads and deletes as well, because it exists for emergencies.
- **Everything of ours sits under `a11y/<organisation>/`**, so the customer can limit the key to one folder. The store wrapper
  refuses any key outside that prefix. The page shows a ready least-privilege policy (Put, Get, Delete on the prefix; List with a
  prefix condition).
- **Our per-file envelope encryption stays on** (ADR 0020): the customer's bucket holds ciphertext only the platform can open. The
  customer-KMS alternative is still an open decision (plan section 5, item 26).
- **Custom endpoints are public HTTPS on port 443 only** (`ssrf.customer_endpoint`): no credentials in the address, no private or
  internal address, no `localhost`/`.local`/`.internal`; the host must resolve only to public addresses (`check_customer_endpoint`),
  at save time and for storage again at test time. Development hosts (`SCAN_DEV_ALLOW_HOSTS`) are the only exception, so the local
  object store can be used on a developer machine; that setting is refused in production.
- **Failure handling never opens a second database connection.** A failure raised inside a request or job queues the task
  `security.storage_failed` on the system queue, rate-limited to one a minute per organisation and code. The task marks the
  connection FAILING (once per failure episode) and emails the organisation's administrators once. A passing test clears the
  warning.
- **Disconnect** stops new writes. While files remain in the bucket the encrypted key is kept so they can still be read and
  deleted; the retention sweep removes the key when the last file is gone. A different bucket cannot replace one that still holds
  files (the files could not be found).
- **Human reviewers never open files in a customer's own bucket.** A reviewer is one of our staff, and we do not hand staff a
  customer's keys. Requesting a review for such a file is refused with a plain message.

**AI models**
- **Revised 2026-12-02: a list of models, with the kinds ticked on each and a default per kind.** The first design asked for one
  model per kind, which meant typing the same provider, address and key again for each kind a model could do. The setting is now
  `ai.byok.own_models` (each: name, provider, address, key, model name, the kinds it handles) and `ai.byok.defaults` (the model used
  first for each kind). A model ticked for text and image is one model with both abilities. A kind with one model needs no choice; a
  default that no longer fits (model removed, switched off, kind unticked) moves to the first model that does. Other models that
  handle the kind are fallbacks if the default fails. Settings saved in the first shape (`slots`, including "same as") are converted
  on read, so nothing already entered is lost. Use and errors are counted per model. The text below describes the first design's
  slots; the behaviour it lists (own-models-only, endpoint rules, metering, data policy) is unchanged.
- **One slot per kind of input** (`ai.byok.slots`: text, image, audio, video). A slot is a provider type, an endpoint when needed,
  a write-only key and a model name; cost and context size are not asked because the customer pays its own provider. Provider
  types for tenants are now OpenAI, Azure OpenAI, DeepSeek, Anthropic and OpenAI-compatible (vLLM, a company gateway, a self-hosted
  model). The older provider and model lists keep working.
- **The gateway turns each slot into an ordinary provider and model** (`own-text`, `own-image`, ...), so routing, metering,
  fallbacks and the data policy are unchanged. A text slot serves tasks that need text; an image slot serves tasks that need vision.
  Audio and video serve no task yet (Phase 4) but can be saved and tested now: their test is a connection check against the
  provider's model list, and says so.
- **"Own models only" is a promise, and fails closed.** With it on, the platform's models are never used: if the task is not one of
  those the organisation chose, the plan no longer includes the feature, the platform switched it off, no slot fits, or every own
  call fails, the AI step is skipped with a reason (`own_models_only` or `all_failed`). Without it, an unmatched task goes to the
  platform as before. `fallback_to_platform` still exists for the organisation that wants it.
- **Own models and the data policy.** A model the organisation set up itself (a slot) is its own account, so the zero-retention and
  region rules, which protect data from leaving the organisation's accounts, are not applied to it. The organisation's "AI on
  documents" switch still applies to every provider. The older hand-made providers still declare their own policy (ADR 0024).
- **Simple setup (added 2026-12-02).** A person can paste the address exactly as the provider shows it, for example
  `https://x.cognitiveservices.azure.com/openai/responses?api-version=2025-04-01-preview`. We keep only the address and read two
  facts from the path and query: the API it speaks (`api_style` = chat or responses) and the Azure `api_version`; the page shows what
  was detected and lets the person change the API. **Responses API support** was added to the adapter (`/openai/responses` for Azure,
  `/responses` otherwise; `max_output_tokens`, no temperature, `store: false`, pictures as `input_image`, answer text read from the
  `message` items). A refused request (HTTP 400 and similar) now carries the provider's own one-line `error.message`, so a setup
  mistake can be fixed; request bodies are never included. **One model for several kinds:** a kind can be set to use another kind's
  model (`same_as`), which copies its provider, address, key and name at use time, so a model that can read text and pictures is
  set up once. Use and errors are still counted per kind. Turning the source off turns the kinds using it off; a kind that points at
  nothing, at itself or in a loop is refused when saved.
- **Addresses are checked again before every call** (the name could be repointed at an internal address after saving), and every
  provider response is read through a size limit (4 MB), so a broken or hostile endpoint cannot stream without end. Redirects are
  never followed.
- **Metering** is unchanged: calls are recorded with `byok=true`, never count against platform budgets, and the page shows calls,
  errors and tokens per kind this month.

**Controls**
- **Entitlements:** `byo_storage` (new) and `byok_ai` (existing), both on the Enterprise plan by default and grantable per plan or
  organisation by an administrator. Both are checked at use time.
- **Re-authentication.** Connecting, disconnecting and changing models need the person's password again (and a current two-step code
  when they use one) in the same request. Five wrong passwords in fifteen minutes lock further attempts for the rest of the window
  (counted in the audit log, so it holds across processes).
- **Audit and notification.** Every change is written to the audit log and emailed to all administrators (`security.changed`);
  a failing bucket is emailed once (`security.storage_failed`). The security page lists the changes with who and when.
- **Platform switches.** Setting `security.kill` (per organisation; storage and models separately; a reason is required to switch
  off). It is written only by the platform admin API. The organisation is told and sees it in its activity list.
- **Platform overview** (`/admin` > Enterprise security): which organisations use either feature, health, files held, seven-day
  call and error counts, with the switches. Secrets and file contents are never shown.

## Not built yet (honest list)
- **Generated reports and screenshots are not written to the customer's bucket.** Web-scan reports (PDF, DOCX, CSV, VPAT) and page
  screenshots still live in the platform database. Uploads, scanned originals and fixed copies do go to the customer's bucket.
- **Cross-account role mode** with an External ID (US-304); **moving existing files** into the bucket (US-305); **customer KMS**
  (US-306); **scheduled health checks** (US-307). A connection is checked when the page's test is pressed and when a job fails.
- The older `/org/ai` page stays, but it now goes through the same code as `/org/security/models`, so it also asks for the
  password, writes the same audit entry and sends the same email.
- Audio and video slots have no sample call, only a connection check, until Phase 4 gives them a feature.
- Bedrock as an own-model provider (needs the deferred adapter).
- A real S3 bucket has not been exercised in CI; the connection test is covered against an in-memory fake and the local
  S3-compatible store. Run the demo script against a real bucket before the customer meeting.
