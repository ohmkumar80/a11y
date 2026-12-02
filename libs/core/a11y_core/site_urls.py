"""Plain-text helpers for site addresses, shared by the API and the discovery worker (ADR 0031): no network, no browser."""

from __future__ import annotations

import csv
import fnmatch
import io
import re
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

ASSET_EXTENSIONS = (
    ".pdf", ".zip", ".gz", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico", ".mp4", ".mp3", ".webm",
    ".css", ".js", ".json", ".xml", ".txt", ".docx", ".xlsx", ".pptx", ".doc", ".xls", ".ppt", ".woff", ".woff2",
    ".ttf", ".eot", ".rss", ".atom",
)  # fmt: skip
TRACKING = re.compile(r"^(utm_.*|gclid|fbclid|msclkid|mc_cid|mc_eid|_ga|yclid|igshid)$", re.I)


# --- addresses ---------------------------------------------------------------------------------------------------------------
def normalise_url(url: str, base: str | None = None) -> str | None:
    """One spelling per address: lower-case scheme and host, no fragment, no default port, no tracking parameters, sorted
    query, "/" for an empty path. None for anything that is not a plain http(s) address."""
    try:
        u = urljoin(base, url.strip()) if base else url.strip()
        p = urlsplit(u)
        host = (p.hostname or "").rstrip(".").lower()
        port = p.port
    except ValueError:
        return None
    if p.scheme.lower() not in ("http", "https") or not host or p.username or p.password:
        return None
    scheme = p.scheme.lower()
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        host = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
    elif ":" in host:
        host = f"[{host}]"
    query = urlencode(
        sorted(
            (k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not TRACKING.match(k)
        )
    )
    return urlunsplit((scheme, host, p.path or "/", query, ""))


def site_key(url: str) -> str:
    """Host without ``www.``: the site a page belongs to (a bare and a www address are the same site)."""
    host = (urlsplit(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def same_site(url: str, start: str) -> bool:
    a, b = urlsplit(url), urlsplit(start)
    return a.scheme in ("http", "https") and site_key(url) == site_key(start) and a.port == b.port


def section_of(url: str) -> str:
    """The first path segment (``/blog/post`` -> ``blog``). A file at the root counts without its extension, and the home page has no section."""
    segs = [x for x in urlsplit(url).path.split("/") if x]
    if not segs:
        return ""
    first = segs[0].split(".")[0] if len(segs) == 1 else segs[0]
    return "" if first.lower() in ("index", "default", "home") and len(segs) == 1 else first[:120]


def is_asset(url: str) -> bool:
    return urlsplit(url).path.lower().endswith(ASSET_EXTENSIONS)


def excluded_by(url: str, patterns: list[str]) -> bool:
    """Patterns are shell-style globs matched against the path plus query, for example ``/admin/*`` or ``*?print=1``."""
    p = urlsplit(url)
    target = p.path + (f"?{p.query}" if p.query else "")
    return any(
        fnmatch.fnmatchcase(target, pat) or fnmatch.fnmatchcase(p.path, pat) for pat in patterns
    )


# --- lists of addresses -------------------------------------------------------------------------------------------------------
def parse_csv_urls(text: str, limit: int = 5000) -> list[str]:
    """Addresses from a CSV or plain list: the column called url/address/page/link if there is a header, otherwise the first column."""
    rows = [r for r in csv.reader(io.StringIO(text)) if r and any(c.strip() for c in r)]
    if not rows:
        return []
    col = 0
    header = [c.strip().lower() for c in rows[0]]
    if not rows[0][0].strip().lower().startswith(("http://", "https://")):
        named = [
            i
            for i, h in enumerate(header)
            if h in ("url", "address", "page", "link", "web address", "href")
        ]
        col = named[0] if named else 0
        rows = rows[1:]
    out = []
    for r in rows[:limit]:
        if col < len(r) and r[col].strip():
            out.append(r[col].strip())
    return out
