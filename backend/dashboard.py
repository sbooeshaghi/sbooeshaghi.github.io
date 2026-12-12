"""Print a self-contained, offline traffic report on the operator's console only."""
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import json
import sqlite3

from jinja2 import Environment, FileSystemLoader

from .discovery_admin import STATE


SECTIONS = {
    "/": "Home", "/publications.html": "Works", "/impact.html": "Impact",
    "/questions.html": "Questions", "/links.html": "Links & quotes", "/blog.html": "Blog",
    "/tools.html": "Tools by task", "/software": "Software directory", "/stats": "Stats",
}


def read_counts(state):
    path = state / "crawls.sqlite"
    if not path.is_file():
        return []
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "traffic" not in tables:
            return []
        query = "SELECT day, channel, source, action, target, format, hits FROM traffic"
        if "traffic_months" in tables:
            query += " UNION ALL SELECT month, channel, source, action, target, format, hits FROM traffic_months"
        return db.execute(query).fetchall()


def title_index(db, paths):
    labels = {p: ["Section", SECTIONS[p]] for p in paths if p in SECTIONS}
    if db is not None and paths:
        for path, kind, title in db.execute(
            "SELECT url,kind,label FROM objects WHERE url IN (SELECT value FROM json_each(?))",
            (json.dumps(sorted(paths)),)
        ):
            labels[path] = [kind.replace("_", " ").capitalize(), title]
    return labels


def render(rows, catalog=None, *, now=None, sample=False, fragment=False):
    now = now or datetime.now(timezone.utc)
    # Encode calendar days and public routes once, not the whole site index.
    paths = sorted({row[4] for row in rows if row[4]})
    labels = title_index(catalog, set(paths))
    index = {p: i for i, p in enumerate(paths)}
    data = {
        "today": now.date().isoformat(),
        "generated": now.strftime("%d %b %Y · %H:%M UTC"),
        "targets": [labels.get(p, ["Resource", p]) for p in paths],
        "rows": [[day, channel, source, action, index.get(path, -1), fmt, n]
                 for day, channel, source, action, path, fmt, n in rows],
    }
    env = Environment(loader=FileSystemLoader(Path(__file__).parent), autoescape=True)
    return env.get_template("dashboard.html").render(data=data, sample=sample, fragment=fragment)


def main():
    if not STATE:
        raise SystemExit("Use the website container with its private discovery directory.")
    from .app import connect

    now = datetime.now(timezone.utc)
    rows = read_counts(STATE)
    with connect() as db:
        print(render(rows, db, now=now))


if __name__ == "__main__":
    main()
