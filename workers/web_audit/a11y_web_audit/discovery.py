"""Page discovery (ADR 0031): find a site's pages without running any accessibility engine.

A plain HTTP crawl. It reads robots.txt and the sitemaps, then follows same-site links breadth-first. Every request goes through the
egress proxy the scanner uses (ADR 0007), so each hop, redirects included, is checked against the public-address and port rules.
Nothing here touches the database: ``discover`` returns what it found and the task persists it.
"""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import io
import logging
import re
import time
from collections import deque
from dataclasses import dataclass, field
from html import unescape
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urljoin, urlsplit

import httpx
from a11y_core.site_urls import (
    excluded_by,
    is_asset,
    normalise_url,
    parse_csv_urls,  # noqa: F401  (re-exported for callers)
    same_site,
    section_of,
)
from a11y_core.ssrf import dev_allow_hosts

from .egress import EgressProxy
from .scanner import USER_AGENT, _robots

log = logging.getLogger(__name__)

MAX_REDIRECTS = 5
MAX_QUERY_VARIANTS = 3
CONCURRENCY = 4


# --- HTML --------------------------------------------------------------------------------------------------------------------
# Elements that give a page its layout. No text, no attributes, no counts go into the template key: the same template with
# different text or a longer list must give the same key.
STRUCTURE = frozenset(
    "header nav main aside footer section article form table ul ol dl figure h1 h2 h3 h4 h5 h6 iframe video audio dialog "
    "details blockquote pre fieldset search".split()
)
MAX_PATH_DEPTH = 8


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self._in_title = False
        self.links: list[str] = []
        self.canonical: str | None = None
        self.base: str | None = None
        self._stack: list[str] = []
        self.paths: set[str] = set()

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "title":
            self._in_title = True
        elif tag == "a" and a.get("href"):
            self.links.append(a["href"])
        elif tag == "base" and a.get("href") and self.base is None:
            self.base = a["href"]
        elif tag == "link" and "canonical" in a.get("rel", "").lower().split() and a.get("href"):
            self.canonical = a["href"]
        if tag in STRUCTURE:
            self._stack.append(tag)
            if len(self._stack) <= MAX_PATH_DEPTH:
                self.paths.add("/".join(self._stack))

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag in STRUCTURE and tag in self._stack:
            while self._stack and self._stack.pop() != tag:
                pass

    def handle_data(self, data):
        if self._in_title and len(self.title) < 300:
            self.title += data


def template_key(paths: set[str]) -> str:
    """Structural fingerprint: a short hash of the set of structural element paths (ADR 0031)."""
    if not paths:
        return "flat"
    return hashlib.sha1("\n".join(sorted(paths)).encode(), usedforsecurity=False).hexdigest()[:12]


def parse_page(html: str) -> _Page:
    p = _Page()
    try:
        p.feed(html)
        p.close()
    except Exception:  # noqa: BLE001 - broken markup must never stop a crawl; keep what was read
        log.debug("html parse stopped early")
    p.title = " ".join(unescape(p.title).split())[:300]
    return p


# --- sitemaps ----------------------------------------------------------------------------------------------------------------
LOC = re.compile(
    r"<(?:\w+:)?loc>\s*(?:<!\[CDATA\[)?\s*(.*?)\s*(?:\]\]>)?\s*</(?:\w+:)?loc>", re.I | re.S
)
MAX_SITEMAP_BYTES = 10 * 1024 * 1024


def parse_sitemap(text: str) -> tuple[list[str], list[str]]:
    """(page addresses, child sitemap addresses). Plain text matching of ``<loc>``: no XML entity expansion can happen."""
    is_index = re.search(r"<(?:\w+:)?sitemapindex", text, re.I) is not None
    locs = [unescape(m.group(1)) for m in LOC.finditer(text)]
    return ([], locs) if is_index else (locs, [])


