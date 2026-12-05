"""A short, safe summary of an audit's screen reader results (ADR 0037), for places that only need the numbers: a shared link, a project's
overview and its list of audits.

It counts the same way the report does (``sr_verify.outcome``; the same suspect on several pages is one place) and it carries nothing
that came from the page itself: no spoken text, no element names, no AI reasons, no notes, no pictures. A page can hold private text when
it is behind a sign-in, and these summaries are shown to people who have no access to the audit's own results.
"""

from __future__ import annotations

from collections import defaultdict

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from .sr_verify import TITLES, group_key, outcome

LABEL = "automated screen reader simulation"
MAX_URLS = 5
RANK = {"critical": 0, "serious": 1, "moderate": 2, "minor": 3}


async def load(db: AsyncSession, scan_id, *, with_problems: bool = False) -> dict | None:
    """The summary of one audit, or None when it has no screen reader reading at all (it ran without one)."""
    return (await load_many(db, [scan_id], with_problems=with_problems)).get(scan_id)


async def load_many(
    db: AsyncSession, scan_ids: list, *, with_problems: bool = False
) -> dict[object, dict]:
    """The summary of each audit that has a reading, in two queries however many audits are asked for. An audit with no reading is absent
    from the answer: the caller then shows nothing for it.

    ``counts`` are in places (the same suspect on many pages is one place): ``problems`` are confirmed (the AI was confident or a person
    confirmed), ``to_review`` wait for a person, ``dismissed`` were settled as not a problem. ``problems_by_kind`` is only filled when
    ``with_problems`` is set, and holds confirmed problems only."""
    if not scan_ids:
        return {}
    ids = list(scan_ids)
    cov = (
        await db.execute(
            text(
                "SELECT scan_id, status, truncated, count(*) AS n FROM page_readings "
                "WHERE scan_id = ANY(CAST(:ids AS uuid[])) GROUP BY scan_id, status, truncated"
            ),
            {"ids": ids},
        )
    ).all()
    if not cov:
        return {}
    rows = (
        await db.execute(
            text(
                "SELECT r.scan_id, a.type, a.severity, a.sc, a.xpath, a.message, a.spoken, a.shown, a.ai_status, a.ai_verdict, "
                "a.ai_confidence, a.review_status, pg.url FROM reading_anomalies a JOIN page_readings r ON r.id = a.reading_id "
                "JOIN scan_pages pg ON pg.id = a.page_id WHERE r.scan_id = ANY(CAST(:ids AS uuid[]))"
            ),
            {"ids": ids},
        )
    ).all()
    coverage: dict = defaultdict(list)
    for c in cov:
        coverage[c.scan_id].append(c)
    anomalies: dict = defaultdict(list)
    for r in rows:
        anomalies[r.scan_id].append(r)
    return {s: _summarise(c, anomalies.get(s, []), with_problems) for s, c in coverage.items()}


def _summarise(cov: list, rows: list, with_problems: bool) -> dict:
    places: dict[tuple[str, str], tuple[str, object, set[str]]] = {}
    for r in rows:
        o = outcome(r.ai_status, r.ai_verdict, r.ai_confidence, r.review_status)
        key = (group_key(r), o)  # as in the report: one place per suspect and outcome
        had = places.get(key)
        if had is None:
            places[key] = (o, r, {r.url})
        else:
            had[2].add(r.url)
    counts = {"problems": 0, "to_review": 0, "dismissed": 0}
    kinds: dict[str, dict] = {}
    for o, r, urls in places.values():
        if o == "finding":
            counts["problems"] += 1
        elif o == "dismissed":
            counts["dismissed"] += 1
        else:
            counts["to_review"] += 1
        if o != "finding" or not with_problems:
            continue
        k = kinds.setdefault(
            r.type,
            {
                "type": r.type,
                "title": TITLES.get(r.type, r.type),
                "severity": r.severity,
                "sc": set(),
                "places": 0,
                "urls": set(),
            },
        )
        if RANK.get(r.severity, 9) < RANK.get(k["severity"], 9):
            k["severity"] = r.severity
        k["sc"].update(r.sc or [])
        k["places"] += 1
        k["urls"].update(urls)
    out = {
        "label": LABEL,
        "pages_read": sum(c.n for c in cov if c.status == "OK"),
        "pages_failed": sum(c.n for c in cov if c.status != "OK"),
        "pages_cut_short": sum(c.n for c in cov if c.status == "OK" and c.truncated),
        "counts": counts,
    }
    if with_problems:
        out["problems_by_kind"] = [
            {
                "type": k["type"],
                "title": k["title"],
                "severity": k["severity"],
                "sc": sorted(k["sc"], key=lambda s: [int(x) for x in s.split(".")]),
                "places": k["places"],
                "pages": len(k["urls"]),
                "page_urls": sorted(k["urls"])[:MAX_URLS],
                "pages_more": max(0, len(k["urls"]) - MAX_URLS),
            }
            for k in sorted(
                kinds.values(), key=lambda k: (RANK.get(k["severity"], 9), -k["places"], k["title"])
            )
        ]
    return out
