"""Daily counts and monthly history. No client IDs, arbitrary URLs or request parameters."""
import re
from urllib.parse import urlsplit

# Never persist an arbitrary host (e.g. tenant IDs or internal hostnames).
REFERRERS = (
    "scholar.google.com", "gemini.google.com", "google.com", "bing.com", "duckduckgo.com", "search.yahoo.com",
    "chatgpt.com", "chat.openai.com", "claude.ai", "perplexity.ai",
    "copilot.microsoft.com", "github.com", "pypi.org", "bioconductor.org", "author.link",
    "pubmed.ncbi.nlm.nih.gov", "pmc.ncbi.nlm.nih.gov", "biorxiv.org", "medrxiv.org",
    "nature.com", "doi.org", "orcid.org", "researchgate.net", "semanticscholar.org",
    "wikipedia.org", "t.co", "x.com", "twitter.com", "linkedin.com", "bsky.app",
    "reddit.com", "news.ycombinator.com", "substack.com", "facebook.com", "instagram.com",
)
INTERNAL = {"work": "Work", "impact": "Impact", "question": "Question",
            "software": "Software", "posts": "Blog", "publication": "Publication"}
FORMATS = {"application/json": "JSON", "application/ld+json": "JSON-LD",
           "application/xml": "XML", "application/atom+xml": "Atom",
           "text/html": "HTML", "text/markdown": "Markdown", "text/plain": "Text"}
BOT_LIKE = re.compile(r"bot|spider|crawler|headless|preview|slurp|facebookexternalhit|fetcher", re.I)
BROWSER = re.compile(r"(?:Chrome|Firefox|Safari|Edg|CriOS|FxiOS|Opera)/", re.I)


def referrer(value):
    try:
        url = urlsplit(value or "")
        host = url.hostname
    except ValueError:
        return "Direct / unknown"
    if not host or url.scheme not in {"https", "http"}:
        return "Direct / unknown"
    if host in {"sina.bio", "www.sina.bio"}:
        section = url.path.strip("/").split("/", 1)[0]
        if section in INTERNAL:
            return "Internal · " + INTERNAL[section]
        return "Internal"
    return next((domain for domain in REFERRERS if host == domain or host.endswith("." + domain)),
                "Other website")


def dimensions(request, agent, mime, target):
    ua = request.headers.get("User-Agent", "")
    fmt = FORMATS.get(mime)
    if not fmt or request.method != "GET" or "prefetch" in (
            request.headers.get("Sec-Purpose", "") + request.headers.get("Purpose", "")).lower():
        return
    path = request.path
    if path.startswith("/api/"):
        action = request.url_rule.rule
    elif request.endpoint == "work_tab":
        action = "Work tab"
        target = "/work/" + request.view_args["slug"]
    else:
        action = "Page" if fmt == "HTML" else "Document"
        target = target or path
    if agent:
        channel, source = "agent", agent
    elif BOT_LIKE.search(ua):
        channel, source = "other", "Other automation"
    elif fmt == "HTML" and BROWSER.search(ua) and request.headers.get("Sec-Fetch-Dest", "document") == "document":
        channel, source = "browser", referrer(request.referrer)
    else:
        channel, source = "other", "Browser client" if BROWSER.search(ua) else "Unknown client"
    return channel, source, action, target or "", fmt


def increment(db, values):
    db.execute("""CREATE TABLE IF NOT EXISTS traffic(
        day TEXT, channel TEXT, source TEXT, action TEXT, target TEXT, format TEXT, hits INTEGER,
        PRIMARY KEY(day, channel, source, action, target, format)) WITHOUT ROWID""")
    db.execute("""INSERT INTO traffic VALUES(date('now'), ?, ?, ?, ?, ?, 1)
                  ON CONFLICT DO UPDATE SET hits=hits+1""", values)
    # The insert holds the write lock. Move expired days once, in this same
    # transaction, so the report always sees each request in exactly one table.
    oldest, cutoff = db.execute("SELECT min(day), date('now','-89 days') FROM traffic").fetchone()
    if oldest >= cutoff:
        return
    db.execute("""CREATE TABLE IF NOT EXISTS traffic_months(
        month TEXT, channel TEXT, source TEXT, action TEXT, target TEXT, format TEXT, hits INTEGER,
        PRIMARY KEY(month, channel, source, action, target, format)) WITHOUT ROWID""")
    db.execute("""INSERT INTO traffic_months
                  SELECT date(day, 'start of month'), channel, source, action, target, format, sum(hits)
                  FROM traffic WHERE day < ? GROUP BY 1,2,3,4,5,6
                  ON CONFLICT DO UPDATE SET hits=hits+excluded.hits""", (cutoff,))
    db.execute("DELETE FROM traffic WHERE day < ?", (cutoff,))