# --- results -----------------------------------------------------------------------------------------------------------------
@dataclass
class FoundPage:
    url: str
    source: str  # sitemap | link | manual | csv
    depth: int | None = None
    http_status: int | None = None
    error_code: str | None = None
    error_detail: str | None = None
    redirect_to: str | None = None
    canonical_url: str | None = None
    title: str | None = None
    section: str = ""
    template_key: str | None = None


@dataclass
class DiscoveryOptions:
    max_pages: int = 100
    max_depth: int = 3
    exclude: list[str] = field(default_factory=list)
    politeness_delay_ms: int = 250
    respect_robots: bool = True
    request_timeout_s: int = 15
    max_page_bytes: int = 2 * 1024 * 1024
    max_sitemaps: int = 20
    ports: tuple[int, ...] = (80, 443, 8080, 8443)
    seeds: list[tuple[str, str]] = field(
        default_factory=list
    )  # (address, "manual" | "csv"): fetched first, never "removed"


@dataclass
class DiscoveryResult:
    pages: list[FoundPage]
    capped: bool = False  # stopped because the page cap was reached with addresses still waiting
    sitemap_pages: int = 0
    sitemaps_read: int = 0
    robots_blocked: int = 0
    excluded_skipped: int = 0


class _Pacer:
    """Requests start no faster than one per politeness delay, however many run at once."""

    def __init__(self, delay_s: float) -> None:
        self.delay, self._next, self._lock = delay_s, 0.0, asyncio.Lock()

    async def wait(self) -> None:
        async with self._lock:
            now = time.monotonic()
            wait = self._next - now
            self._next = max(now, self._next) + self.delay
        if wait > 0:
            await asyncio.sleep(wait)


async def _read(client: httpx.AsyncClient, url: str, limit: int) -> tuple[httpx.Response, bytes]:
    async with client.stream("GET", url) as r:
        buf = bytearray()
        async for chunk in r.aiter_bytes():
            buf += chunk
            if len(buf) >= limit:
                break
        return r, bytes(buf[:limit])


@dataclass
class _Fetched:
    rows: list[FoundPage]
    links: list[str]
    parsed: _Page | None = None


async def _fetch(
    client, pacer, url: str, source: str, depth: int | None, opts: DiscoveryOptions, start: str
) -> _Fetched:
    """Fetch one address, following same-site redirects by hand. One row for the address asked for and, after a redirect, one for where it
    ended. Never raises: a problem is a code on the row."""
    row = FoundPage(url=url, source=source, depth=depth, section=section_of(url))
    chain = [url]
    cur = url
    try:
        for _hop in range(MAX_REDIRECTS + 1):
            await pacer.wait()
            resp, body = await _read(client, cur, opts.max_page_bytes)
            if resp.headers.get("x-a11y-blocked"):
                row.error_code, row.error_detail = (
                    "blocked",
                    "That address cannot be visited (it is not a public address).",
                )
                return _Fetched([row], [])
            if resp.status_code in (301, 302, 303, 307, 308) and resp.headers.get("location"):
                nxt = normalise_url(resp.headers["location"], cur)
                if row.http_status is None:
                    row.http_status = resp.status_code
                if nxt is None:
                    row.error_code, row.error_detail = (
                        "bad_redirect",
                        "The page redirects to an address that is not a web page.",
                    )
                    return _Fetched([row], [])
                if nxt in chain:
                    row.error_code, row.error_detail = (
                        "redirect_loop",
                        "The page redirects in a circle.",
                    )
                    row.redirect_to = nxt
                    return _Fetched([row], [])
                if not same_site(nxt, start):
                    row.error_code, row.error_detail = (
                        "redirect_external",
                        "The page redirects to another site.",
                    )
                    row.redirect_to = nxt
                    return _Fetched([row], [])
                chain.append(nxt)
                cur = nxt
                continue
            break
        else:
            row.error_code, row.error_detail = (
                "too_many_redirects",
                f"The page redirects more than {MAX_REDIRECTS} times.",
            )
            row.redirect_to = cur
            return _Fetched([row], [])
        final = FoundPage(url=cur, source=source, depth=depth, section=section_of(cur))
        target = final if cur != url else row
        target.http_status = resp.status_code
        ctype = resp.headers.get("content-type", "").lower()
        if resp.status_code >= 400:
            target.error_code, target.error_detail = (
                f"http_{resp.status_code}",
                f"The site answered with HTTP {resp.status_code}.",
            )
        elif ctype and "html" not in ctype:
            target.error_code, target.error_detail = (
                "not_html",
                "That address is not a web page (it is not HTML).",
            )
        parsed = None
        if not target.error_code:
            enc = resp.charset_encoding or "utf-8"
            parsed = parse_page(body.decode(enc, "replace"))
            target.title = parsed.title or None
            target.template_key = template_key(parsed.paths)
            if parsed.canonical:
                c = normalise_url(parsed.canonical, cur)
                target.canonical_url = c if c and c != cur else None
        if cur != url:
            row.redirect_to = cur
            return _Fetched([row, final], _links(parsed, cur), parsed)
        return _Fetched([row], _links(parsed, cur), parsed)
    except httpx.TimeoutException:
        row.error_code, row.error_detail = "timeout", "The page took too long to answer."
    except httpx.HTTPError:
        row.error_code, row.error_detail = "unreachable", "We could not connect to that address."
    return _Fetched([row], [])


