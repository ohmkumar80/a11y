# ADR 0029: Colour-contrast fixes from what the scanner measured

- **Status:** Accepted
- **Date:** 2026-12-02
- **Builds on:** ADR 0011 (code-fix copilot)

## Why
"Suggest a code fix" ended in "We could not produce a fix we trust" for most findings, above all colour contrast, which is the most
common finding. The fixer judges a fix by re-scanning the element ON ITS OWN (a bare tag in an empty page), and contrast depends on
the page around the element (its real background), so the problem could not be reproduced and nothing was offered.

## Decisions
- **Measure at scan time.** For every element the scanner records the computed text colour, the effective background (the first opaque
  background going up the tree, translucent layers blended), the font size and weight, and whether the background is one solid
  colour. A picture or gradient behind the text, or a faded ancestor, marks the background as not solid. For contrast findings this is
  kept in `scan_findings.evidence` (migration 0027).
- **Work the fix out by arithmetic.** The WCAG contrast ratio is a formula. From the measurements we find the colour closest to the
  text colour (same hue and saturation, only lighter or darker) that reaches the required ratio (4.5, or 3 for large text), aiming a
  little above the minimum so rounding to hex cannot fall under it; if a mid-tone background makes that impossible we settle for the
  exact minimum, which black or white always reaches. The answer is a CSS rule for the element's selector, plus the alternative of
  changing the background instead. No model is called and no AI credit is used: the rung is `measured`.
- **Say so when we cannot.** Text on a picture, gradient or faded layer is not measured reliably, so no colour is promised
  (`background_not_solid`). If our measurement says the text already passes (the engine measured another state or layer) we say that
  (`measured_ok`). An element with no size, such as an option inside a datalist, is a false alarm (`not_rendered`).
- **False alarms are dropped at the source.** A contrast finding on an element with no size is not recorded at all: there is no text on
  screen to read, and only some engines report it.
- **A colour fix is never taken from the cache.** Two elements with the same tag can have different colours on the page, so contrast
  fixes are recomputed (they cost nothing) instead of reusing a look-alike's.
- **Older findings still work when their message carries the colours** (axe writes them in its summary); otherwise they get the specific
  reasons above.
- **A cut-short tag does not block it.** The scanner keeps only the first 300 characters of a tag, so a long inline style arrives cut in
  the middle. A colour fix needs the measurements, not the tag.

## Measured on a real site (orjur.com, 152 contrast findings)
Before: essentially all ended in "could not reproduce". Now: 85 get a checked fix, 39 are flagged as on a picture or gradient and 28 as
already passing on the measurement. Eight false alarms (datalist options) no longer appear.

## Not built yet
- Other rules that depend on the page around the element (labels that live elsewhere, landmarks) still re-scan the tag alone.
- The suggestion changes the text colour only. A design system may want a token, not a hex value, and a person must still apply it where
  the colour is set (the notes say so).
- Hover, focus, disabled and dark-mode states are not measured: only the state the scanner saw.
