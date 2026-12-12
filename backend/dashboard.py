"""Print a self-contained, offline traffic report on the operator's console only."""
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import json
import sqlite3

from jinja2 import Environment, FileSystemLoader

from .discovery_admin import STATE
from .traffic import EXTRA, tables


SECTIONS = {
    "/": "Home", "/publications.html": "Works", "/impact.html": "Impact",
    "/questions.html": "Questions", "/links.html": "Links & quotes", "/blog.html": "Blog",
    "/tools.html": "Tools by task", "/software": "Software directory", "/stats": "Stats",
}


def read_counts(state, *, attribution=False):
    path = state / "crawls.sqlite"
    if not path.is_file():
        return []
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        parts = []
        for table, stamp, fields in tables(db):
            extra = ""
            if attribution:
                extra = ", " + ", ".join(f if f in fields else "NULL" for f in EXTRA)
            parts.append(f"SELECT {stamp} AS day, channel, source, action, target, format, hits{extra} FROM {table}")
        if not parts:
            return []
        query = " UNION ALL ".join(parts)
        if not attribution:
            query = ("SELECT day, channel, source, action, target, format, SUM(hits) FROM (" +
                     query + ") GROUP BY 1,2,3,4,5,6")
        return db.execute(query).fetchall()


def title_index(db, paths, works):
    labels = {}
    if db is None or not paths:
        return labels
    # Only direct outputs belong to the paper filter. A citation, mention
    # or related software link isn't a request for the paper.
    keys = json.dumps(sorted(paths))
    for key, path, kind, title, parent in db.execute("""
        SELECT o.id, o.url, o.kind,
            CASE WHEN o.kind IN ('claim', 'result') THEN COALESCE(NULLIF(o.description,''),o.label)
                 ELSE o.label END,
            CASE o.kind
                WHEN 'work' THEN o.id
                WHEN 'publication' THEN json_extract(o.properties,'$.work_id')
                WHEN 'claim' THEN json_extract(o.properties,'$.source_work_id')
                WHEN 'result' THEN json_extract(o.properties,'$.source_work_id')
                WHEN 'source_document' THEN json_extract(v.properties,'$.work_id')
            END
        FROM objects o LEFT JOIN objects v ON o.kind='source_document'
            AND v.id=json_extract(o.properties,'$.version_id')
        WHERE o.url IN (SELECT value FROM json_each(?))
           OR o.id IN (SELECT value FROM json_each(?))
    """, (keys, keys)):
        labels[path if path.startswith("/") else key] = (
            kind.replace("_", " ").capitalize(), title, key, parent if parent in works else "")
    return labels


def render(rows, catalog=None, *, now=None, sample=False, fragment=False, authored=()):
    now = now or datetime.now(timezone.utc)
    works, aliases = {}, {}
    if catalog is not None and authored:
        for key, path, title in catalog.execute(
                "SELECT id, url, label FROM objects WHERE id IN (SELECT value FROM json_each(?))",
                (json.dumps(list(authored)),)):
            works[key] = title
            # Before v2, tab loads used the file stem rather than the canonical slug.
            aliases["/work/" + key.removeprefix("work:")] = path

    def target(row):
        return aliases.get(row[4], row[4]) if row[3] == "Work tab" else row[4]

    paths = sorted({target(row) for row in rows if row[4]})
    labels = title_index(catalog, paths, works)
    index = {p: i for i, p in enumerate(paths)}
    data = {
        "today": now.date().isoformat(),
        "generated": now.strftime("%d %b %Y · %H:%M UTC"),
        "targets": [[p, *labels.get(p, ("Section" if p in SECTIONS else "Resource",
                                        SECTIONS.get(p, p), "", ""))] for p in paths],
        "works": {k: works[k] for k in {label[3] for label in labels.values()} if k},
        "rows": [[*row[:4], index.get(target(row), -1), *row[5:]] for row in rows],
    }
    env = Environment(loader=FileSystemLoader(Path(__file__).parent), autoescape=True)
    return env.get_template("dashboard.html").render(data=data, sample=sample, fragment=fragment)


def main():
    if not STATE:
        raise SystemExit("Use the website container with its private discovery directory.")
    from .app import ROOT, connect, selected_works

    now = datetime.now(timezone.utc)
    rows = read_counts(STATE, attribution=True)
    with connect() as db:
        print(render(rows, db, now=now, authored=selected_works(ROOT)))


if __name__ == "__main__":
    main()
