#!/usr/bin/env python3
"""Build the read-only website database from the accepted public graph export."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import sqlite3
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlsplit
from xml.etree.ElementTree import Element, TreeBuilder

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.research_graph import research_graph
from discovery_export import ORIGIN, documents, enrich_catalog, modified
from public_records import link_authors, project_records, version_citations
from work_bibliography import apply_bibliography


ROUTE_KINDS = {
    "work": "work",
    "publication": "publication",
    "person": "author",
    "result": "result",
    "claim": "claim",
    "software": "software",
    "source_document": "source",
}
MAX_SLUG_LENGTH = 80
FIGURE_ASSET = re.compile(r"/img/work-figures/[a-z0-9-]+\.(?:jpe?g|png|webp)")
FIGURE_FIELDS = {
    "label", "caption", "url", "source_url", "publication_doi", "credit",
    "license_url", "width", "height",
}
FIGURE_LICENSES = {
    "https://creativecommons.org/licenses/by/4.0/",
    "https://creativecommons.org/licenses/by-nd/4.0/",
    "https://creativecommons.org/publicdomain/zero/1.0/",
}
PUBLIC_PROPERTY_KEYS = {
    "work": {"aliases", "slug", "version_ids", "resource_type"},
    "publication": {
        "aliases",
        "authors",
        "date",
        "document_id",
        "doi",
        "url",
        "venue",
        "work_id",
        "resource_type",
        "year",
    },
    "person": {"aliases"},
    "result": {"result_position", "source_publication_id", "source_work_id"},
    "claim": {"claim_position", "source_publication_id", "source_work_id"},
    "software": {"aliases", "descriptions"},
    "source_document": {"document_kind", "page_count", "source_kind", "version_id"},
}


class PostListParser(HTMLParser):
    """Read the accepted list of published posts from blog.html."""

    def __init__(self) -> None:
        super().__init__()
        self.posts: list[dict[str, str]] = []
        self.current: dict[str, str | list[str]] | None = None
        self.fields: list[str | None] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        classes = set((attributes.get("class") or "").split())
        if self.current is None:
            if tag == "a" and "post-card" in classes:
                self.current = {
                    "path": attributes.get("href") or "",
                    "title": [],
                    "description": [],
                    "date": "",
                }
                self.fields = [None]
            return

        field = self.fields[-1]
        if "post-card-title" in classes:
            field = "title"
        elif "post-card-summary" in classes:
            field = "description"
        elif "post-card-date" in classes:
            field = "date_text"
            self.current["date"] = attributes.get("datetime") or ""
            self.current["updated"] = attributes.get("data-updated")
            self.current["date_text"] = []
        self.fields.append(field)

    def handle_data(self, data: str) -> None:
        if self.current is None or not self.fields or not self.fields[-1]:
            return
        field = self.fields[-1]
        values = self.current.setdefault(field, [])
        if isinstance(values, list):
            values.append(data)

    def handle_endtag(self, tag: str) -> None:
        if self.current is None:
            return
        if self.fields:
            self.fields.pop()
        if tag == "a" and not self.fields:
            post = {
                key: " ".join(" ".join(value).split()) if isinstance(value, list) else value
                for key, value in self.current.items()
            }
            self.posts.append(post)
            self.current = None


class VisibleTextParser(HTMLParser):
    """Extract useful visible text from legacy HTML-only posts."""

    SKIPPED = {"head", "script", "style", "nav", "svg"}
    BLOCKS = {
        "article",
        "blockquote",
        "br",
        "div",
        "figcaption",
        "h1",
        "h2",
        "h3",
        "li",
        "p",
        "pre",
        "section",
        "td",
        "th",
        "tr",
    }

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.skipped_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.SKIPPED:
            self.skipped_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIPPED and self.skipped_depth:
            self.skipped_depth -= 1
        elif not self.skipped_depth and tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.skipped_depth:
            self.parts.append(data)

    def text(self) -> str:
        lines = [" ".join(line.split()) for line in "".join(self.parts).splitlines()]
        return "\n".join(line for line in lines if line)


class GuideParser(VisibleTextParser):
    """Index the public tools guide itself, including its citable links."""

    def __init__(self):
        super().__init__()
        self.in_main = False
        self.in_title = False
        self.title = ""
        self.description = ""
        self.href = ""

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "meta" and fields.get("name") == "description":
            self.description = fields["content"]
        if tag == "main":
            self.in_main = True
        if self.in_main:
            super().handle_starttag(tag, attrs)
            if not self.skipped_depth and tag == "h1":
                self.in_title = True
            # In-page permalinks only repeat the current section in the text export.
            if (not self.skipped_depth and tag == "a" and fields.get("href")
                    and not fields["href"].startswith("#")):
                self.href = urljoin("https://sina.bio/tools.html", fields["href"])
                self.parts.append("[")

    def handle_data(self, data):
        if self.in_main:
            super().handle_data(data)
            if self.in_title:
                self.title += data

    def handle_endtag(self, tag):
        if self.in_main:
            if tag == "a" and self.href:
                self.parts.append(f"]({self.href})")
                self.href = ""
            super().handle_endtag(tag)
            if tag == "h1":
                self.in_title = False
            if tag == "main":
                self.in_main = False


class ImpactCardParser(HTMLParser):
    """Read the published card elements, without indexing the rest of the page."""

    VOID_TAGS = frozenset("area base br col embed hr img input link meta param source track wbr".split())

    def __init__(self) -> None:
        super().__init__()
        self.cards: list[Element] = []
        self.tree: TreeBuilder | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {key: value or "" for key, value in attrs}
        if self.tree is None:
            if tag != "article" or "data-impact-card" not in attributes:
                return
            self.tree = TreeBuilder()
        self.tree.start(tag, attributes)
        if tag in self.VOID_TAGS:
            self.tree.end(tag)

    def handle_endtag(self, tag: str) -> None:
        if self.tree is None or tag in self.VOID_TAGS:
            return
        self.tree.end(tag)
        if tag == "article":
            self.cards.append(self.tree.close())
            self.tree = None

    def handle_data(self, data: str) -> None:
        if self.tree is not None:
            self.tree.data(data)


def slugify(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", normalized.lower()).strip("-")
    return slug or "object"


def short_hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:8]


def route_candidates(objects: list[dict]) -> dict[str, tuple[str, str]]:
    candidates: dict[str, tuple[str, str]] = {}
    counts: Counter[tuple[str, str]] = Counter()

    for obj in objects:
        route_kind = ROUTE_KINDS.get(obj.get("kind"))
        if not route_kind:
            continue
        base = slugify(str(obj.get("label") or obj["id"]))
        truncated = len(base) > MAX_SLUG_LENGTH
        if truncated:
            base = f"{base[: MAX_SLUG_LENGTH - 9].rstrip('-')}-{short_hash(obj['id'])}"
        candidates[obj["id"]] = (route_kind, base)
        counts[(route_kind, base)] += 1

    routes: dict[str, tuple[str, str]] = {}
    for object_id, (route_kind, base) in candidates.items():
        slug = base
        if counts[(route_kind, base)] > 1:
            suffix = short_hash(object_id)
            slug = f"{base[: MAX_SLUG_LENGTH - 9].rstrip('-')}-{suffix}"
        routes[object_id] = (route_kind, slug)
    return routes


def json_text(value: object) -> str:
    return json.dumps(value or {}, separators=(",", ":"), ensure_ascii=False)


def public_graph_properties(obj: dict) -> dict:
    properties = obj.get("properties") or {}
    return {
        key: properties[key]
        for key in sorted(PUBLIC_PROPERTY_KEYS.get(obj["kind"], set()))
        if key in properties
    }


def content_id(kind: str, identity: str) -> str:
    digest = hashlib.sha256(identity.encode()).hexdigest()[:20]
    return f"{kind}:{digest}"


def excerpt(value: str, limit: int = 240) -> str:
    cleaned = " ".join(value.split())
    if len(cleaned) <= limit:
        return cleaned
    return f"{cleaned[: limit - 1].rstrip()}…"


def markdown_body(value: str) -> str:
    match = re.match(r"\A---\s*\r?\n.*?\r?\n---\s*\r?\n", value, flags=re.DOTALL)
    return value[match.end() :].strip() if match else value.strip()


def public_href(base, href):
    url = urljoin(base, (href or "").strip())
    parts = urlsplit(url)
    if parts.hostname == "www.google.com" and parts.path == "/url":
        url = parse_qs(parts.query).get("q", [url])[0]
    return url if urlsplit(url).scheme in {"https", "http", "mailto"} else ""


class PostMarkdown(VisibleTextParser):
    """Keep the targets and captions, not just the text, of HTML-only essays."""
    def __init__(self, base):
        super().__init__()
        self.base = base
        self.anchor = ""
        self.images = []

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        if self.skipped_depth:
            return
        fields = dict(attrs)
        if tag == "a" and fields.get("href"):
            self.anchor = public_href(self.base, fields["href"])
            if self.anchor:
                self.parts.append("[")
                self.anchor_start = len(self.parts)
        if tag == "img" and fields.get("src"):
            url = public_href(self.base, fields["src"])
            if url:
                self.images.append(url)
                self.parts.append(f"![{fields.get('alt') or 'Figure'}](<{url}>)")

    def handle_endtag(self, tag):
        if tag == "a" and self.anchor:
            if not "".join(self.parts[self.anchor_start:]).strip():
                self.parts.append("Source")
            self.parts.append(f"](<{self.anchor}>)")
            self.anchor = ""
        super().handle_endtag(tag)


def article_markdown(text, base):
    # Preserve code examples and external destinations verbatim. Relative
    # article assets must also resolve when read from /api/fetch.
    def replace(match):
        if match.group(1):
            return match[0]
        return "](" + public_href(base, match[2]) if match[2] else match[0]
    return re.sub(r"(```[\s\S]*?```|`[^`\n]*`)|\]\(((?![a-zA-Z][\w+.-]*:)[^\s()<>]+)", replace, text)


def public_file(site_root: Path, public_path: str) -> Path:
    relative = urlsplit(public_path).path.lstrip("/")
    candidate = (site_root / relative).resolve()
    if candidate != site_root and site_root not in candidate.parents:
        raise ValueError(f"Public path leaves the site root: {public_path}")
    return candidate


def published_post_objects(site_root: Path) -> list[dict]:
    parser = PostListParser()
    parser.feed((site_root / "blog.html").read_text())
    objects = []
    for post in parser.posts:
        path = f"/{urlsplit(post['path']).path.lstrip('/')}"
        html_path = public_file(site_root, path)
        if not html_path.is_file():
            raise ValueError(f"Published post is missing: {path}")
        base = "https://sina.bio" + path
        html = html_path.read_text()
        text_parser = PostMarkdown(base)
        text_parser.feed(html)
        text_parser.close()
        markdown_path = html_path.with_suffix(".md")
        if markdown_path.is_file():
            content = article_markdown(markdown_body(markdown_path.read_text()), base)
        else:
            content = text_parser.text()
        byline = re.search(r"<p[^>]*>By ([^<&·]+)", html)
        authors = byline[1].strip().split(" and ") if byline else []
        slug = html_path.stem
        objects.append(
            {
                "id": f"post:{slug}",
                "kind": "post",
                "label": post["title"],
                "description": post["description"],
                "content": content,
                "url": path,
                "properties": {
                    "date": post["date"],
                    "updated": modified("post", post["date"], post.get("updated")),
                    "content_type": "text/markdown",
                    "authors": authors,
                    "images": list(dict.fromkeys(text_parser.images)),
                },
                "identifiers": [],
            }
        )
    return objects


def curated_link_objects(site_root: Path) -> list[dict]:
    links = json.loads((site_root / "db" / "links.json").read_text())
    objects = []
    for link in links:
        url = str(link.get("url") or "").strip()
        if not url:
            raise ValueError("Every curated link requires a URL.")
        alternates = link.get("alternates") or []
        objects.append(
            {
                "id": content_id("link", url),
                "kind": "link",
                "label": str(link.get("title") or url),
                "description": str(link.get("description") or ""),
                "content": str(link.get("description") or ""),
                "url": url,
                "properties": {"alternates": alternates} if alternates else {},
                "identifiers": [
                    {"namespace": "url", "value": item}
                    for item in [url, *(alternate.get("url") for alternate in alternates)]
                    if item
                ],
            }
        )
    return objects


def quote_objects(site_root: Path) -> list[dict]:
    quotes = json.loads((site_root / "db" / "quotes.json").read_text())
    objects = []
    for quote in quotes:
        text = str(quote.get("text") or "").strip()
        origin = str(quote.get("origin") or "Unknown origin").strip()
        url = str(quote.get("url") or "").strip()
        if not text:
            raise ValueError("Every quote requires literal text.")
        objects.append(
            {
                "id": content_id("quote", f"{text}\0{url}"),
                "kind": "quote",
                "label": origin,
                "description": excerpt(text),
                "content": text,
                "url": url or "/links.html",
                "properties": {
                    key: value
                    for key, value in {
                        "origin": origin,
                        "format": quote.get("format"),
                    }.items()
                    if value
                },
                "identifiers": (
                    [{"namespace": "url", "value": url}] if url else []
                ),
            }
        )
    return objects


def element_text(element: Element | None) -> str:
    return " ".join("".join(element.itertext()).split()) if element is not None else ""


def impact_link_url(link: Element | None) -> str:
    url = (link.get("href") or "").strip() if link is not None else ""
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"Impact references require a public HTTP(S) URL: {url!r}")
    return url


def citation_key(url: str) -> tuple[str, str]:
    parsed = urlsplit(url)
    host, path = parsed.netloc.lower(), parsed.path.rstrip("/")
    return host, path.lower() if host == "doi.org" else path


def publication_work_ids(graph_objects: list[dict]) -> dict[tuple[str, str], set[str]]:
    """Resolve publication citations to accepted Work IDs, never by title guessing."""
    works = {obj["id"] for obj in graph_objects if obj["kind"] == "work"}
    citations: dict[tuple[str, str], set[str]] = defaultdict(set)
    for obj in graph_objects:
        properties = obj.get("properties") or {}
        work_id = properties.get("work_id")
        if obj["kind"] != "publication" or work_id not in works:
            continue
        if url := properties.get("url"):
            citations[citation_key(url)].add(work_id)
        if doi := properties.get("doi"):
            citations[citation_key(f"https://doi.org/{doi}")].add(work_id)
    return citations


def work_figures(site_root: Path | None, graph_objects: list[dict]) -> dict[str, list[dict]]:
    """Load the reviewed figure snapshot, never the extraction inputs."""
    if site_root is None:
        return {}
    root = site_root.resolve()
    manifest = root / "db" / "work-figures.json"
    if not manifest.is_file():
        return {}
    snapshot = json.loads(manifest.read_text(encoding="utf-8"))
    if (
        not isinstance(snapshot, dict)
        or set(snapshot) != {"schema_version", "works"}
        or snapshot["schema_version"] != "work-figures-v1"
        or not isinstance(snapshot["works"], dict)
    ):
        raise ValueError("Invalid Work figure snapshot")

    works = {obj["id"] for obj in graph_objects if obj["kind"] == "work"}
    publication_dois: dict[str, set[str]] = defaultdict(set)
    for obj in graph_objects:
        properties = obj.get("properties") or {}
        if (
            obj["kind"] == "publication"
            and properties.get("work_id") in works
            and (doi := properties.get("doi"))
        ):
            publication_dois[properties["work_id"]].add(doi.casefold())
    asset_dir = root / "img" / "work-figures"
    used_assets = set()
    for work_id, figures in snapshot["works"].items():
        if work_id not in works or not isinstance(figures, list) or not figures:
            raise ValueError(f"Invalid figure list for {work_id}")
        labels = set()
        for figure in figures:
            if not isinstance(figure, dict) or set(figure) != FIGURE_FIELDS:
                raise ValueError(f"Unexpected figure fields for {work_id}")
            if any(
                not isinstance(figure[key], str) or not figure[key].strip()
                for key in FIGURE_FIELDS - {"width", "height"}
            ):
                raise ValueError(f"Missing figure text or provenance for {work_id}")
            if figure["publication_doi"].casefold() not in publication_dois[work_id]:
                raise ValueError(f"Figure DOI is not listed for {work_id}")
            if figure["label"] in labels:
                raise ValueError(f"Duplicate figure label for {work_id}: {figure['label']}")
            labels.add(figure["label"])
            source = urlsplit(figure["source_url"])
            if source.scheme != "https" or not source.hostname or source.username or source.password:
                raise ValueError(f"Invalid figure source URL for {work_id}")
            if figure["license_url"] not in FIGURE_LICENSES:
                raise ValueError(f"Unsupported figure license for {work_id}")
            if any(
                type(figure[key]) is not int or figure[key] <= 0
                for key in ("width", "height")
            ):
                raise ValueError(f"Invalid figure dimensions for {work_id}")
            url = figure["url"]
            if not FIGURE_ASSET.fullmatch(url):
                raise ValueError(f"Invalid figure asset URL for {work_id}")
            asset = root / url.lstrip("/")
            if asset.resolve() != asset or not asset.is_file():
                raise ValueError(f"Missing or redirected figure asset {url}")
            used_assets.add(asset)
    if asset_dir.exists() and set(asset_dir.iterdir()) != used_assets:
        raise ValueError("Work figure assets must exactly match the public manifest")
    return snapshot["works"]


def impact_card_date(card: Element) -> str:
    time = card.find("header/time")
    stamp = time.get("datetime", "") if time is not None else ""
    if (
        re.fullmatch(r"[0-9]{4}(?:-[0-9]{2}(?:-[0-9]{2})?)?", stamp)
        and element_text(time)
    ):
        try:
            date.fromisoformat(stamp + {4: "-01-01", 7: "-01", 10: ""}[len(stamp)])
            return stamp
        except ValueError:
            pass
    raise ValueError(
        f"Impact card {card.get('id')!r} requires a valid date (YYYY, YYYY-MM, or YYYY-MM-DD)."
    )


def published_impact_objects(site_root: Path, graph_objects: list[dict]) -> list[dict]:
    parser = ImpactCardParser()
    parser.feed((site_root / "impact.html").read_text())
    parser.close()
    if parser.tree is not None or not parser.cards:
        raise ValueError("impact.html must contain complete published Impact cards.")
    work_ids = publication_work_ids(graph_objects)
    objects = []
    previous_date = None
    for card in parser.cards:
        slug = card.get("id", "")
        title = element_text(card.find("header/h2"))
        description = element_text(card.find("p[@class='impact-description']"))
        if not (re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug) and title and description):
            raise ValueError(f"Impact card requires a slug, title and description: {slug!r}")

        stamp = impact_card_date(card)
        if previous_date is not None and stamp > previous_date:
            raise ValueError(f"Impact cards must be ordered newest first: {slug!r} is out of order.")
        previous_date = stamp

        sources = []
        for item in card.findall(".//section[@class='impact-sources']/ul/li"):
            link = item.find("a")
            source_title = element_text(link)
            note = element_text(item).removeprefix(source_title).strip()
            sources.append(
                {
                    "title": source_title,
                    "url": impact_link_url(link),
                    "note": note.removeprefix("—").strip(),
                }
            )

        figures = []
        for figure in card.findall(".//figure[@class='impact-figure']"):
            image = figure.find("a/img")
            if image is None:
                raise ValueError(f"Impact card {slug!r} has a figure without a linked image.")
            image_url = image.get("src", "")
            image_path = public_file(site_root, image_url)
            if not (
                image_url.startswith("/img/")
                and image_path.is_relative_to(site_root / "img")
                and image_path.is_file()
            ):
                raise ValueError(f"Impact card {slug!r} requires a public image: {image_url!r}")
            figures.append(
                {
                    "url": image_url,
                    "alt": image.get("alt", ""),
                    "caption": element_text(figure.find("figcaption")),
                    "source_url": impact_link_url(figure.find("a")),
                    "caption_links": [
                        {"title": element_text(link), "url": impact_link_url(link)}
                        for link in figure.findall("figcaption/a")
                    ],
                }
            )

        related_works = []
        for pill in card.findall(".//a[@class='impact-paper-pill']"):
            url = impact_link_url(pill)
            matches = work_ids.get(citation_key(url), set())
            if len(matches) != 1:
                raise ValueError(
                    f"Impact card {slug!r}: expected one Work for {url!r}, found {sorted(matches)}"
                )
            related_works.append(
                {
                    "id": next(iter(matches)),
                    "label": element_text(pill),
                    "citation": pill.get("title", ""),
                    "citation_url": url,
                }
            )

        if not sources or not related_works:
            raise ValueError(f"Impact card {slug!r} requires sources and related works.")
        objects.append(
            {
                "id": f"impact:{slug}",
                "kind": "impact",
                "label": title,
                "description": description,
                "content": description,
                "url": f"/impact/{slug}",
                "route": ("impact", slug),
                "properties": {
                    "date": stamp,
                    "sources": sources,
                    "figures": figures,
                    "related_works": related_works,
                },
                "identifiers": [],
            }
        )
    return objects


def question_objects(root: Path, works: dict[str, dict]) -> list[dict]:
    """Build the reader's cards and API records from the same reviewed answers."""
    records = []
    seen = set()
    for position, card in enumerate(json.loads((root / "db/questions.json").read_text())):
        slug = card["slug"]
        title, answer = card["question"].strip(), card["answer"].strip()
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug) or slug in seen:
            raise ValueError(f"Invalid or duplicate question slug: {slug!r}")
        seen.add(slug)
        work = works.get(card["work_id"])
        if not (title.endswith("?") and answer and work and card["sources"]):
            raise ValueError(f"Question {slug!r} needs a question, answer, indexed Work and primary source.")
        sources = []
        for source in card["sources"]:
            label, url = source["title"].strip(), source["url"].strip()
            parts = urlsplit(url)
            if not label or parts.scheme != "https" or not parts.hostname:
                raise ValueError(f"Question {slug!r} needs a labeled HTTPS source.")
            sources.append({"title": label, "url": url})
        records.append({
            "id": f"question:{slug}", "kind": "question", "label": title,
            "description": answer, "content": "", "url": f"/question/{slug}",
            "route": ("question", slug), "identifiers": [],
            "properties": {
                "position": position,
                "updated": modified("question", card.get("updated")),
                "sources": sources,
                "related_works": [{"id": work["id"], "label": work["label"], "url": work["url"]}],
            },
        })
    return records


