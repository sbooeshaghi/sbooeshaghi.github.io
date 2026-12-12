"""Aggregate traffic. Only public catalog keys and bounded classifications persist."""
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
            "software": "Software", "posts": "Blog", "publication": "Publication",
            "claim": "Claim", "result": "Result", "source": "Source", "author": "Author"}
# Campaign tags are declarations, not verified sources. Never copy arbitrary
# values (or tracking IDs) out of a URL, even if they look like slugs.
TAGS = {
    "utm_source": {"x", "twitter", "linkedin", "bluesky", "github", "newsletter", "email",
                   "substack", "reddit", "author.link", "chatgpt.com", "perplexity", "slides", "qr"},
    "utm_medium": {"social", "email", "referral", "presentation", "print", "qr"},
    "utm_campaign": {"paper", "preprint", "release", "talk", "poster", "profile", "readme",
                     "tutorial", "blog", "impact", "launch"},
}
WORK_TABS = {"versions", "figures", "claims", "results", "authors", "citations", "software", "sources"}
FORMATS = {"application/json": "JSON", "application/ld+json": "JSON-LD",
           "application/xml": "XML", "application/atom+xml": "Atom",
           "text/html": "HTML", "text/markdown": "Markdown", "text/plain": "Text"}
BOT_LIKE = re.compile(r"bot|spider|crawler|headless|preview|slurp|facebookexternalhit|fetcher", re.I)
BROWSER = re.compile(r"(?:Chrome|Firefox|Safari|Edg|CriOS|FxiOS|Opera)/", re.I)


def referring_page(value, catalog=None):
    """Coarse source and, only on our own site, an exact known public path."""
    try:
        url = urlsplit(value or "")
        host = url.hostname
    except ValueError:
        return "Direct / unknown", ""
    if not host or url.scheme not in {"https", "http"}:
        return "Direct / unknown", ""
    if host in {"sina.bio", "www.sina.bio"}:
        section = url.path.strip("/").split("/", 1)[0]
        group = "Internal · " + INTERNAL[section] if section in INTERNAL else "Internal"
        return group, url.path if catalog and url.path in catalog()[0] else ""
    return next((domain for domain in REFERRERS if host == domain or host.endswith("." + domain)),
                "Other website"), ""


def referrer(value):
    return referring_page(value)[0]


def campaign(request):
    labels = []
    for key, allowed in TAGS.items():
        value = request.args.get(key, "").strip().lower()
        if value in allowed:
            labels.append(f"{key[4:]}: {value}")
    return " · ".join(labels)


def format_selection(request, mime, negotiable):
    if not negotiable:
        return "Fixed format"
    if request.args.get("format", "").strip().lower() in {"json", "md", "markdown", "html"}:
        return "Format in URL"
    # A wildcard alone is not evidence of asking for a specific format.
    if any(t.lower() == mime and q > 0 for t, q in request.accept_mimetypes):
        return "Listed in Accept"
    return "Default"


def dimensions(request, agent, mime, target, *, catalog=None, detail="", negotiable=False):
    ua = request.headers.get("User-Agent", "")
    fmt = FORMATS.get(mime)
    if not fmt or request.method != "GET" or "prefetch" in (
            request.headers.get("Sec-Purpose", "") + request.headers.get("Purpose", "")).lower():
        return
    path = request.path
    source_group, via = referring_page(request.referrer, catalog)
    if path.startswith("/api/"):
        action = request.url_rule.rule
    elif request.endpoint == "work_tab":
        action = "Work tab"
        target = "/work/" + request.view_args["slug"]
        if catalog:
            target = catalog()[1].get(target, target)
        tab = request.view_args["kind"]
        if tab in WORK_TABS:
            detail = "Work tab · " + tab
    else:
        action = "Page" if fmt == "HTML" else "Document"
        target = target or path
    if agent:
        channel, source = "agent", agent
    elif "headless" in ua.lower():
        channel, source = "other", "Headless browser"
    elif BOT_LIKE.search(ua):
        channel, source = "other", "Other automation"
    elif fmt == "HTML" and BROWSER.search(ua) and request.headers.get("Sec-Fetch-Dest", "document") == "document":
        channel, source = "browser", source_group
    else:
        channel, source = "other", "Browser client" if BROWSER.search(ua) else "Unknown client"
    return (channel, source, action, target or "", fmt, via or source_group,
            campaign(request), format_selection(request, mime, negotiable), detail)


# New requests go to just one generation. No in-place migration or backfill:
# the previous release can still write its own counters after a rollback.
BASE = ("channel", "source", "action", "target", "format")
EXTRA = ("via", "campaign", "selection", "detail")
SCHEMAS = {"traffic": BASE, "traffic_v2": BASE + EXTRA}


def tables(db):
    available = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for name, fields in SCHEMAS.items():
        for table, stamp in ((name, "day"), (name + "_months", "month")):
            if table in available:
                yield table, stamp, fields


def _ensure(db, table, stamp, fields):
    columns = ", ".join((stamp, *fields))
    db.execute(f"""CREATE TABLE IF NOT EXISTS {table}(
        {", ".join(f + " TEXT" for f in (stamp, *fields))}, hits INTEGER,
        PRIMARY KEY({columns})) WITHOUT ROWID""")


def _archive(db, table, fields):
    oldest, cutoff = db.execute(f"SELECT min(day), date('now','-89 days') FROM {table}").fetchone()
    if not oldest or oldest >= cutoff:
        return
    _ensure(db, table + "_months", "month", fields)
    columns = ", ".join(fields)
    db.execute(f"""INSERT INTO {table}_months
                  SELECT date(day, 'start of month'), {columns}, sum(hits)
                  FROM {table} WHERE day < ? GROUP BY 1, {columns}
                  ON CONFLICT DO UPDATE SET hits=hits+excluded.hits""", (cutoff,))
    db.execute(f"DELETE FROM {table} WHERE day < ?", (cutoff,))


def increment(db, values):
    table = "traffic" if len(values) == len(BASE) else "traffic_v2"
    fields = SCHEMAS[table]
    _ensure(db, table, "day", fields)
    db.execute(f"""INSERT INTO {table} VALUES(date('now'), {','.join('?' for _ in fields)}, 1)
                   ON CONFLICT DO UPDATE SET hits=hits+1""", values)
    # The insert holds the write lock. Roll up both generations atomically.
    for name, stamp, fields in tables(db):
        if stamp == "day":
            _archive(db, name, fields)
