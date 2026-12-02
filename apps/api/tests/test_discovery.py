"""Page discovery (ADR 0031): the crawler against a local fixture site with a sitemap, links, robots rules, redirects and loops,
plus the pure helpers (addresses, template key, sitemap and CSV parsing)."""

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from a11y_core.settings import get_settings
from a11y_core.site_urls import excluded_by, normalise_url, parse_csv_urls, section_of
from a11y_web_audit.discovery import (
    DiscoveryOptions,
    discover,
    parse_page,
    parse_sitemap,
    template_key,
)

PORTS = (80, 443, 8080, 8443) + tuple(range(1024, 65536))


def page(title, body, head=""):
    return f'<!doctype html><html lang="en"><head><title>{title}</title>{head}</head><body>{body}</body></html>'


def article(title, items=3):
    lis = "".join(f"<li>Item {i}</li>" for i in range(items))
    return page(
        title,
        f'<header><nav><ul><li><a href="/">Home</a></li></ul></nav></header><main><article><h1>{title}</h1><p>Text.</p><ul>{lis}</ul></article></main><footer>f</footer>',
    )


def listing(title):
    return page(
        title,
        '<header><nav><ul><li><a href="/">Home</a></li></ul></nav></header><main><h1>Listing</h1><table><tr><td>x</td></tr></table><form><fieldset><input></fieldset></form></main><footer>f</footer>',
    )


HOME = page(
    "Home",
    """<header><nav><ul><li><a href="/about">About</a></li></ul></nav></header><main><h1>Home</h1>
<a href="/about">about</a> <a href="/about#team">about team</a> <a href="/about?utm_source=x">about tracked</a>
<a href="/blog/1">one</a> <a href="/blog/2">two</a> <a href="/private/secret">secret</a>
<a href="/redirect-old">old</a> <a href="/loop-a">loop</a> <a href="/cycle-1">cycle</a>
<a href="https://other.example.org/x">off site</a> <a href="/file.pdf">pdf</a> <a href="mailto:a@b.c">mail</a>
<a href="/admin/panel">admin</a> <a href="/missing">missing</a> <a href="/products?page=1">p1</a> <a href="/products?page=2">p2</a>
<a href="/products?page=3">p3</a> <a href="/products?page=4">p4</a> <a href="/products?page=5">p5</a> <a href="/data.json">json</a></main><footer>f</footer>""",
)

ROUTES = {
    "/": ("text/html", 200, HOME),
    "/about": ("text/html", 200, listing("About us")),
    "/blog/1": ("text/html", 200, article("Post one", 3)),
    "/blog/2": ("text/html", 200, article("Post two", 9)),  # same template, longer list
    "/sitemap-only": ("text/html", 200, article("Only in the sitemap")),
    "/cycle-1": (
        "text/html",
        200,
        page("Cycle 1", '<main><h1>1</h1><a href="/cycle-2">next</a></main>'),
    ),
    "/cycle-2": (
        "text/html",
        200,
        page("Cycle 2", '<main><h1>2</h1><a href="/cycle-1">back</a><a href="/">home</a></main>'),
    ),
    "/private/secret": ("text/html", 200, page("Secret", "<main>x</main>")),
    "/admin/panel": ("text/html", 200, page("Admin", "<main>x</main>")),
    "/products": ("text/html", 200, listing("Products")),
    "/file.pdf": ("application/pdf", 200, "%PDF"),
}
REDIRECTS = {
    "/redirect-old": "/about",
    "/loop-a": "/loop-b",
    "/loop-b": "/loop-a",
    "/to-other": "https://other.example.org/",
}
SITEMAP_INDEX = '<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><sitemap><loc>{o}/sitemap-pages.xml</loc></sitemap></sitemapindex>'
SITEMAP = '<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>{o}/</loc></url><url><loc>{o}/about</loc></url><url><loc>{o}/sitemap-only</loc></url><url><loc>{o}/blog/1</loc></url><url><loc>{o}/gone</loc></url><url><loc>{o}/to-other</loc></url></urlset>'
ROBOTS = "User-agent: *\nDisallow: /private/\nSitemap: {o}/sitemap-index.xml\n"