def _links(parsed: _Page | None, page_url: str) -> list[str]:
    if parsed is None:
        return []
    base = urljoin(page_url, parsed.base) if parsed.base else page_url
    out = []
    for href in parsed.links:
        n = normalise_url(href, base)
        if n:
            out.append(n)
    return out


async def _sitemap_urls(
    client, pacer, start: str, robots, opts: DiscoveryOptions
) -> tuple[list[str], int]:
    """Addresses from robots.txt ``Sitemap:`` lines (or /sitemap.xml) and the sitemaps they point to."""
    origin = f"{urlsplit(start).scheme}://{urlsplit(start).netloc}"
    todo = deque((robots.site_maps() or []) if robots else [])
    if not todo:
        todo.append(f"{origin}/sitemap.xml")
    seen, urls, read = set(), [], 0
    while todo and read < opts.max_sitemaps:
        sm = normalise_url(todo.popleft())
        if not sm or sm in seen or not same_site(sm, start):
            continue
        seen.add(sm)
        try:
            await pacer.wait()
            r, body = await _read(client, sm, MAX_SITEMAP_BYTES)
        except httpx.HTTPError:
            continue
        if r.status_code != 200:
            continue
        read += 1
        if sm.endswith(".gz") or body[:2] == b"\x1f\x8b":
            try:
                body = gzip.GzipFile(fileobj=io.BytesIO(body)).read(MAX_SITEMAP_BYTES)
            except OSError:
                continue
        pages, children = parse_sitemap(body.decode("utf-8", "replace"))
        urls += pages
        todo.extend(children)
    return urls, read


