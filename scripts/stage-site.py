#!/usr/bin/env python3
"""Stage only public website assets for the production image."""

from __future__ import annotations

import argparse
import gzip
from html import escape, unescape
import importlib
import json
import re
import shutil
import sys
from pathlib import Path


ROOT_FILES = [
    "404.html",
    "blog.html",
    "impact.html",
    "impact.js",
    "index.html",
    "llms.txt",
    "object-page.js",
    "object.html",
    "robots.txt",
    "script.js",
    "styles.css",
    "tools.html",
    "work-relations.js",
]
PUBLIC_DIRECTORIES = ["img", "posts", "tools", "works"]
PUBLIC_DATABASE_FILES = [
    "cited-by.json",
    "links.json",
    "publication-authors.json",
    "publications.json",
    "quotes.json",
    "work-figures.json",
]


def add_site_navigation(source, staged):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from backend.site_navigation import site_header
    from backend.research_links import link_tools

    google_tag = (Path(__file__).resolve().parents[1] / "backend/templates/google_tag.html").read_text()
    for page in (*staged.glob("*.html"), *(staged / "posts").glob("*.html"),
                 *(staged / "works").glob("*.html")):
        if page.name == "index.html" and page.parent == staged:
            continue  # The source homepage already contains the shared masthead.
        header = site_header(source, "/" + page.relative_to(staged).as_posix())
        if header:
            html = page.read_text()
            if page.name != "404.html" and "googletagmanager.com/gtag/js" not in html:
                html = html.replace("</head>", google_tag + "</head>", 1)
            if page.name == "impact.html":
                html = re.sub(r'(<p class="impact-description">)(.*?)(</p>)',
                              lambda m: m[1] + link_tools(m[2], formatted=True) + m[3], html, flags=re.S)
            page.write_text(re.sub(r"(<body\b[^>]*>)", lambda m: m[0] + "\n" + header,
                                   html, count=1, flags=re.I))

def add_post_headers(source, staged):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    builder = importlib.import_module("build-site-db")
    for post in builder.published_post_objects(source):
        target = staged / post["url"].lstrip("/")
        html = target.read_text()
        canonical = "https://sina.bio" + post["url"]
        heading = re.search(r"<h1\b[^>]*>(.*?)</h1>", html, re.S | re.I)
        title = " ".join(unescape(re.sub("<[^>]+>", "", heading[1])).split()) if heading else post["label"]
        props = post["properties"]
        schema = {"@context":"https://schema.org", "@type":"BlogPosting", "@id":canonical,
                  "headline":title, "mainEntityOfPage":canonical, "description":post["description"],
                  "datePublished":props["date"], "dateModified":props["updated"]}
        if props["authors"]:
            schema["author"] = [{"@type":"Person", "name":name,
                                 **({"url":"https://sina.bio/author/a-sina-booeshaghi"}
                                    if name == "A. Sina Booeshaghi" else {})} for name in props["authors"]]
        if props["images"]:
            schema["image"] = props["images"]
        image = next((u for u in props["images"] if not u.endswith(".gif")),
                     "https://sina.bio/img/3dscan-nobg.png")
        fetch = "/api/fetch?id=post%3A" + post["id"].removeprefix("post:")
        tags = [f'<link rel="canonical" href="{escape(canonical)}">',
                f'<link rel="alternate" type="application/json" href="{escape(fetch)}">',
                f'<link rel="alternate" type="text/markdown" href="{escape(fetch)}&amp;format=markdown">',
                '<link rel="describedby" href="/llms.txt">',
                '<meta property="og:type" content="article">',
                '<meta name="twitter:card" content="summary_large_image">']
        for key, value in (("og:title",title),("og:description",post["description"]),("og:url",canonical),
                           ("og:image",image),("article:published_time",props["date"]),
                           ("article:modified_time",props["updated"])):
            tags.append(f'<meta property="{key}" content="{escape(value, quote=True)}">')
        encoded = json.dumps(schema, ensure_ascii=False).replace("<", "\\u003c")
        tags.append(f'<script type="application/ld+json">{encoded}</script>')
        target.write_text(html.replace("</head>", "\n".join(tags) + "\n</head>", 1))