class H(BaseHTTPRequestHandler):
    hits: list[str] = []

    def log_message(self, *a):
        pass

    def do_GET(self):  # noqa: N802
        origin = f"http://127.0.0.1:{self.server.server_address[1]}"
        path = self.path
        H.hits.append(path)
        if path == "/robots.txt":
            return self.send(200, "text/plain", ROBOTS.format(o=origin))
        if path == "/sitemap-index.xml":
            return self.send(200, "application/xml", SITEMAP_INDEX.format(o=origin))
        if path == "/sitemap-pages.xml":
            return self.send(200, "application/xml", SITEMAP.format(o=origin))
        key = path.split("?")[0]
        if key in REDIRECTS:
            self.send_response(301)
            loc = REDIRECTS[key]
            self.send_header("Location", loc if loc.startswith("http") else loc)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return None
        if key in ROUTES:
            ctype, code, body = ROUTES[key]
            return self.send(code, ctype, body)
        return self.send(404, "text/html", page("Not found", "<main>404</main>"))

    def send(self, code, ctype, body):
        b = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)


@pytest.fixture(scope="module")
def site():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.fixture(autouse=True)
def dev(monkeypatch):
    monkeypatch.setattr(get_settings(), "scan_dev_allow_hosts", "127.0.0.1")
    H.hits.clear()


def opts(**kw):
    base = dict(max_pages=100, max_depth=3, politeness_delay_ms=0, ports=PORTS, request_timeout_s=5)
    base.update(kw)
    return DiscoveryOptions(**base)


async def run(site, **kw):
    res = await discover(site + "/", opts(**kw))
    return res, {p.url.removeprefix(site): p for p in res.pages}


# --- the crawl ---------------------------------------------------------------------------------------------------------------
async def test_finds_pages_from_the_sitemap_and_from_links(site):
    res, pages = await run(site)
    assert pages["/"].http_status == 200 and pages["/"].title == "Home" and pages["/"].depth == 0
    assert pages["/about"].title == "About us" and pages["/about"].section == "about"
    assert pages["/blog/2"].depth == 1 and pages["/blog/2"].section == "blog"
    assert pages["/sitemap-only"].source == "sitemap"  # only the sitemap lists it
    assert pages["/blog/1"].source in ("link", "sitemap")
    assert res.sitemaps_read == 2  # the index and the file it points to
    assert pages["/cycle-1"].title == "Cycle 1" and pages["/cycle-2"].title == "Cycle 2"
    assert not res.capped


async def test_one_spelling_per_address_and_no_assets_or_other_sites(site):
    res, pages = await run(site)
    urls = [p.url for p in res.pages]
    assert len(urls) == len(set(urls))
    assert "/about#team" not in pages and not any(
        "utm_" in u for u in urls
    )  # fragment and tracking parameter fold into /about
    assert not any(u.endswith(".pdf") or u.endswith(".json") for u in urls)
    assert not any("other.example.org" in u and "redirect" not in u for u in urls)
    assert not any(u.startswith("mailto") for u in urls)


async def test_robots_txt_is_honoured_and_nothing_disallowed_is_fetched(site):
    res, pages = await run(site)
    assert (
        pages["/private/secret"].error_code == "robots"
        and pages["/private/secret"].http_status is None
    )
    assert "/private/secret" not in H.hits
    assert res.robots_blocked == 1
    _, again = await run(site, respect_robots=False)
    assert again["/private/secret"].http_status == 200


async def test_redirects_loops_and_missing_pages_are_recorded_not_followed_forever(site):
    res, pages = await run(site)
    old = pages["/redirect-old"]
    assert old.http_status == 301 and old.redirect_to == site + "/about" and old.error_code is None
    assert [p.url for p in res.pages].count(
        site + "/about"
    ) == 1  # the end of a redirect is one row, however it was reached
    loop = pages["/loop-a"]
    assert loop.error_code == "redirect_loop"
    assert (
        pages["/to-other"].error_code == "redirect_external"
        and pages["/to-other"].redirect_to == "https://other.example.org/"
    )
    assert pages["/missing"].http_status == 404 and pages["/missing"].error_code == "http_404"
    assert pages["/gone"].http_status == 404  # listed in the sitemap but not there
    assert H.hits.count("/loop-a") <= 2 and H.hits.count("/cycle-1") == 1


async def test_exclude_patterns_keep_pages_out_and_are_not_fetched(site):
    res, pages = await run(site, exclude=["/admin/*", "/products*"])
    assert "/admin/panel" not in pages and not any(p.startswith("/products") for p in pages)
    assert "/admin/panel" not in H.hits
    assert res.excluded_skipped >= 2


async def test_query_variants_are_limited_so_a_calendar_cannot_run_forever(site):
    _, pages = await run(site)
    assert len([p for p in pages if p.startswith("/products?")]) == 3


