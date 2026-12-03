# ADR 0035: One email layout, and a picture of each problem in reports

- **Status:** Accepted
- **Date:** 2026-12-03
- **Builds on:** ADR 0013 (notifications), ADR 0017 (notification centre), ADR 0009 (reports), PROJECT_PLAN 3.14 "shared blocks"

## Email layout (`a11y_core/email_layout.py`)
- **One layout for all email.** Every event, the admin preview and the test send go through `notify.render_event`, which calls the layout. A brand change is made in
  one file. Wording stays admin-editable; the layout does not.
- **Semantic and image-free.** `header`, `main`, one `h1`, paragraphs, `footer`; the name "a11y" is text. Many clients block images and a screen reader gets nothing from one.
- **No layout tables.** A centred `div` with `max-width` works in every client that matters. Outlook for Windows ignores `max-width` and shows the column full width, which
  still reads well. This keeps the existing rule that `check_email_html` refuses tables.
- **Styles are inline,** with one small `<style>` for dark mode. A client that drops the style block still shows a complete light email.
- **The action is a button-styled link and its address is printed under it,** so it works when styles or links are stripped. A preheader (the first sentence, hidden in the
  message) shows beside the subject in inboxes.
- **Footer:** why the email was sent, links to the accessibility statement and help, and "Powered by 9th Direction Technology Solutions Private Limited" (as in the web app and reports).
- **Colours** are the product's. Every pairing is at least 4.5:1, asserted in `test_notifications.py` for light and dark.
- **Plain-text part** has the same content and footer.

## Pictures in reports (`a11y_documents/shots.py`)
- **One cropped, outlined screenshot per problem** in audit and project reports (PDF and Word): the saved page screenshot, cropped around the element with the Fix Workbench's rules
  (56 px padding, 480 by 270 minimum) and the same outline (white ring inside a dark-red ring), at most 640 px wide and printed 95 mm wide, about half the text width.
- **Limits:** one picture per problem (the first example that can be shown) and at most 60 per report, so a report stays a sensible size.
- **No picture when it cannot be shown:** the element is hidden, off to the side, below the saved top of the page, or the image is damaged. The report omits it; nothing fails.
- **Never the only information:** the element's HTML and the page address are printed beside it. PDF figures have alternative text and a caption; Word pictures have alternative text.
