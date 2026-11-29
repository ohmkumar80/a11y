# ADR 0026: Fixing Word and PowerPoint files, and AI-drafted fixes

- **Status:** Accepted
- **Date:** 2026-11-29

## Why
Customers could audit PDF, Word and PowerPoint files but could fix only tagged PDFs, and only by typing every change themselves.
The audit page told Word and PowerPoint users to go and do it in Office. Two changes: the same guided fix now covers Word and
PowerPoint, and an optional "Suggest fixes with AI" step drafts the form so people check and edit instead of starting from blank.

## Decisions
- **One plan, one engine shape.** `FixPlan` (ADR 0022) gains `table_headers` and `slide_titles`; ids say what they point at
  (`img:3`, `p:14`, `tbl:2`, `sl:5`; a PDF id is still an object number). The API checks a plan against the structure stored with
  the audit, the worker checks it again against the real file, and a plan that no longer fits is refused, never guessed at. The
  fixed copy is a new document (same kind as the original) linked to it, re-audited with the same engine, and gated: no new
  critical or serious finding, otherwise nothing is stored and the pages are given back. The original is never changed.
- **What is fixed.** Both: title, language, a description for a picture or chart, a header row on a table. Word: the level of a
  heading (the paragraph is given the Heading N style, created if the file lacks it, so its look follows that style; the page says
  so). PowerPoint: a title for a slide that has none, added as a real title placeholder placed just above the slide so it is read first
  and the slide looks the same (Microsoft's own guidance); if the slide already has an empty title box, that box is filled instead,
  which makes the title visible there.
- **Same enumeration for reading and writing.** `office_structure.py` is the only place that decides which element an id means;
  the fix engine uses it too, so an id cannot point at a different image than the one the person saw.
- **lxml, not the audit's parser, for writing.** Rewriting with a library that renames XML prefixes (`w:` becomes `ns0:`) can make
  Office report the file as damaged, because attributes such as `mc:Ignorable="w14"` refer to prefixes by name. lxml keeps them
  (a test asserts this). Parsing forbids DTDs and entities and the part-size cap applies. Parts we do not change are copied byte for
  byte (a test asserts this too). A file with no properties part gets one, with its content-type and relationship entries.
- **AI drafts, a person decides.** A run is a background job on the documents worker (`docs.suggest_fixes`, table
  `document_ai_runs`, one active run per document, a run that never finished is shown as failed after thirty minutes). It stores only
  *suggestions*. The fix page puts them in the form only where the person has not written anything, marks each as an "AI draft" in
  words (never colour alone) and says how it was made, and typing over a draft takes it over. Nothing changes in the file until the
  person builds a copy. Drafting uses no document pages.
- **What is AI and what is a rule.** AI: title and language (from the text), a picture description, slide titles. Rules, no model:
  heading levels that skip are brought back in order (no heading more than one level below the one before; the first is left),
  and tables with no header row are offered for one. A model could only make these worse, and the page says which is which.
- **Pictures.** When a model that can see is set up for the `alt_text` task, the picture is sent with the words around it. Otherwise
  the words around it go to `doc_fix_suggest` (text) and the draft says it was written without seeing the picture; when there is no
  nearby text either, the image is listed as "describe it yourself". A model that calls an image decorative is not obeyed: the image
  is listed for the person, with how to mark it decorative in Office. Charts are described from their context only. **PDF:** a tagged Figure is tied to marked content on a page (its MCID); `pdf_images.py`
  finds the bitmap drawn inside it, decodes it ourselves, shrinks it to 1024 px and re-encodes it as PNG/JPEG, so the model never gets the PDF's
  own bytes. Pixel count is checked before decoding. A figure drawn as vector graphics (icons, shapes, a chart made of lines) has no bitmap: we track the page's
  transformations through its drawing commands to find where the figure is drawn, render that page with pdfium (pypdfium2) and crop the area, so
  the model still sees it. A figure only a few points across (a rule, a dot) is reported as too small, once, and not sent. Rotated pages and
  figures that only contain text cannot be placed: they fall back to the page's text and headings, and the draft says it was written without
  seeing the picture. pdfium parses an untrusted file, in the documents worker's unprivileged container, as veraPDF and WeasyPrint already do.
  A PDF full of vector figures costs one model call each (up to the per-run limit), so a 150-figure file is 150 calls.
- **Gateway and policy.** `Message` can carry images; the OpenAI-format and Anthropic adapters send them. Every call is made with
  `data_class="customer_document"` and `doc_fix_suggest` is in `DOCUMENT_TASKS`, so the organisation's data policy (ADR 0024) decides
  which provider may receive the content, fail-closed, whatever the caller does. The start endpoint also refuses early with the
  policy's own words so a person is not left waiting; a policy change after asking fails the run closed. `alt_text` calls pass
  `customer_document` explicitly.
- **A document is untrusted input.** Its text goes in tags, and the model is told it is data. The reply is never followed: it is parsed
  as JSON and every field is validated before it can be a suggestion (title length, a language must match the BCP 47 pattern, ids must
  exist, descriptions are cleaned of "image of", file names and over-long text). A test feeds it injected and malformed replies.
- **Limits are admin settings** (`documents.ai_fix`, global, plan or organisation): on or off, most images per run (200), largest
  image sent (4 MB), most text per request, longest description, and whether pictures may be shown to a model at all.
- **Human review stays PDF-only** and now refuses Word and PowerPoint with a clear message (it shares the fix editor, which a reviewer
  cannot use for Office files yet).

## Not built yet (honest list)
- AI descriptions for untagged PDFs, for rotated pages and for figures that are only text; marking a PDF figure as an artifact (decorative) so it leaves the reading order, which is what most decoration needs; marking an image decorative; colour contrast; text-in-image detection.
- A per-plan allowance for AI drafts: today a run is limited by the organisation's AI budget on the route (`monthly_budget_usd`) and
  the per-run caps above, and is metered in `ai_usage`, but there is no plan entitlement like the code-fix credits (ADR 0019).
- A model route for `doc_fix_suggest` and `alt_text` must be configured by an administrator; until then the page says drafting is not
  fully set up and still offers the rule-based suggestions. Whether any particular model writes good descriptions has not been
  measured: the descriptions need a human check and the page says so.
- Slide titles for slides that are only pictures, a list-style "mark as decorative", and the page-preview problem shared with ADR 0022.
- Human review for Word and PowerPoint, and `/v1` fix endpoints.
