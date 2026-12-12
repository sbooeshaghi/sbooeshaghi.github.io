"""Public traffic is a monthly projection, never a view of the private report."""
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, timedelta
from functools import lru_cache
import json
import sqlite3

from .discovery_admin import BOTS

MINIMUM = 10
HISTORY = 6
# The counters went live partway through December. This is a deployment
# date, not an inference about the first visitor to the site.
START = date(2026, 12, 12)
FIRST_REPORT = (START.replace(day=28) + timedelta(days=4)).replace(day=1)
SECTIONS = {"work": "Works", "software": "Software", "impact": "Impact"}
NOTE = ("Browser views count page loads, not people. Agents identify themselves. "
        "API requests can also count as agent requests.")


def _months(cutoff):
    for _ in range(HISTORY):
        cutoff = (cutoff - timedelta(days=1)).replace(day=1)
        yield cutoff.strftime("%Y-%m")


def _rows(state, start, end):
    if not state or not (path := state / "crawls.sqlite").is_file():
        return
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        # An older month can straddle the 90-day archive boundary.
        db.execute("BEGIN")
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table, stamp in (("traffic", "day"), ("traffic_months", "month")):
            if table not in tables:
                continue
            yield from db.execute(f"""
                SELECT substr({stamp}, 1, 7), channel,
                       CASE WHEN channel='agent' THEN source END,
                       CASE WHEN channel='browser' AND action='Page' THEN target END,
                       CASE WHEN action LIKE '/api/%' THEN format END, sum(hits)
                  FROM {table}
                 WHERE {stamp} >= ? AND {stamp} < ?
                 GROUP BY 1, 2, 3, 4, 5
            """, (start, end))


def _visible(n):
    return n if n >= MINIMUM else None


def _breakdown(counts, total):
    entries = [{"label": key, "requests": n} for key, n in counts.most_common() if n >= MINIMUM]
    # Don't disclose a suppressed value by subtraction from a published total.
    if entries and 0 < total - sum(row["requests"] for row in entries) < MINIMUM:
        entries.pop()
    return entries


@lru_cache(maxsize=2)
def _traffic(state, cutoff):
    """Cache only closed months, keyed by the UTC rollover, not request input."""
    months = list(_months(cutoff))
    totals = defaultdict(Counter)
    agents, formats, views = defaultdict(Counter), defaultdict(Counter), defaultdict(Counter)
    for month, channel, agent, page, fmt, hits in _rows(state, months[-1] + "-01", cutoff.isoformat()):
        if channel == "browser":
            totals[month]["browser_views"] += hits
            if page:
                views[month][page] += hits
        if channel == "agent":
            totals[month]["agent_requests"] += hits
            if agent in BOTS:
                agents[month][agent] += hits
        if fmt:
            totals[month]["api_requests"] += hits
            if fmt in ("JSON", "Markdown"):
                formats[month][fmt] += hits

    reports = {}
    for month in months:
        counts = totals[month]
        summary = {key: _visible(counts[key]) for key in ("browser_views", "agent_requests", "api_requests")}
        if any(summary.values()):
            reports[month] = (
                {"month": month, **summary},
                _breakdown(agents[month], counts["agent_requests"]),
                _breakdown(formats[month], counts["api_requests"]),
                {path: n for path, n in views[month].items() if n >= MINIMUM},
            )
    return reports


def report(state, catalog, authored, today, month=None):
    cutoff = today.replace(day=1)
    try:
        reports = _traffic(state, cutoff)
    except sqlite3.Error:
        # Avoid exposing filesystem information or caching a transient failure.
        return None
    if month is not None and month not in reports:
        raise ValueError("Month not available")
    selected = month or next(iter(reports), None)
    result = {
        "tracking_since": START.isoformat(),
        "timezone": "UTC", "note": NOTE,
        "minimum_count": MINIMUM,
        "months": [r[0] for r in reports.values()],
        "selected_month": selected,
        "agents": [], "api_formats": [], "most_viewed": {},
    }
    if not selected:
        result["catalog"] = dict(catalog.execute("""
            SELECT kind, count(*) FROM objects
            WHERE kind IN ('impact','software')
               OR (kind='work' AND id IN (SELECT value FROM json_each(?)))
            GROUP BY kind
        """, (json.dumps(list(authored)),)))
        return result

    _, result["agents"], result["api_formats"], views = reports[selected]
    # Resolve against the site's public, authored catalog. Do not echo a raw
    # request target, an external URL, or a work that only cites the author.
    pages = catalog.execute("""
        SELECT kind, label, url FROM objects
        WHERE url IN (SELECT value FROM json_each(?))
          AND (kind IN ('software','impact')
               OR (kind='work' AND id IN (SELECT value FROM json_each(?))))
    """, (json.dumps(list(views)), json.dumps(list(authored)))).fetchall()
    for kind in SECTIONS:
        top = sorted((p for p in pages if p[0] == kind and p[2].startswith("/" + kind + "/")),
                     key=lambda p: (-views[p[2]], p[1]))[:3]
        if top:
            result["most_viewed"][kind] = [
                {"label": label, "url": path, "views": views[path]} for _, label, path in top
            ]
    return result


def markdown(data, origin):
    lines = ["# sina.bio traffic", "", NOTE,
             f"Completed UTC months only. Counts below {MINIMUM} are withheld. "
             f"Tracking began {data['tracking_since']}.", ""]
    if not data["months"]:
        lines.append("No monthly reports yet.")
        lines += [f"- {SECTIONS[k]} in the catalog: {n}" for k, n in data["catalog"].items()]
        return "\n".join(lines)
    lines += ["Month | Browser views | Agent requests | API requests", "---|---:|---:|---:"]
    for row in data["months"]:
        lines.append(" | ".join(str(value or "—") for value in row.values()))
    lines += ["", "## " + data["selected_month"]]
    for title, entries in [("Agents", data["agents"]), ("API formats", data["api_formats"])]:
        if entries:
            lines += ["", "### " + title] + [f"- {r['label']}: {r['requests']} requests" for r in entries]
    for kind, pages in data["most_viewed"].items():
        lines += ["", "### " + SECTIONS[kind]]
        lines += [f"- [{p['label']}]({origin}{p['url']}): {p['views']} views" for p in pages]
    return "\n".join(lines)