async def test_depth_and_page_cap_stop_the_crawl_and_say_so(site):
    res, pages = await run(site, max_depth=0)
    assert (
        "/sitemap-only" in pages and "/cycle-1" not in pages
    )  # sitemap pages are fetched, but no links are followed from the start page
    assert pages["/"].depth == 0
    capped, _ = await run(site, max_pages=4)
    assert len(capped.pages) == 4 and capped.capped


async def test_pages_added_by_hand_are_fetched_first_and_keep_their_source(site):
    res, pages = await run(
        site, seeds=[(site + "/blog/2", "manual"), (site + "/elsewhere-404", "csv")], max_depth=0
    )
    assert pages["/blog/2"].source == "manual" and pages["/blog/2"].title == "Post two"
    assert pages["/elsewhere-404"].source == "csv" and pages["/elsewhere-404"].http_status == 404


async def test_pages_of_a_template_share_a_key_and_other_layouts_do_not(site):
    _, pages = await run(site)
    assert (
        pages["/blog/1"].template_key == pages["/blog/2"].template_key
    )  # different text, longer list
    assert pages["/blog/1"].template_key == pages["/sitemap-only"].template_key
    assert pages["/about"].template_key != pages["/blog/1"].template_key
    assert pages["/about"].template_key == pages["/products?page=1"].template_key


async def test_requests_respect_the_politeness_delay(site):
    import time

    t = time.monotonic()
    await discover(site + "/cycle-1", opts(politeness_delay_ms=120, max_depth=1, max_pages=3))
    assert time.monotonic() - t >= 0.12 * 3  # robots, sitemap and pages all wait their turn


async def test_a_site_we_cannot_reach_gives_error_rows_not_an_exception():
    res = await discover("http://127.0.0.1:9/", opts(request_timeout_s=2))
    assert res.pages and res.pages[0].error_code in ("unreachable", "timeout", "blocked")


# --- helpers -----------------------------------------------------------------------------------------------------------------
def test_normalise_url():
    n = normalise_url
    assert (
        n("HTTPS://Example.COM:443/a/?b=2&a=1&utm_source=x#frag")
        == "https://example.com/a/?a=1&b=2"
    )
    assert n("http://example.com") == "http://example.com/"
    assert n("/x", "https://example.com/dir/") == "https://example.com/x"
    assert n("http://example.com:8080/x") == "http://example.com:8080/x"
    assert (
        n("mailto:a@b.c") is None
        and n("javascript:alert(1)") is None
        and n("https://u:p@example.com/") is None
    )


def test_section_and_exclusion_helpers():
    assert section_of("https://e.com/") == "" and section_of("https://e.com/index.html") == ""
    assert (
        section_of("https://e.com/blog/post") == "blog"
        and section_of("https://e.com/about.html") == "about"
    )
    assert excluded_by("https://e.com/admin/x?y=1", ["/admin/*"]) and not excluded_by(
        "https://e.com/blog", ["/admin/*"]
    )
    assert excluded_by("https://e.com/a?print=1", ["*?print=1"])


def test_template_key_ignores_text_and_list_length_but_not_layout():
    a = template_key(parse_page(article("A", 2)).paths)
    assert a == template_key(parse_page(article("Different title", 20)).paths)
    assert a != template_key(parse_page(listing("A")).paths)
    assert template_key(parse_page("<p>no structure</p>").paths) == "flat"


def test_sitemaps_parse_without_expanding_anything():
    pages, children = parse_sitemap(
        "<urlset><url><loc> https://e.com/a?x=1&amp;y=2 </loc></url><url><loc><![CDATA[https://e.com/b]]></loc></url></urlset>"
    )
    assert pages == ["https://e.com/a?x=1&y=2", "https://e.com/b"] and children == []
    pages, children = parse_sitemap(
        "<sitemapindex><sitemap><loc>https://e.com/s1.xml</loc></sitemap></sitemapindex>"
    )
    assert pages == [] and children == ["https://e.com/s1.xml"]
    evil = '<!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;">]><urlset><url><loc>&lol2;</loc></url></urlset>'
    assert parse_sitemap(evil)[0] == ["&lol2;"]


def test_csv_addresses():
    assert parse_csv_urls("url,note\nhttps://e.com/a,x\nhttps://e.com/b,y\n") == [
        "https://e.com/a",
        "https://e.com/b",
    ]
    assert parse_csv_urls("https://e.com/a\nhttps://e.com/b\n") == [
        "https://e.com/a",
        "https://e.com/b",
    ]
    assert parse_csv_urls("note,Address\nx,https://e.com/a\n") == ["https://e.com/a"]
    assert parse_csv_urls("") == []
