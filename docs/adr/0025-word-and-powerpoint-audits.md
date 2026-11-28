# ADR 0025: Word and PowerPoint audits

- **Status:** Accepted
- **Date:** 2026-11-29

## Decisions
- **We read the file's own XML; we do not open it in Office or render it.** A `.docx` or `.pptx` is a ZIP of XML parts. The checks
  parse those parts with `defusedxml` (DTDs forbidden), with a size cap per part, and never write to disk or run anything. The
  upload pipeline (ADR 0020) has already refused unsafe archives, macros and entity declarations; a damaged or hostile part found
  here is reported as the customer's file, not as our fault, and charges the pages (the work was started) the same way a damaged PDF does.
- **Checks, and why these.** They are the ones Word's and PowerPoint's own Accessibility Checkers make, plus a few that real
  files fail often. *Word:* document title, language, images with no or file-name alt text, tables with no header row, merged or nested tables,
  long documents with no headings, skipped heading levels, "click here" and raw-address links, hand-typed lists, blank lines used
  for spacing, text boxes and floating pictures. *PowerPoint:* presentation title, slides with no title, duplicate titles, pictures
  and charts with no or file-name alt text, tables with no header row, a title that is not read first, language, very small text,
  vague links, audio or video. File-name alt text (for example `photo1.jpg` or `Picture 3`) counts as missing: PowerPoint fills it
  in automatically, and it is read out and means nothing.
- **Plain language and Office menus, from a reviewed catalog.** `rules/documents/ooxml.yaml` holds, for each check, severity, why it
  matters, how to fix it in Word or PowerPoint's own menus, WCAG criteria and "needs a person" (alt text, merged tables, reading
  order, media: a tool can find the problem but cannot write the fix or judge it). It is `draft` until an accessibility specialist
  reviews it, like the PDF catalog. A test keeps the catalog and the code in step: every check made is explained, and no explanation is unused.
- **Honest results.** The same caveat as PDFs, worded for Word or PowerPoint, on every result: automated checks cannot judge whether
  alt text is meaningful or colours have enough contrast. Slide numbers are slide numbers; Word files have no reliable page numbers,
  so findings say where in words ("Image 2, near “Revenue grew”").
- **Thresholds are admin settings** (`documents.office_checks`, global, plan or organisation): smallest text size, how many words make a
  document "long", how many typed bullets make a "list", how many blank lines in a row, and words per page. The right strictness depends on the buyer.
- **Pages for the quota.** PowerPoint: the slide count. Word: an estimate, because the page count Word stores is only as fresh as its last
  save and is missing from files other tools make. The estimate is the larger of Word's own count and `words / words-per-page`. It sets the
  quota only and never refuses a file; the length limit applies only to the count Word itself recorded.
- **One audit pipeline.** The same start, quota reservation and settlement, queue, task, findings table, results page and `/v1`
  endpoints as PDFs. The audit records which standard it used (`PDF_UA_1`, `DOCX_A11Y`, `PPTX_A11Y`).

## Not built yet (honest list)
- No fixing of Word or PowerPoint files here, and no human review for them: those paths are PDF-only (ADR 0022, 0023) and say so. The
  steps under each finding let the customer fix the file in Office.
- No colour-contrast check (a real check needs the effective colours after themes and styles are resolved), no check of reading order
  inside Word (it follows the document), no embedded-image text-in-image detection, no EPUB.
- Charts are recognised by their XML type; SmartArt and unusual embedded objects are only partly recognised.
- Word's "document language" check follows the document default and run settings, not a per-paragraph analysis.
- The rule wording is a draft and covers 24 checks.