def site_content_objects(site_root: Path | None, graph_objects: list[dict], works: dict[str, dict]) -> list[dict]:
    if site_root is None:
        return []
    root = site_root.resolve()
    guide = GuideParser()
    guide.feed((root / "tools.html").read_text())
    guide.close()
    if not (guide.title and guide.description and guide.text()):
        raise ValueError("tools.html must have a visible titled guide and a meta description.")
    return [
        {"id": "guide:tools", "kind": "guide", "label": guide.title.strip(),
         "description": guide.description, "content": guide.text(), "url": "/tools.html",
         "properties": {"updated": modified("guide")}, "identifiers": []},
        *published_post_objects(root),
        *curated_link_objects(root),
        *quote_objects(root),
        *published_impact_objects(root, graph_objects),
        *question_objects(root, works),
    ]


SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE metadata (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE TABLE objects (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  label TEXT NOT NULL,
  description TEXT NOT NULL,
  content TEXT NOT NULL,
  url TEXT NOT NULL,
  properties TEXT NOT NULL
);

CREATE TABLE identifiers (
  object_id TEXT NOT NULL REFERENCES objects(id) ON DELETE CASCADE,
  namespace TEXT NOT NULL,
  value TEXT NOT NULL,
  PRIMARY KEY (object_id, namespace, value)
);

CREATE TABLE connections (
  id TEXT PRIMARY KEY,
  source_id TEXT NOT NULL REFERENCES objects(id),
  target_id TEXT NOT NULL REFERENCES objects(id),
  statement TEXT NOT NULL,
  properties TEXT NOT NULL
);

CREATE TABLE sources (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  label TEXT NOT NULL,
  locator TEXT NOT NULL,
  properties TEXT NOT NULL
);

CREATE TABLE evidence (
  connection_id TEXT NOT NULL REFERENCES connections(id) ON DELETE CASCADE,
  position INTEGER NOT NULL,
  source_id TEXT NOT NULL,
  literal TEXT NOT NULL,
  properties TEXT NOT NULL,
  PRIMARY KEY (connection_id, position)
);

CREATE TABLE routes (
  path TEXT PRIMARY KEY,
  route_kind TEXT NOT NULL,
  slug TEXT NOT NULL,
  object_id TEXT NOT NULL UNIQUE REFERENCES objects(id) ON DELETE CASCADE
);
CREATE TABLE catalog_aliases (
  old_id TEXT PRIMARY KEY, old_path TEXT NOT NULL UNIQUE,
  object_id TEXT NOT NULL REFERENCES objects(id)
);

CREATE INDEX objects_kind_label_idx ON objects(kind, label COLLATE NOCASE, id);
CREATE INDEX objects_url_idx ON objects(url);
CREATE INDEX identifiers_lookup_idx ON identifiers(namespace, value);
CREATE INDEX identifiers_value_idx ON identifiers(value COLLATE NOCASE, object_id);
CREATE INDEX connections_source_idx ON connections(source_id);
CREATE INDEX connections_target_idx ON connections(target_id);
CREATE INDEX evidence_connection_idx ON evidence(connection_id);
CREATE INDEX routes_object_idx ON routes(object_id);

CREATE VIRTUAL TABLE search_fts USING fts5(
  object_id UNINDEXED,
  kind UNINDEXED,
  label,
  description,
  content,
  identifiers
);
"""


def build(
    source_path: Path,
    output_path: Path,
    site_root: Path | None = None,
) -> None:
    graph = json.loads(source_path.read_text())
    original_routes = route_candidates(graph.get("objects", []))
    merged = apply_bibliography(graph, site_root)
    project_records(graph)
    graph_objects = graph.get("objects", [])
    # New versions often have the exact same title as an older version. Never
    # displace a published URL merely because this catalog acquired a namesake.
    routes = {k: v for k, v in original_routes.items() if k not in merged}
    occupied = set(original_routes.values())
    for key, (kind, base) in route_candidates(graph_objects).items():
        if key in routes:
            continue
        name = base
        if (kind, name) in occupied:
            name = f"{base[:MAX_SLUG_LENGTH-9].rstrip('-')}-{short_hash(key)}"
        if (kind, name) in occupied:
            raise ValueError(f"Ambiguous new route for {key}")
        routes[key] = kind, name
        occupied.add((kind, name))
    figures_by_work = work_figures(site_root, graph_objects)
    # Some catalog summaries describe the whole Work rather than any one
    # version (in particular, the newest version may just be a correction).
    catalog = site_root / "db" / "publications.json" if site_root else None
    work_summaries = {
        item["summary_for"]: item["summary"]
        for item in (json.loads(catalog.read_text()) if catalog and catalog.is_file() else [])
        if "summary_for" in item
    }
    public_objects = []

    for obj in graph_objects:
        label = str(obj.get("label") or "")
        description = (
            ""
            if obj["kind"] == "source_document"
            else str(obj.get("description") or "")
        )
        if obj["kind"] == "work" and obj["id"] in work_summaries:
            description = work_summaries.pop(obj["id"])
        properties = obj.get("properties") or {}
        public_properties = public_graph_properties(obj)
        if figures := figures_by_work.get(obj["id"]):
            public_properties["figures"] = figures
        route = routes.get(obj["id"])
        url = f"/{route[0]}/{route[1]}" if route else ""
        public_objects.append(
            {
                "id": obj["id"],
                "kind": obj["kind"],
                "label": label,
                "description": description,
                "content": "" if obj["kind"] == "source_document" else description or label,
                "url": url,
                "properties": public_properties,
                "identifiers": properties.get("identifiers") or [],
                "route": route,
            }
        )

    if work_summaries:
        raise ValueError(f"Catalog summary refers to an unknown Work: {list(work_summaries)}")
    link_authors(public_objects, graph.get("connections", []))
    works = {obj["id"]: obj for obj in public_objects if obj["kind"] == "work"}
    authored = {
        "work:" + slugify(item["title"].replace("&", " and "))
        for item in (json.loads(catalog.read_text()) if catalog and catalog.is_file() else [])
    }
    publications = {o["id"]: o for o in public_objects if o["kind"] == "publication"}
    for wid in authored:
        work = works[wid]
        for vid, bibtex in version_citations(site_root, work).items():
            version = publications[vid]
            if version["properties"]["work_id"] != wid:
                raise ValueError(f"Wrong Work for citation {vid}")
            version["properties"]["bibtex"] = bibtex
            if version["properties"].get("resource_type") == "dataset" and not version["description"]:
                version["description"] = work["description"]
                version["content"] = work["description"]
    content_objects = site_content_objects(site_root, graph_objects, works)
    public_objects.extend(content_objects)
    enrich_catalog(site_root, public_objects, works)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = output_path.with_suffix(f"{output_path.suffix}.tmp")
    temporary_path.unlink(missing_ok=True)

    connection = sqlite3.connect(temporary_path)
    try:
        connection.executescript(SCHEMA)
        exports = documents(public_objects, authored)
        exports["/graph.jsonld"] = research_graph(public_objects, authored, graph["connections"], ORIGIN)
        for path, value in exports.items():
            raw = value.encode()
            assets = [(path, value), (path + ":etag", hashlib.sha256(raw).hexdigest())]
            if len(raw) >= 1024:
                encoded = gzip.compress(raw, compresslevel=6, mtime=0)
                assets.extend([(path + ":gzip", encoded), (path + ":gzip:etag", hashlib.sha256(encoded).hexdigest())])
            connection.executemany("INSERT INTO metadata VALUES (?, ?)", assets)
        connection.execute(
            "INSERT INTO metadata(key, value) VALUES (?, ?)",
            ("schema_version", "site-index-v2"),
        )
        connection.execute(
            "INSERT INTO metadata(key, value) VALUES (?, ?)",
            ("source_schema_version", str(graph.get("schema_version", ""))),
        )

        for obj in public_objects:
            connection.execute(
                "INSERT INTO objects VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    obj["id"],
                    obj["kind"],
                    obj["label"],
                    obj["description"],
                    obj["content"],
                    obj["url"],
                    json_text(obj.get("properties")),
                ),
            )
            public_identifiers = []
            for identifier in obj.get("identifiers") or []:
                namespace = str(identifier.get("namespace") or "")
                value = str(identifier.get("value") or "")
                if namespace and namespace != "local" and value:
                    public_identifiers.append(value)
                    connection.execute(
                        "INSERT OR IGNORE INTO identifiers VALUES (?, ?, ?)",
                        (obj["id"], namespace, value),
                    )
            if obj.get("route"):
                route_kind, slug = obj["route"]
                connection.execute(
                    "INSERT INTO routes VALUES (?, ?, ?, ?)",
                    (f"/{route_kind}/{slug}", route_kind, slug, obj["id"]),
                )
            connection.execute(
                "INSERT INTO search_fts VALUES (?, ?, ?, ?, ?, ?)",
                (
                    obj["id"],
                    obj["kind"],
                    obj["label"],
                    obj["description"],
                    " ".join(filter(None, [obj["content"], obj.get("search_terms")])),
                    " ".join([obj["url"], *public_identifiers]),
                ),
            )

        for old, target in merged.items():
            old_path = "/" + "/".join(original_routes[old])
            connection.execute("INSERT INTO catalog_aliases VALUES (?, ?, ?)", (old, old_path, target))
        for source in graph.get("sources", []):
            connection.execute(
                "INSERT INTO sources VALUES (?, ?, ?, ?, ?)",
                (
                    source["id"],
                    str(source.get("kind") or ""),
                    str(source.get("label") or ""),
                    "",
                    json_text(
                        {
                            "document_id": source.get("properties", {}).get(
                                "document_id"
                            )
                        }
                        if source.get("properties", {}).get("document_id")
                        else {}
                    ),
                ),
            )

        for edge in graph.get("connections", []):
            connection.execute(
                "INSERT INTO connections VALUES (?, ?, ?, ?, ?)",
                (
                    edge["id"],
                    edge["source"],
                    edge["target"],
                    str(edge.get("statement") or ""),
                    "{}",
                ),
            )
            for position, item in enumerate(edge.get("evidence") or []):
                connection.execute(
                    "INSERT INTO evidence VALUES (?, ?, ?, ?, ?)",
                    (
                        edge["id"],
                        position,
                        str(item.get("source") or ""),
                        str(item.get("span") or ""),
                        json_text(
                            {
                                "document_id": item.get("properties", {}).get(
                                    "document_id"
                                )
                            }
                            if item.get("properties", {}).get("document_id")
                            else {}
                        ),
                    ),
                )

        connection.commit()
        route_count = connection.execute("SELECT COUNT(*) FROM routes").fetchone()[0]
        connection.execute("PRAGMA optimize")
        connection.commit()
    finally:
        connection.close()

    temporary_path.replace(output_path)
    print(
        f"Built {output_path} with {len(public_objects)} objects "
        f"({len(graph_objects)} scientific and {len(public_objects)-len(graph_objects)} site content), "
        f"{len(graph.get('connections', []))} connections, and {route_count} routes."
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=Path("db/resource-index.json"))
    parser.add_argument("--output", type=Path, default=Path("build/site-index.sqlite"))
    parser.add_argument("--site-root", type=Path, default=Path("."))
    args = parser.parse_args()
    build(args.source, args.output, args.site_root)


if __name__ == "__main__":
    main()
