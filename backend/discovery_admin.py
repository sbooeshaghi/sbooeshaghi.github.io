"""Private per-site counters and configuration; never serve these tables directly."""
import argparse
from contextlib import closing
import os
from pathlib import Path
import re
import sqlite3

from . import traffic

STATE = Path(os.environ["SINA_DISCOVERY_DIR"]) if os.getenv("SINA_DISCOVERY_DIR") else None
TAGS = {"google": "google-site-verification", "bing": "msvalidate.01"}
TOKEN = re.compile(r"[A-Za-z0-9_-]{8,160}")
BOTS = ("Googlebot", "bingbot", "OAI-SearchBot", "ChatGPT-User", "Claude-SearchBot",
        "Claude-User", "PerplexityBot", "Perplexity-User", "Applebot", "DuckDuckBot",
        "GPTBot", "ClaudeBot", "Google-InspectionTool")
BOT = re.compile(r"\b(" + "|".join(BOTS) + r")\b", re.I)
PAGES = {"/", "/blog.html", "/links.html", "/tools.html", "/software", "/impact.html", "/stats",
         "/questions.html", "/publications.html", "/llms.txt", "/openapi.json",
         "/robots.txt", "/graph.jsonld", "/impact.atom", "/sitemap.xml",
         "/sitemap-curated.xml", "/sitemap-graph.xml"}


def read_public_value(state, name):
    if not state:
        return ""
    try:
        value = (state / name).read_text().strip()
    except OSError:
        return ""
    return value if TOKEN.fullmatch(value) else ""


def verification_tags(state):
    return "\n".join(f'<meta name="{tag}" content="{value}">' for site, tag in TAGS.items()
                     if (value := read_public_value(state, site)))


def count_request(state, request, status, mime="text/html", target=None, *,
                  catalog=None, detail="", negotiable=False):
    """Keep historical crawler counters and new aggregate traffic in one transaction."""
    if not state or request.method not in {"GET", "HEAD"}:
        return
    ua = request.headers.get("User-Agent", "")
    if ua == "sina.bio-check":
        return
    match = BOT.search(ua)
    agent = next(s for s in BOTS if s.lower() == match[0].lower()) if match else None
    path = request.path
    if status >= 400:
        path = "(error)"
    elif status not in (200, 304):
        return
    elif request.endpoint in {"search", "fetch", "stats", "fetch_object", "fetch_relations", "work_tab"}:
        path = request.url_rule.rule
    elif path not in PAGES and not (request.endpoint == "object_page" and
            (mime == "text/html" or target or path.startswith("/posts/"))):
        return
    try:
        values = traffic.dimensions(request, agent, mime, target, catalog=catalog, detail=detail,
                                    negotiable=negotiable) if status < 400 else None
        if not agent and not values:
            return
        with closing(sqlite3.connect(state / "crawls.sqlite", timeout=0.05)) as db, db:
            if values:
                traffic.increment(db, values)
            if agent:
                db.execute("""CREATE TABLE IF NOT EXISTS visits(
                    day TEXT, bot TEXT, path TEXT, status INTEGER, hits INTEGER,
                    PRIMARY KEY(day, bot, path, status)) WITHOUT ROWID""")
                db.execute("""INSERT INTO visits VALUES(date('now'), ?, ?, ?, 1)
                              ON CONFLICT DO UPDATE SET hits=hits+1""", (agent, path, status))
                db.execute("DELETE FROM visits WHERE day < date('now', '-89 days')")
    except (sqlite3.Error, RuntimeError):
        # A busy reporting database must never break a public response.
        return


def report(state, days):
    path = state / "crawls.sqlite"
    if not path.exists():
        print("No crawler observations yet.")
        return
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='visits'").fetchone():
            print("No crawler observations yet.")
            return
        print("hits\tlast_utc\tstatus\tself_reported_agent\tpage")
        for row in db.execute("""SELECT SUM(hits), MAX(day), status, bot, path FROM visits
                WHERE day >= date('now', ?) GROUP BY bot, path, status ORDER BY 1 DESC, bot, path""",
                (f"-{days-1} days",)):
            print(*row, sep="\t")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=["google", "bing", "crawls"])
    cli.add_argument("--days", type=int, default=7)
    args = cli.parse_args()
    if not STATE or not 1 <= args.days <= 90:
        cli.error("Run in the website container; choose 1 to 90 days.")
    if args.action == "crawls":
        return report(STATE, args.days)
    value = input(f"Public {TAGS[args.action]} meta content only: ").strip()
    if not TOKEN.fullmatch(value):
        cli.error("Expected just the public HTML tag content value.")
    (STATE / args.action).write_text(value)
    print("Check the homepage source and click Verify in the webmaster console.")


if __name__ == "__main__":
    main()
