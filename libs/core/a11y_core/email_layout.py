"""The one layout every email uses (PROJECT_PLAN 3.14, "shared blocks"): built and accessibility-tested once, so a brand change
is made here and nowhere else. ``notify.render_event`` calls it for all email events, the admin preview and the test send.

Design rules, and why:
* Real text and real semantic elements (``header``, ``main``, ``h1``, ``p``, ``footer``), a language, and no images. The spacing and
  backgrounds are on plain ``div`` wrappers AROUND those elements, never on them: some mail clients ignore the styles on ``main``
  and friends, and the padding would vanish (seen in a real inbox): many mail
  clients block images by default and a screen reader gets nothing from one. The name "a11y" is text.
* No layout tables. Every client that matters renders a single centred column from ``div``s with ``max-width``; Outlook for
  Windows ignores ``max-width`` and shows the column full width, which still reads well.
* All styles are inline (clients drop ``<style>``), plus one small ``<style>`` for dark mode in clients that honour it; the inline
  colours are the light theme, so a client that drops the style block still shows a complete, legible email.
* The action is a link styled as a button (at least 44 px tall) AND its address is printed under it, so it works when styles or
  links are stripped. Link text says where it goes.
* Colours are the product's (warm paper, ink, orange): ink #16130e on white 18:1, button text #fffaf2 on #b93c0c 5.6:1,
  muted #58524a on #f1ede3 6.0:1; dark mode #f4efe3 on #1d1a14 14:1 and #16130e on #ff9d6b 8.4:1."""

from __future__ import annotations

import re
from html import escape

POWERED_BY = "9th Direction Technology Solutions Private Limited"
POWERED_BY_URL = "https://www.9th-direction.com"
PRODUCT = "a11y"

INK, PAPER, MUTED, ACCENT, ACCENT_FG, SOFT = (
    "#16130e",
    "#f1ede3",
    "#58524a",
    "#b93c0c",
    "#fffaf2",
    "#f7f3ea",
)

_DARK = """
@media (prefers-color-scheme: dark) {
  .bg { background: #13110d !important; }
  .card { background: #1d1a14 !important; border-color: #f4efe3 !important; }
  .ink { color: #f4efe3 !important; }
  .muted { color: #b9b1a0 !important; }
  .band { background: #0b0a07 !important; }
  .foot { background: #13110d !important; border-color: #6c6558 !important; }
  .btn { background: #ff9d6b !important; color: #16130e !important; border-color: #f4efe3 !important; }
  a.link { color: #ff9d6b !important; }
}"""


def _paragraphs(text: str, style: str, cls: str = "ink") -> str:
    """Blank lines separate paragraphs; a single line break stays a line break. The text is escaped here."""
    parts = [p.strip() for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]
    return "\n".join(
        f'<p class="{cls}" style="{style}">{escape(p).replace(chr(10), "<br>")}</p>' for p in parts
    )


def _preheader(text: str) -> str:
    """The first sentence, shown by inboxes beside the subject. Hidden in the message itself."""
    first = re.split(r"(?<=[.!?])\s", " ".join(text.split()), maxsplit=1)[0]
    return first[:110]


def render_html(
    *, title: str, intro: str, action_label: str, url: str | None, outro: str, web_base: str
) -> str:
    base = web_base.rstrip("/")
    p = "margin:0 0 16px;font-size:16px;line-height:1.55;color:" + INK
    action = ""
    if url:
        action = f"""<p style="margin:24px 0 8px">
<a class="btn" href="{escape(url)}" style="display:inline-block;min-height:20px;padding:12px 24px;background:{ACCENT};color:{ACCENT_FG};border:2px solid {INK};font-size:17px;font-weight:bold;line-height:1.3;text-decoration:none">{escape(action_label)}</a>
</p>
<p class="muted" style="margin:0 0 20px;font-size:14px;line-height:1.5;color:{MUTED}">If the button does not work, copy this address into your browser:<br><span style="word-break:break-all">{escape(url)}</span></p>"""
    link = f"color:{ACCENT};font-weight:bold;text-decoration:underline"
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark"><meta name="supported-color-schemes" content="light dark">
<title>{escape(title)}</title>
<style>{_DARK}</style></head>
<body class="bg" style="margin:0;padding:0;background:{PAPER};color:{INK};font-family:Arial,Helvetica,sans-serif">
<div style="display:none;max-height:0;overflow:hidden;opacity:0;color:transparent">{escape(_preheader(intro))}</div>
<div class="bg" style="padding:24px 12px;background:{PAPER}">
<div class="card" style="max-width:600px;margin:0 auto;background:#ffffff;border:2px solid {INK}">
<div class="band" style="padding:16px 28px;background:{INK};border-bottom:4px solid {ACCENT}">
<header>
<p style="margin:0;font-size:22px;font-weight:bold;line-height:1.2;letter-spacing:.5px;color:#fbf9f3">{PRODUCT}</p>
</header>
</div>
<div style="padding:28px 28px 12px">
<main>
<h1 class="ink" style="margin:0 0 16px;font-size:26px;line-height:1.25;color:{INK}">{escape(title)}</h1>
{_paragraphs(intro, p)}
{action}{_paragraphs(outro, p)}
</main>
</div>
<div class="foot" style="padding:18px 28px;background:{SOFT};border-top:1px solid #6c6558;font-size:14px;line-height:1.6;color:{MUTED}">
<footer>
<p class="muted" style="margin:0 0 8px;color:{MUTED}">You received this email from {PRODUCT} because of activity on your account or organisation.</p>
<p class="muted" style="margin:0 0 8px;color:{MUTED}"><a class="link" href="{escape(base)}/accessibility" style="{link}">Accessibility statement</a> &nbsp;|&nbsp; <a class="link" href="{escape(base)}/help" style="{link}">Help and contact</a></p>
<p class="muted" style="margin:0;color:{MUTED}">Powered by <a class="link" href="{POWERED_BY_URL}" style="{link}">{POWERED_BY}</a></p>
</footer>
</div>
</div>
</div>
</body></html>"""


def render_text(
    *, title: str, intro: str, action_label: str, url: str | None, outro: str, web_base: str
) -> str:
    base = web_base.rstrip("/")
    parts = [title, intro.strip()]
    if url:
        parts.append(f"{action_label}: {url}")
    if outro.strip():
        parts.append(outro.strip())
    parts.append(
        f"--\nYou received this email from {PRODUCT} because of activity on your account or organisation.\n"
        f"Accessibility statement: {base}/accessibility\nHelp and contact: {base}/help\n"
        f"Powered by {POWERED_BY} ({POWERED_BY_URL})"
    )
    return "\n\n".join(parts) + "\n"