async def discover(start_url: str, opts: DiscoveryOptions, on_batch=None) -> DiscoveryResult:
    """Find pages from ``start_url``. ``on_batch(rows)`` is awaited with each batch of newly recorded rows (persist and heartbeat there)."""
    start = normalise_url(start_url)
    if start is None:
        raise ValueError("start_url must be an http or https address")
    origin = f"{urlsplit(start).scheme}://{urlsplit(start).netloc}"
    robots = await _robots(origin, opts.ports)
    check_robots = opts.respect_robots and robots is not None
    result = DiscoveryResult(pages=[])
    pacer = _Pacer(opts.politeness_delay_ms / 1000)
    recorded: set[str] = set()
    queued: set[str] = set()
    queue: deque[tuple[str, str, int | None]] = deque()
    variants: dict[tuple[str, tuple[str, ...]], int] = {}
    pending: list[FoundPage] = []

    def want(url: str) -> bool:
        if (
            not url
            or url in queued
            or url in recorded
            or not same_site(url, start)
            or is_asset(url)
        ):
            return False
        if excluded_by(url, opts.exclude):
            result.excluded_skipped += 1
            return False
        p = urlsplit(url)
        if p.query:
            key = (p.path, tuple(sorted(k for k, _ in parse_qsl(p.query, keep_blank_values=True))))
            variants[key] = variants.get(key, 0) + 1
            if variants[key] > MAX_QUERY_VARIANTS:
                return False
        return True

    def enqueue(url: str, source: str, depth: int | None) -> None:
        if want(url):
            queued.add(url)
            queue.append((url, source, depth))

    def record(page: FoundPage) -> None:
        recorded.add(page.url)
        result.pages.append(page)
        pending.append(page)

    async def flush() -> None:
        if pending and on_batch:
            batch = list(pending)
            pending.clear()
            await on_batch(batch)
        else:
            pending.clear()

    for seed, kind in opts.seeds:
        n = normalise_url(seed)
        if n and same_site(n, start):
            queued.add(n)
            queue.append((n, kind, None))
    enqueue(start, "link", 0)

    limits = httpx.Limits(max_connections=CONCURRENCY * 2)
    proxy = EgressProxy(ports=opts.ports, allow_hosts=dev_allow_hosts())
    proxy_port = await proxy.start()
    try:
        async with httpx.AsyncClient(
            proxy=f"http://127.0.0.1:{proxy_port}",
            follow_redirects=False,
            timeout=opts.request_timeout_s,
            headers={
                "user-agent": USER_AGENT,
                "accept": "text/html,application/xhtml+xml,application/xml;q=0.8,*/*;q=0.5",
            },
            limits=limits,
        ) as client:
            sm_urls, result.sitemaps_read = await _sitemap_urls(client, pacer, start, robots, opts)
            for u in sm_urls:
                n = normalise_url(u)
                if n:
                    enqueue(n, "sitemap", None)
            result.sitemap_pages = len([1 for _, s, _d in queue if s == "sitemap"])

            sem = asyncio.Semaphore(CONCURRENCY)
            last_flush = [time.monotonic()]

            async def work(url: str, source: str, depth: int | None) -> _Fetched | FoundPage:
                if check_robots and url != start and not robots.can_fetch(USER_AGENT, url):
                    result.robots_blocked += 1
                    return FoundPage(
                        url=url, source=source, depth=depth, section=section_of(url), error_code="robots",
                        error_detail="Skipped: the site's robots.txt asks visitors like us not to open this page.",
                    )  # fmt: skip
                async with sem:
                    return await _fetch(client, pacer, url, source, depth, opts, start)

            while queue:
                room = opts.max_pages - len(result.pages)
                if room <= 0:
                    result.capped = True
                    break
                batch = [queue.popleft() for _ in range(min(len(queue), CONCURRENCY, room))]
                done = await asyncio.gather(*(work(*b) for b in batch))
                for (_url, _source, depth), out in zip(batch, done, strict=True):
                    rows = [out] if isinstance(out, FoundPage) else out.rows
                    for row in rows:
                        if row.url in recorded:
                            continue  # the end of a redirect that we already recorded
                        if len(result.pages) < opts.max_pages:
                            record(row)
                        else:
                            result.capped = True
                    if isinstance(out, _Fetched) and out.parsed is not None:
                        last = rows[-1]
                        # depth of a page reached by a redirect is the depth of the address that redirected
                        d = depth if depth is not None else 1
                        if last.error_code is None and d < opts.max_depth:
                            for link in out.links:
                                enqueue(link, "link", d + 1)
                if len(pending) >= 20 or time.monotonic() - last_flush[0] > 20:
                    await flush()
                    last_flush[0] = time.monotonic()
            await flush()
    finally:
        await proxy.stop()
    return result