def split_inspectors(staged):
    """Apply the same public record corrections to prebuilt tabs as to the API."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from public_records import INSPECTOR, KB_ID, KITE_ID, KITE_DESCRIPTION, kb_statement, notice
    figure_path = staged / "db/work-figures.json"
    figures = json.loads(figure_path.read_text()).get("works", {})
    for page in (staged / "works").glob("*.html"):
        html = page.read_text().replace('<a href="../index.html">Home</a>', '<a href="/">Home</a>')
        match = INSPECTOR.search(html)
        if not match:
            continue
        data = json.loads(match[2])
        work_id = data["work"]["id"]
        if work_id != "work:" + page.stem:
            raise ValueError(f"Work identity mismatch: {page.name}")
        data["connections"] = [c for c in data["connections"]
                               if not (c["type"] == "claims" and notice(c["title"], c["description"]))]
        for card in data["connections"]:
            if card.get("objectId") == KITE_ID:
                if kb_statement(card["statement"]):
                    card.update(objectId=KB_ID, title="kb-python")
                else:
                    card.update(description=KITE_DESCRIPTION)
        folder = staged / "work-data" / page.stem
        folder.mkdir(parents=True, exist_ok=True)
        def asset(name, value):
            data = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
            (folder / (name + ".json")).write_bytes(data)
            if len(data) >= 1024:
                (folder / (name + ".json.gz")).write_bytes(gzip.compress(data, compresslevel=6, mtime=0))
        sources = {c["objectId"]: {k:c[k] for k in ("id","title","objectId")}
                   for c in data["connections"] if c["type"] == "sources" and c.get("objectId")}
        counts = {}
        for kind in [t["id"] for t in data["relationTypes"]]:
            cards = [c for c in data["connections"] if c["type"] == kind]
            counts[kind] = len(cards)
            refs = {str(e.get("properties", {}).get("document_id") or
                        re.sub(r"^source:(pdf|text):", "", e.get("source","")))
                    for c in cards for e in c.get("evidence", [])}
            asset(kind, {"connections": cards, "sources": [sources[k] for k in sorted(refs & sources.keys())]})
        gallery = figures.get(work_id, [])
        asset("figures", gallery)
        counts["figures"] = len(gallery)
        config = {"work": data["work"], "relationTypes": data["relationTypes"], "counts": counts,
                  "base": "/work-data/" + page.stem + "/"}
        payload = json.dumps(config, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
        prefix = re.sub(r"(<dt>Relations</dt>\s*<dd>)\d+", lambda m: m[1] + str(len(data["connections"])),
                        html[:match.start(2)], count=1)
        page.write_text(prefix + payload + html[match.end(2):])


def copy_site(source: Path, destination: Path) -> None:
    source = source.resolve()
    destination = destination.resolve()
    if destination == source or destination == Path(destination.anchor):
        raise ValueError(f"Unsafe staging destination: {destination}")

    temporary = destination.with_name(f".{destination.name}.tmp")
    backup = destination.with_name(f".{destination.name}.previous")
    for scratch in (temporary, backup):
        if scratch.exists():
            shutil.rmtree(scratch)
    temporary.mkdir(parents=True)

    try:
        for name in ROOT_FILES:
            shutil.copy2(source / name, temporary / name)
        for name in PUBLIC_DIRECTORIES:
            ignore = shutil.ignore_patterns("*.md") if name == "posts" else None
            shutil.copytree(source / name, temporary / name, ignore=ignore)
        database_directory = temporary / "db"
        database_directory.mkdir()
        for name in PUBLIC_DATABASE_FILES:
            shutil.copy2(source / "db" / name, database_directory / name)
        split_inspectors(temporary)
        add_post_headers(source, temporary)
        add_site_navigation(source, temporary)

        if destination.exists():
            destination.replace(backup)
        try:
            temporary.replace(destination)
        except BaseException:
            if backup.exists():
                backup.replace(destination)
            raise
        if backup.exists():
            shutil.rmtree(backup)
    except BaseException:
        if temporary.exists():
            shutil.rmtree(temporary)
        raise


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=Path("."))
    parser.add_argument("--output", type=Path, default=Path("build/site"))
    args = parser.parse_args()
    copy_site(args.source.resolve(), args.output.resolve())
    print(f"Staged public website assets in {args.output}.")


if __name__ == "__main__":
    main()
