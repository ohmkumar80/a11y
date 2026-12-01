# ADR 0028: The AI tools hub

- **Status:** Accepted (text tools built; media tools listed but not built)
- **Date:** 2026-12-02
- **Plan:** section 3.23. Stories US-310 onward (epic E24).

## Why
The client's existing application offers a panel of ten AI tools: Generate Assessments, Images, Text, Translations, Content Editing,
Standards Alignment, Video, Accessibility Service, Audio and Promptly. The Enterprise offer needs the same breadth, and some tools
should also be available on the Pro tier (Growth here), with the split controlled by an administrator, not by a deploy.

## Decisions
- **Our own names (2026-12-02).** The tools carry our names, not the client's panel labels: Writing Studio, Translator, Clarity Editor,
  Prompt Coach, Quiz Builder, Standards Match, Access Check, and Image, Voice and Video Studio. An administrator can change any name
  in the AI tools tab (setting `tools.catalog`, `label`), globally or for one organisation, with no deploy.
- **One hub, reached from the side navigation after sign-in** (`/workspace/tools`), one page per tool (`/workspace/tools/run?tool=...`).
  Every tool is shown to everyone. One the person cannot use says why in words (not part of the plan, switched off, monthly limit,
  not set up yet, coming soon) instead of disappearing.
- **Which plan gets which tool is a setting** (`tools.catalog`, global, with per-organisation override). Each tool has: switched on,
  the plans allowed, and a monthly run limit per plan (no row = unlimited). Tools with no row use built-in defaults: Growth and
  Enterprise get Generate Text, Translations, Content Editing and Promptly (Growth limited to 200 runs a month); Enterprise alone gets
  Assessments, Standards Alignment and the media tools; the Accessibility Service is on every plan. The admin tab "AI tools" edits
  it as a matrix. "Pro" is the Growth plan; there is no new plan.
- **Every tool is one AI task** (`tool_text`, `tool_translate`, `tool_edit`, `tool_prompt`, `tool_assessment`, `tool_standards`; the
  Accessibility Service's alt text uses the existing `alt_text`). An administrator gives each its own model in the AI tab; an
  Enterprise organisation's own models (ADR 0027) serve them automatically, and "own models only" is honoured (the run is refused
  with a reason, never sent to the platform's model). The tool tasks start with a larger answer size and a longer timeout than the
  code-fix tasks.
- **Default models (2026-12-02).** The platform setting `ai.defaults` names one model for text work and one for picture work. A task
  with no model of its own (`ai.route.<task>`) uses the default for its kind, so choosing two models switches on every task of
  those kinds instead of routing each task by hand; a task can still be given its own model, which wins. The admin AI tab shows the
  two defaults, and Quick add now asks what the model handles (text, image) and whether to make it a default, and accepts a pasted
  full address. Note that setting a default switches on every task of that kind, including ones that were deliberately off.
- **Output is checked, not trusted.** Plain-text tools are cleaned of a code fence. Tools that return structure ask for JSON mode and
  must pass validation; one repair attempt feeds the error back to the model; a second failure ends the run as FAILED, with a plain
  message, and it is not counted. Specifically:
  - *Assessments:* each question must have the right shape (multiple choice has 3 to 5 distinct options and an answer that is one of
    them, a letter is turned into the option's text; true/false is True or False). Questions that fail, or of a kind that was not
    asked for, are dropped and the page says how many. The page always says to check every question and answer.
  - *Standards Alignment:* codes are accepted only if they are in the administrator's catalogue for that framework (`tools.standards`);
    others are dropped and counted. A framework with no catalogue still works, but every code is marked "NOT checked" in the answer
    and on the page. We do not ship invented catalogues: the three starter frameworks have none.
  - *Alt text:* "DECORATIVE" from the model is turned into a clear "use empty alt text" message.
- **Nothing the AI writes is rendered as HTML.** Output is shown as text, so a tool cannot inject markup into the page.
- **Results are kept** (`tool_runs`) for the organisation's retention period, then deleted by an hourly sweep. People see their own;
  administrators see everyone's in their organisation. A picture sent for alt text is never kept. Monthly limits are counted from
  successful runs only. A run is also limited to 30 a minute per organisation.
- **Master switch:** feature flag `ai_tools`, global, per plan or per organisation.
- **Data policy.** The text a person types into a tool is not a customer document, so the document rules of ADR 0024 (AI on
  documents, zero retention, regions) do not apply to it. Own-models-only and the organisation's budget do.

## AI cost view (2026-12-02)
`/admin` > AI costs (`/admin/ai-costs`, story US-235) shows what AI costs and where, for 7 days to a year: calls, errors, answers served by a
fallback, tokens, cost, cost per call and speed (average and slowest 5%), by task (the tools are the `tool_*` tasks, with finished runs
beside them), by model, by organisation (the biggest 100) and by day, plus CSV export of each table. Every provider attempt is a row, so
error and fallback rates are real; a new column records whether an answer came from a fallback (migration 0026).
- **Cost means what the platform paid.** Calls on an organisation's own account are counted as calls and tokens but never added to our
  cost, and are shown separately.
- **A cost is only as good as its price.** Model prices start at 0, so a model that was used but has no price is called out and its
  cost shows as $0; prices are set on the same page (dollars per million tokens), versioned and audited. A new price applies to calls
  made after it is saved; rows already recorded keep the cost they had.
- Only totals are shown, never prompts, answers or file names. CSV names are protected against spreadsheet formulas.
- **Organisation administrators get their own view** (`/org/ai-usage`): requests, tokens, errors, what for, by day, finished tool runs
  by person and each tool's runs against its monthly limit, for 7 to 90 days. It shows usage, never what the platform paid (our cost
  per call is not the customer's price). Members cannot open it.
- Not built: a cap per organisation, margin per tenant (needs worker and storage cost), the cost-versus-quality comparison.

## Not built yet (honest list)
- **Generate Images, Generate Audio and Generate Video are listed as "Coming soon" and cannot be run.** They need image, speech and
  video model adapters (different APIs from chat), a place to store what they make (the customer's own bucket if connected, ADR 0027),
  and cost controls. Video generation APIs are asynchronous and differ a lot between providers.
- Promptly is a prompt writer and improver. A saved prompt library is not built.
- Assessments are shown and copied as text. Export to a document or to a learning-system format is not built.
- Standards catalogues must be entered by an administrator (Settings, `tools.standards`); there is no import screen.
- Tool prompts are in code, not editable in the admin, and are not yet under the evaluation gate other AI tasks will use.
- Usage is limited per organisation and plan. There is no per-user limit.
