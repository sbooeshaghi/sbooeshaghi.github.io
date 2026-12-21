"""Read-only HTTP application for sina.bio."""

from __future__ import annotations

import gzip
import json
import os
import re
import sqlite3
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timezone
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlencode, urljoin

from flask import Flask, Response, abort, g, jsonify, redirect, render_template, request, send_from_directory
from markupsafe import Markup

from .api_description import description as api_description
from . import discovery_admin as discovery
from . import public_stats
from .impact_discovery import render_impact_page
from .catalog_search import ranked
from .object_discovery import render_object_page
from .research_links import link_tools, tool_paths
from .site_navigation import site_header
from .work_discovery import render_rich_work, render_works, selected_works


ROOT = Path(os.environ.get("SITE_ROOT", Path(__file__).resolve().parents[1])).resolve()
DATABASE = Path(os.environ.get("SITE_DATABASE", ROOT / "build" / "site-index.sqlite")).resolve()
SITE_ORIGIN = os.environ.get("SITE_ORIGIN", "https://sina.bio").rstrip("/")
COLLECTIONS = {"/blog.html": ("post",), "/impact.html": ("impact",), "/questions.html": ("question",),
               "/publications.html": ("work",), "/links.html": ("link", "quote"), "/software": ("software",)}
PUBLIC_KINDS = {
    "work",
    "publication",
    "person",
    "result",
    "claim",
    "software",
    "source_document",
    "post",
    "link",
    "quote",
    "impact",
    "guide",
    "question",
}
ROUTE_KIND_TO_OBJECT_KIND = {
    "work": "work",
    "publication": "publication",
    "author": "person",
    "result": "result",
    "claim": "claim",
    "software": "software",
    "source": "source_document",
    "impact": "impact",
    "question": "question",
}
KIND_ORDER = {
    kind: position
    for position, kind in enumerate(
        [
            "work",
            "publication",
            "person",
            "result",
            "claim",
            "software",
            "source_document",
            "post",
            "link",
            "quote",
            "impact",
            "guide",
            "question",
        ]
    )
}
CONNECTION_KIND_ORDER_SQL = "CASE neighbor.kind " + " ".join(
    f"WHEN '{kind}' THEN {position}" for kind, position in KIND_ORDER.items()
) + " ELSE 999 END"


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    if not DATABASE.is_file():
        raise RuntimeError(f"Website database not found: {DATABASE}")
    database = sqlite3.connect(f"file:{DATABASE}?mode=ro&immutable=1", uri=True)
    database.row_factory = sqlite3.Row
    try:
        yield database
    finally:
        database.close()


def public_description(kind: str, label: str, description: str) -> str:
    if kind == "source_document":
        return "Source document retained for grounded evidence."
    return "" if description.strip() == label.strip() else description.strip()


def absolute_url(value: str) -> str:
    if value.startswith(("http://", "https://")):
        return value
    return urljoin(f"{SITE_ORIGIN}/", value.lstrip("/"))


def search_payload(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "kind": row["kind"],
        "title": row["label"],
        "description": public_description(
            row["kind"], row["label"], row["description"]
        ),
        "url": absolute_url(row["url"]),
    }


def markdown_inline(value: object) -> str:
    """Return a value that is safe and compact in Markdown prose."""

    return (
        " ".join(str(value or "").split())
        .replace("\\", "\\\\")
        .replace("[", "\\[")
        .replace("]", "\\]")
    )


def markdown_response(value: str) -> Response:
    return Response(
        f"{value.rstrip()}\n",
        content_type="text/markdown; charset=utf-8",
    )


def requested_representation() -> str:
    explicit = request.args.get("format", "").strip().lower()
    if explicit in {"markdown", "md"}:
        return "markdown"
    if explicit == "json":
        return "json"
    if explicit:
        raise ValueError("Unknown format. Use 'json' or 'markdown'.")
    best = request.accept_mimetypes.best_match(
        ["application/json", "text/markdown"], default="application/json"
    )
    return "markdown" if best == "text/markdown" else "json"


def api_url(path: str, **updates: object) -> str:
    parameters = request.args.to_dict(flat=False)
    for key, value in updates.items():
        if value is None:
            parameters.pop(key, None)
        elif isinstance(value, (list, tuple)):
            parameters[key] = [str(item) for item in value]
        else:
            parameters[key] = [str(value)]
    query = urlencode(parameters, doseq=True)
    return f"{SITE_ORIGIN}{path}{f'?{query}' if query else ''}"


def search_markdown(
    items: list[dict],
    *,
    query: str,
    kind: str,
    limit: int,
    offset: int,
    total: int,
    scope: str = "",
    match_mode: str = "",
) -> str:
    lines = [
        "---",
        'title: "sina.bio search"',
        f"query: {json.dumps(query, ensure_ascii=False)}",
        f"kind: {json.dumps(kind, ensure_ascii=False)}",
        f"limit: {limit}",
        f"offset: {offset}",
        f"total: {total}",
        "---",
        "",
        "# sina.bio search",
        "",
    ]
    if items:
        lines.append(f"Showing {offset + 1}–{offset + len(items)} of {total} objects.")
        if match_mode == "partial":
            lines.append("Partial word matches; fetch the record and its sources before citing it.")
    elif total:
        lines.append(f"No objects on this page; the collection has {total} total.")
    else:
        lines.append("No matching objects.")

    for item in items:
        fetch_parameters = urlencode({"id": item["id"], "format": "markdown"})
        fetch_url = f"{SITE_ORIGIN}/api/fetch?{fetch_parameters}"
        lines.extend(["", f"## {markdown_inline(item['title'])}", ""])
        if item["description"]:
            lines.extend([markdown_inline(item["description"]), ""])
        lines.extend(
            [
                f"- ID: `{item['id']}`",
                f"- Kind: `{item['kind']}`",
                f"- URL: <{item['url']}>",
                f"- Fetch: <{fetch_url}>",
            ]
        )

    next_offset = offset + len(items)
    if next_offset < total:
        next_url = api_url(
            "/api/search",
            kind=kind or None, scope=scope or None,
            offset=next_offset,
            limit=limit,
            format="markdown",
        )
        lines.extend(["", f"Next page: <{next_url}>"])
    return "\n".join(lines)


def fetch_markdown(payload: dict) -> str:
    obj = payload["object"]
    connections = payload["connections"]
    lines = [
        "---",
        f"id: {json.dumps(obj['id'], ensure_ascii=False)}",
        f"kind: {json.dumps(obj['kind'], ensure_ascii=False)}",
        f"title: {json.dumps(obj['title'], ensure_ascii=False)}",
        f"description: {json.dumps(obj['description'], ensure_ascii=False)}",
        f"url: {json.dumps(obj['url'], ensure_ascii=False)}",
        "---",
        "",
        f"# {markdown_inline(obj['title'])}",
    ]
    if obj["description"]:
        lines.extend(["", markdown_inline(obj["description"])])
    if obj["text"] and obj["text"] != obj["description"]:
        lines.extend(["", "## Content", "", obj["text"].strip()])
    if obj["kind"] == "question":
        lines.extend(["", "## Sources", ""])
        for source in obj["metadata"]["sources"]:
            lines.append(f"- [{markdown_inline(source['title'])}]({source['url']})")
        for work in obj["metadata"]["related_works"]:
            lines.append(f"- Work: [{markdown_inline(work['label'])}]({work['url']})")
    elif guide := obj["metadata"].get("guide"):
        lines.extend(["", "## Use and citation", "", guide["question"],
                      f"- [Task guide]({guide['guide_url']})",
                      f"- [{guide['citation']['label']}]({guide['citation']['url']})"])
        if work := guide.get("work"):
            lines.append(f"- {guide['relationship']}: [{work['label']}]({work['url']})")
        if guide.get("documentation"):
            lines.append(f"- [{guide.get('documentation_label', 'Documentation')}]({guide['documentation']})")
        if guide.get("implementation"):
            lines.append(f"- [{guide.get('source_label', 'Source code')}]({guide['implementation']})")
        if guide.get("examples"):
            lines.append(f"- [Examples]({guide['examples']})")
        for record in [*guide.get("questions", []), *([guide["impact"]] if "impact" in guide else [])]:
            lines.append(f"- [{markdown_inline(record['label'])}]({record['url']})")
    elif obj["kind"] == "work":
        meta = obj["metadata"]
        for key, heading in (("questions","Questions answered"), ("impacts","Documented downstream uses")):
            if meta.get(key):
                lines.extend(["", "## " + heading, ""])
                lines.extend(f"- [{markdown_inline(r['label'])}]({r['url']})" for r in meta[key])
        if meta.get("figures"):
            lines.extend(["", "## Figures", ""])
            for f in meta["figures"]:
                lines.append(f"- [{f['label']}]({f['url']}) — {f['caption']} "
                             f"[Source]({f['source_url']}) · {f['credit']} · [License]({f['license_url']})")
        if meta.get("version_ids"):
            lines.extend(["", "## Publication versions", ""])
            for v in meta["version_ids"]:
                lines.append(f"- [{v}]({SITE_ORIGIN}/api/fetch?{urlencode({'id':v,'format':'markdown'})})")
    elif obj["kind"] == "impact":
        meta = obj["metadata"]
        lines.extend(["", "Date of downstream use: " + meta["date"]])
        if meta.get("updated"):
            lines.append(f"Documented: {meta['documented']}; last updated: {meta['updated']}.")
        lines.extend(["", "## Sources", ""])
        for src in meta["sources"]:
            lines.append(f"- [{markdown_inline(src['title'])}]({src['url']}) {src.get('note','')}".rstrip())
        for f in meta["figures"]:
            lines.append(f"- [Figure]({f['url']}) — {f['caption']} [Original]({f['source_url']})")
            lines.extend(f"  - [{link['title']}]({link['url']})" for link in f["caption_links"])
        lines.extend(["", "## Related research", ""])
        for w in meta["related_works"]:
            lines.append(f"- [{markdown_inline(w['label'])}]({w['url']}) · [Cited version]({w['citation_url']})")
    elif obj["metadata"]:
        metadata = obj["metadata"].copy()
        if citation := metadata.pop("bibtex", None):
            lines.extend(["", "## BibTeX", "", "```bibtex", citation.rstrip(), "```"])
        lines.extend(
            [
                "",
                "## Metadata",
                "",
                "```json",
                json.dumps(
                    metadata, indent=2, ensure_ascii=False, sort_keys=True
                ),
                "```",
            ]
        )
    if obj["identifiers"]:
        lines.extend(["", "## Identifiers", ""])
        for identifier in obj["identifiers"]:
            lines.append(
                f"- `{identifier['namespace']}`: "
                f"{markdown_inline(identifier['value'])}"
            )

    total = connections["total"]
    items = connections["items"]
    lines.extend(["", f"## Connections ({total})"])
    if not items:
        message = "No connections on this page." if total else "No indexed connections."
        lines.extend(["", message])
    for connection in items:
        related = connection["object"]
        lines.extend(
            [
                "",
                f"### {markdown_inline(related['title'])}",
                "",
                f"- ID: `{related['id']}`",
                f"- Kind: `{related['kind']}`",
                f"- Direction: `{connection['direction']}`",
                f"- URL: <{related['url']}>",
            ]
        )
        if connection["statement"]:
            lines.extend(["", markdown_inline(connection["statement"])])
        for evidence in connection["evidence"]:
            span = "\n> ".join(evidence["span"].splitlines())
            lines.extend(["", f"> {span}"])
            source = evidence.get("source")
            if source:
                source_text = markdown_inline(source.get("title") or source.get("id"))
                if source.get("url"):
                    source_text = f"{source_text} — <{source['url']}>"
                lines.extend(["", f"Source: {source_text}"])

    next_offset = connections["offset"] + len(items)
    if next_offset < total:
        next_url = api_url(
            "/api/fetch",
            id=obj["id"],
            offset=next_offset,
            limit=connections["limit"],
            format="markdown",
        )
        lines.extend(["", f"Next connections: <{next_url}>"])
    return "\n".join(lines)


def fetched_object_payload(row: sqlite3.Row, identifiers: list[dict]) -> dict:
    metadata = json.loads(row["properties"] or "{}")
    if row["kind"] == "publication":
        for author in metadata.get("authors") or []:
            if author.get("profile"):
                author["profile"] = absolute_url(author["profile"])
    if row["kind"] in {"impact", "work"}:
        for figure in metadata.get("figures", []):
            figure["url"] = absolute_url(figure["url"])
    if row["kind"] == "work":
        for key in ("questions", "impacts"):
            for item in metadata.get(key, []):
                item["url"] = absolute_url(item["url"])
    if row["kind"] in {"question", "impact"}:
        for work in metadata["related_works"]:
            if "url" in work:
                work["url"] = absolute_url(work["url"])
    if guide := metadata.get("guide"):
        guide["guide_url"] = absolute_url(guide["guide_url"])
        for item in [guide.get("work"), *guide.get("questions", []), guide.get("impact")]:
            if item:
                item["url"] = absolute_url(item["url"])
    return {
        **search_payload(row),
        "text": row["content"],
        "metadata": metadata,
        "identifiers": identifiers,
    }


def identifiers_for(database: sqlite3.Connection, object_ids: list[str]) -> dict[str, list[dict]]:
    if not object_ids:
        return {}
    placeholders = ",".join("?" for _ in object_ids)
    rows = database.execute(
        f"""
        SELECT object_id, namespace, value
        FROM identifiers
        WHERE object_id IN ({placeholders}) AND namespace != 'local'
        ORDER BY namespace, value
        """,
        object_ids,
    ).fetchall()
    grouped: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        grouped[row["object_id"]].append(
            {"namespace": row["namespace"], "value": row["value"]}
        )
    return grouped


def object_payload(row: sqlite3.Row, identifiers: list[dict] | None = None) -> dict:
    return {
        "kind": row["kind"],
        "label": row["label"],
        "description": public_description(row["kind"], row["label"], row["description"]),
        "identifiers": identifiers or [],
        "path": row["path"],
    }


def route_row(database: sqlite3.Connection, route_kind: str, slug: str) -> sqlite3.Row | None:
    return database.execute(
        """
        SELECT o.id, o.kind, o.label, o.description, o.properties, r.path
        FROM routes r JOIN objects o ON o.id = r.object_id
        WHERE r.path = COALESCE(
            (SELECT canonical.path FROM catalog_aliases a JOIN routes canonical
             ON canonical.object_id = a.object_id WHERE a.old_path = ?), ?)
        """,
        (f"/{route_kind}/{slug}", f"/{route_kind}/{slug}"),
    ).fetchone()


def relation_counts(database: sqlite3.Connection, object_id: str) -> dict[str, int]:
    rows = database.execute(
        """
        SELECT neighbor.kind, COUNT(*) AS count
        FROM connections edge
        JOIN objects neighbor ON neighbor.id = CASE
          WHEN edge.source_id = ? THEN edge.target_id
          ELSE edge.source_id
        END
        WHERE edge.source_id = ? OR edge.target_id = ?
        GROUP BY neighbor.kind
        """,
        (object_id, object_id, object_id),
    ).fetchall()
    return {row["kind"]: row["count"] for row in rows if row["kind"] in PUBLIC_KINDS}


def evidence_for(database: sqlite3.Connection, connection_ids: list[str]) -> dict[str, list[dict]]:
    if not connection_ids:
        return {}
    placeholders = ",".join("?" for _ in connection_ids)
    rows = database.execute(
        f"""
        SELECT
          evidence.connection_id,
          evidence.position,
          evidence.literal,
          evidence.source_id,
          evidence.properties AS evidence_properties,
          sources.label AS source_label,
          sources.properties AS source_properties
        FROM evidence
        LEFT JOIN sources ON sources.id = evidence.source_id
        WHERE evidence.connection_id IN ({placeholders})
        ORDER BY evidence.connection_id, evidence.position
        """,
        connection_ids,
    ).fetchall()

    document_ids: set[str] = set()
    prepared = []
    for row in rows:
        evidence_properties = json.loads(row["evidence_properties"] or "{}")
        source_properties = json.loads(row["source_properties"] or "{}")
        document_id = evidence_properties.get("document_id") or source_properties.get("document_id")
        if document_id:
            document_ids.add(document_id)
        prepared.append((row, document_id))

    source_routes = {}
    if document_ids:
        placeholders = ",".join("?" for _ in document_ids)
        route_rows = database.execute(
            f"""
            SELECT routes.object_id, routes.path, objects.label
            FROM routes JOIN objects ON objects.id = routes.object_id
            WHERE routes.object_id IN ({placeholders})
            """,
            sorted(document_ids),
        ).fetchall()
        source_routes = {
            row["object_id"]: {
                "id": row["object_id"],
                "title": row["label"],
                "label": row["label"],
                "url": absolute_url(row["path"]),
                "path": row["path"],
            }
            for row in route_rows
        }

    grouped: dict[str, list[dict]] = defaultdict(list)
    for row, document_id in prepared:
        source = source_routes.get(document_id)
        if not source and row["source_label"]:
            source = {
                "title": row["source_label"],
                "label": row["source_label"],
                "url": "",
                "path": "",
            }
        grouped[row["connection_id"]].append(
            {"span": row["literal"], "source": source}
        )
    return grouped


def connections_for(
    database: sqlite3.Connection,
    object_id: str,
    limit: int,
    offset: int,
) -> tuple[list[dict], int]:
    total = database.execute(
        """
        SELECT COUNT(*)
        FROM connections
        WHERE source_id = ? OR target_id = ?
        """,
        (object_id, object_id),
    ).fetchone()[0]
    rows = database.execute(
        f"""
        SELECT
          edge.id AS connection_id,
          edge.source_id,
          edge.target_id,
          edge.statement,
          neighbor.id,
          neighbor.kind,
          neighbor.label,
          neighbor.description,
          neighbor.url
        FROM connections edge
        JOIN objects neighbor ON neighbor.id = CASE
          WHEN edge.source_id = ? THEN edge.target_id
          ELSE edge.source_id
        END
        WHERE edge.source_id = ? OR edge.target_id = ?
        ORDER BY {CONNECTION_KIND_ORDER_SQL}, neighbor.label COLLATE NOCASE, edge.id
        LIMIT ? OFFSET ?
        """,
        (object_id, object_id, object_id, limit, offset),
    ).fetchall()
    evidence = evidence_for(database, [row["connection_id"] for row in rows])
    items = []
    for row in rows:
        public_evidence = []
        for item in evidence.get(row["connection_id"], []):
            source = item.get("source")
            public_source = None
            if source:
                public_source = {
                    key: value
                    for key, value in {
                        "id": source.get("id"),
                        "title": source.get("title") or source.get("label"),
                        "url": source.get("url"),
                    }.items()
                    if value
                }
            public_evidence.append({"span": item["span"], "source": public_source})
        items.append(
            {
                "id": row["connection_id"],
                "direction": (
                    "outgoing" if row["source_id"] == object_id else "incoming"
                ),
                "object": search_payload(row),
                "statement": row["statement"],
                "evidence": public_evidence,
            }
        )
    return items, total


def create_app() -> Flask:
    app = Flask(__name__, static_folder=None)

    @lru_cache(maxsize=1)
    def traffic_catalog():
        # The deployed index is immutable. Never cache a user-supplied URL.
        paths = discovery.PAGES | {"/api/search", "/api/fetch", "/api/stats"}
        with connect() as db:
            paths.update(row[0] for row in db.execute("SELECT url FROM objects WHERE url GLOB '/*'"))
            works = {"/work/" + row[0][5:]: row[1] for row in db.execute(
                "SELECT id, url FROM objects WHERE kind='work' AND id NOT LIKE 'work:citing:%'")}
        return paths, works

    @app.context_processor
    def navigation():
        return {"site_header": Markup(site_header(ROOT, request.path))}

    def is_record_path():
        prefix = request.path.split("/", 2)[1]
        return (prefix in ROUTE_KIND_TO_OBJECT_KIND or request.path == "/tools.html"
                or (prefix == "posts" and request.path.endswith(".html")))

    @app.before_request
    def negotiate_record():
        if request.host.split(":", 1)[0].lower() == "www.sina.bio" or request.path == "/index.html":
            path = "/" if request.path == "/index.html" else request.path
            query = request.query_string.decode("latin-1")
            return redirect(SITE_ORIGIN + path + ("?" + query if query else ""), code=308)
        kinds = COLLECTIONS.get(request.path)
        if request.method not in {"GET", "HEAD"} or (request.path not in {"/", "/stats"} and not kinds and not is_record_path()):
            return None
        # One rule for the front door, collections and records. Wildcard
        # clients get HTML, and queryable alternates work without custom headers.
        g.traffic_negotiable = True
        formats = {"html": "text/html", "markdown": "text/markdown", "md": "text/markdown", "json": "application/json"}
        fmt = request.args.get("format", "").lower()
        if fmt and fmt not in formats:
            return jsonify({"error":"Unknown format. Use html, json or markdown."}), 400
        preferred = formats.get(fmt) or request.accept_mimetypes.best_match(
            ["text/html", "text/markdown", "application/json"], default="text/html")
        if preferred == "text/html":
            return None
        if request.path == "/stats":
            return site_stats(preferred)
        if request.path == "/":
            if preferred == "text/markdown":
                return markdown_response((ROOT / "llms.txt").read_text())
            if preferred == "application/json":
                return jsonify({"name": "A. Sina Booeshaghi", "url": SITE_ORIGIN + "/",
                                "profile": absolute_url("/author/a-sina-booeshaghi"), "guide": absolute_url("/llms.txt"),
                                "tools": absolute_url("/tools.html"), "sitemap": absolute_url("/sitemap.xml"),
                                "traffic": absolute_url("/stats?format=json"),
                                "openapi": absolute_url("/openapi.json"),
                                "graph": absolute_url("/graph.jsonld"),
                                "search": absolute_url("/api/search"), "fetch": absolute_url("/api/fetch"),
                                "collections": [{"url": absolute_url(path), "kinds": kinds}
                                                for path, kinds in COLLECTIONS.items()]})
        if kinds:
            if len(kinds) == 1:
                return search(kinds[0], "authored" if kinds[0] == "work" else "",
                              "markdown" if preferred == "text/markdown" else "json")
            collections = [{"kind": k, "url": f"{SITE_ORIGIN}/api/search?kind={k}"} for k in kinds]
            if preferred == "text/markdown":
                return markdown_response("# Links and quotes\n\n" + "\n".join(
                    f"- [{c['kind']}]({c['url']}&format=markdown)" for c in collections))
            return jsonify({"collections": collections})
        with connect() as database:
            row = database.execute("SELECT id FROM objects WHERE url = ?", (request.path,)).fetchone()
        if row:
            return fetch_record(row["id"], "markdown" if preferred == "text/markdown" else "json")
        return None

    @app.after_request
    def add_discovery_headers(response: Response) -> Response:
        links = []
        if request.path in {"/", "/llms.txt"} or request.path.startswith("/api/"):
            links.append(f'<{SITE_ORIGIN}/openapi.json>; rel="service-desc"; type="application/json"')
        if request.path in {"/", "/stats"}:
            response.vary.add("Accept")
            canonical = SITE_ORIGIN + request.path
            if request.path == "/stats" and response.status_code == 200 and "month" in request.args:
                canonical += "?" + urlencode({"month": request.args["month"]})
            links.append(f'<{canonical}>; rel="canonical"')
            for fmt, mime in (("json", "application/json"), ("markdown", "text/markdown")):
                sep = "&" if "?" in canonical else "?"
                links.append(f'<{canonical}{sep}format={fmt}>; rel="alternate"; type="{mime}"')
        if request.path in COLLECTIONS:
            response.vary.add("Accept")
            for k in COLLECTIONS[request.path]:
                catalog = f"{SITE_ORIGIN}/api/search?kind={k}" + ("&scope=authored" if k == "work" else "")
                for fmt, mime in (("json","application/json"),("markdown","text/markdown")):
                    links.append(f'<{catalog}&format={fmt}>; rel="alternate"; type="{mime}"')
        is_agent_entrypoint = request.path.startswith("/api/") or (
            response.mimetype == "text/html"
        )
        if request.path != "/llms.txt" and (is_agent_entrypoint or is_record_path()):
            links.append(
                f'<{SITE_ORIGIN}/llms.txt>; rel="describedby"; '
                'type="text/plain"'
            )

        if is_record_path():
            response.vary.add("Accept")
        if request.path in {"/api/search", "/api/fetch"}:
            response.vary.add("Accept")
            if response.mimetype != "text/markdown":
                links.append(
                    f'<{api_url(request.path, format="markdown")}>; '
                    'rel="alternate"; type="text/markdown"'
                )
        elif (is_record_path() and request.path not in COLLECTIONS
              and response.mimetype == "text/html" and response.status_code == 200):
            try:
                with connect() as database:
                    row = database.execute(
                        "SELECT id FROM objects WHERE url = ? LIMIT 1",
                        (request.path,),
                    ).fetchone()
            except (RuntimeError, sqlite3.Error):
                row = None
            if row:
                links.append(f'<{absolute_url(request.path)}>; rel="canonical"')
                links.append(
                    f'<{SITE_ORIGIN}/api/fetch?{urlencode({"id": row["id"]})}>; '
                    'rel="alternate"; type="application/json"'
                )
                parameters = urlencode({"id": row["id"], "format": "markdown"})
                links.append(
                    f'<{SITE_ORIGIN}/api/fetch?{parameters}>; '
                    'rel="alternate"; type="text/markdown"'
                )

        if links:
            current = response.headers.get("Link")
            response.headers["Link"] = ", ".join(
                [*([] if current is None else [current]), *links]
            )
        # Compress text before the reverse proxy: its default gzip ETag suffix
        # otherwise never matches the origin's validator on the next request.
        if response.mimetype in {"text/html", "text/css", "text/javascript", "application/javascript", "text/plain"}:
            response.vary.add("Accept-Encoding")
            if response.status_code == 200 and response.direct_passthrough:
                response.direct_passthrough = False
                response.headers["Cache-Control"] = "public, max-age=300"
        if (request.method in {"GET", "HEAD"} and response.status_code == 200
                and request.path != "/healthz" and not response.direct_passthrough):
            if response.mimetype.startswith("text/") or response.mimetype in {
                    "application/javascript", "application/json", "application/xml", "application/atom+xml"}:
                response.vary.add("Accept-Encoding")
                if (not response.headers.get("Content-Encoding") and request.accept_encodings["gzip"] > 0
                        and (response.mimetype.startswith("text/") or len(response.get_data()) >= 1024)):
                    response.set_data(gzip.compress(response.get_data(), compresslevel=5, mtime=0))
                    response.headers["Content-Encoding"] = "gzip"
                    response.headers.pop("ETag", None)
                    response.headers.pop("Accept-Ranges", None)
            if not response.cache_control.max_age:
                response.cache_control.public = True
                response.cache_control.max_age = 60 if request.path == "/api/search" else 300
            response.add_etag()
            response.make_conditional(request)
        discovery.count_request(discovery.STATE, request, response.status_code,
                                response.mimetype, g.get("traffic_target"), catalog=traffic_catalog,
                                detail=g.get("traffic_detail", ""),
                                negotiable=g.get("traffic_negotiable") or request.endpoint in {"fetch", "search"})
        return response

    @app.get("/healthz")
    def health() -> tuple[dict, int]:
        try:
            with connect() as database:
                database.execute("SELECT 1").fetchone()
            return {"status": "ok"}, 200
        except (RuntimeError, sqlite3.Error):
            return {"status": "unavailable"}, 503

    @app.get("/openapi.json")
    def openapi():
        return jsonify(api_description(SITE_ORIGIN, PUBLIC_KINDS, ROUTE_KIND_TO_OBJECT_KIND))

    @app.get("/stats")
    def site_stats(preferred="text/html"):
        today = datetime.now(timezone.utc).date()
        month = request.args.get("month")
        with connect() as database:
            try:
                data = public_stats.report(discovery.STATE, database, selected_works(ROOT), today, month)
            except ValueError:
                abort(404)
        if data is None:
            abort(503)
        if preferred == "application/json":
            return jsonify(data)
        if preferred == "text/markdown":
            return markdown_response(public_stats.markdown(data, SITE_ORIGIN))

        months = {r["month"]: date.fromisoformat(r["month"] + "-01") for r in data["months"]}
        peak = max((n for r in data["months"] for k, n in r.items() if k != "month" and n), default=1)
        return render_template("stats.html", origin=SITE_ORIGIN, data=data, months=months,
                               note=public_stats.NOTE, sections=public_stats.SECTIONS,
                               started=public_stats.START, today=today, peak=peak,
                               first_report=public_stats.FIRST_REPORT)

    @app.get("/api/stats")
    def stats():
        with connect() as database:
            kinds = {
                row["kind"]: row["count"]
                for row in database.execute(
                    "SELECT kind, COUNT(*) AS count FROM objects GROUP BY kind"
                )
            }
            connections = database.execute("SELECT COUNT(*) FROM connections").fetchone()[0]
        return jsonify({"objects": kinds, "connections": connections})

    @app.get("/api/search")
    def search(collection_kind="", collection_scope="", negotiated=""):
        query = request.args.get("q", "").strip()
        requested_kind = collection_kind or request.args.get("kind", "").strip()
        object_kind = ROUTE_KIND_TO_OBJECT_KIND.get(requested_kind, requested_kind)
        scope = collection_scope or request.args.get("scope", "").strip()
        if scope and (scope != "authored" or object_kind != "work"):
            return jsonify({"error": "Use scope=authored with kind=work to search Sina's works."}), 400
        scope_filter = " AND o.id IN (SELECT value FROM json_each(?))" if scope else ""
        scope_args = [json.dumps(list(selected_works(ROOT)))] if scope else []
        if object_kind and object_kind not in PUBLIC_KINDS:
            return (
                jsonify(
                    {
                        "error": "Unknown object kind.",
                        "supported_kinds": sorted(PUBLIC_KINDS),
                    }
                ),
                400,
            )
        if not query and not object_kind:
            return (
                jsonify(
                    {
                        "error": "Provide q to search or kind to list a collection.",
                        "example": "/api/search?kind=post",
                    }
                ),
                400,
            )
        try:
            representation = negotiated or requested_representation()
        except ValueError as error:
            return jsonify({"error": str(error)}), 400

        requested_limit = request.args.get("limit", type=int)
        requested_offset = request.args.get("offset", type=int)
        limit = min(max(20 if requested_limit is None else requested_limit, 1), 50)
        offset = max(0 if requested_offset is None else requested_offset, 0)
        rows = []
        total = 0
        match_mode = ""

        with connect() as database:
            if query:
                rows, total, match_mode = ranked(database, query, object_kind, scope_filter, scope_args, limit, offset)
            else:
                total = database.execute(
                    f"SELECT COUNT(*) FROM objects o WHERE o.kind = ?{scope_filter}",
                    [object_kind, *scope_args],
                ).fetchone()[0]
                order_sql = "label COLLATE NOCASE, id"
                if object_kind in {"post", "impact"}:
                    order_sql = "COALESCE(json_extract(properties, '$.date'), '') DESC, " + order_sql
                elif object_kind == "question":
                    order_sql = "json_extract(properties, '$.position'), id"
                rows = database.execute(
                    f"""
                    SELECT id, kind, label, description, url
                    FROM objects o
                    WHERE o.kind = ?{scope_filter}
                    ORDER BY {order_sql}
                    LIMIT ? OFFSET ?
                    """,
                    [object_kind, *scope_args, limit, offset],
                ).fetchall()

        # Capture the operation and outcome, never the search terms.
        operation = ("Search" if total else "No results") if query else "List"
        g.traffic_detail = operation + " · " + (object_kind or "all kinds")
        items = [search_payload(row) for row in rows]
        payload = {
            "items": items,
            "limit": limit,
            "offset": offset,
            "total": total,
        }
        if query:
            payload["match_mode"] = match_mode
        if representation == "markdown":
            return markdown_response(
                search_markdown(
                    items,
                    query=query,
                    kind=object_kind,
                    limit=limit,
                    offset=offset,
                    total=total,
                    scope=scope,
                    match_mode=match_mode,
                )
            )
        return jsonify(payload)

    @app.get("/api/fetch")
    def fetch():
        object_id = request.args.get("id", "").strip()
        if not object_id:
            return (
                jsonify(
                    {
                        "error": "Missing object id.",
                        "example": "/api/fetch?id=post:example",
                    }
                ),
                400,
            )
        try:
            representation = requested_representation()
        except ValueError as error:
            return jsonify({"error": str(error)}), 400

        return fetch_record(object_id, representation)

    def fetch_record(object_id, representation):
        requested_limit = request.args.get("limit", type=int)
        requested_offset = request.args.get("offset", type=int)
        limit = min(max(100 if requested_limit is None else requested_limit, 1), 200)
        offset = max(0 if requested_offset is None else requested_offset, 0)

        with connect() as database:
            alias = database.execute("SELECT object_id FROM catalog_aliases WHERE old_id = ?", (object_id,)).fetchone()
            if alias:
                object_id = alias["object_id"]
            row = database.execute(
                """
                SELECT id, kind, label, description, content, url, properties
                FROM objects
                WHERE id = ?
                """,
                (object_id,),
            ).fetchone()
            if not row:
                return jsonify({"error": "Object not found."}), 404
            identifiers = identifiers_for(database, [object_id]).get(object_id, [])
            connections, total = connections_for(database, object_id, limit, offset)

        payload = {
            "object": fetched_object_payload(row, identifiers),
            "connections": {
                "items": connections,
                "limit": limit,
                "offset": offset,
                "total": total,
            },
        }
        response = markdown_response(fetch_markdown(payload)) if representation == "markdown" else jsonify(payload)
        if row["url"].startswith("/"):
            g.traffic_target = row["url"]
            response.headers["Link"] = (f'<{absolute_url(row["url"])}>; rel="alternate"; type="text/html", '
                                        f'<{absolute_url(row["url"])}>; rel="canonical"')
        elif row["kind"] in {"link", "quote"}:
            # Their destination URLs are external. Use the resolved public ID.
            g.traffic_target = row["id"]
        return response

    @app.get("/api/objects/<route_kind>/<slug>")
    def fetch_object(route_kind: str, slug: str):
        if route_kind not in ROUTE_KIND_TO_OBJECT_KIND:
            abort(404)
        with connect() as database:
            row = route_row(database, route_kind, slug)
            if not row:
                abort(404)
            identifiers = identifiers_for(database, [row["id"]]).get(row["id"], [])
            counts = relation_counts(database, row["id"])
            g.traffic_target = row["path"]
        return jsonify({"object": object_payload(row, identifiers), "relation_counts": counts})

    @app.get("/api/objects/<route_kind>/<slug>/relations")
    def fetch_relations(route_kind: str, slug: str):
        if route_kind not in ROUTE_KIND_TO_OBJECT_KIND:
            abort(404)
        requested_kind = request.args.get("kind", "").strip()
        if requested_kind and requested_kind not in PUBLIC_KINDS:
            abort(400, description="Unknown relation kind.")
        limit = min(max(request.args.get("limit", 100, type=int), 1), 200)
        offset = max(request.args.get("offset", 0, type=int), 0)

        with connect() as database:
            selected = route_row(database, route_kind, slug)
            if not selected:
                abort(404)
            parameters: list[object] = [selected["id"], selected["id"], selected["id"]]
            g.traffic_target = selected["path"]
            kind_filter = ""
            if requested_kind:
                kind_filter = " AND neighbor.kind = ?"
                parameters.append(requested_kind)
            count = database.execute(
                f"""
                SELECT COUNT(*)
                FROM connections edge
                JOIN objects neighbor ON neighbor.id = CASE
                  WHEN edge.source_id = ? THEN edge.target_id
                  ELSE edge.source_id
                END
                WHERE (edge.source_id = ? OR edge.target_id = ?){kind_filter}
                """,
                parameters,
            ).fetchone()[0]

            parameters.extend([limit, offset])
            rows = database.execute(
                f"""
                SELECT
                  edge.id AS connection_id,
                  edge.source_id,
                  edge.target_id,
                  edge.statement,
                  neighbor.id,
                  neighbor.kind,
                  neighbor.label,
                  neighbor.description,
                  routes.path
                FROM connections edge
                JOIN objects neighbor ON neighbor.id = CASE
                  WHEN edge.source_id = ? THEN edge.target_id
                  ELSE edge.source_id
                END
                JOIN routes ON routes.object_id = neighbor.id
                WHERE (edge.source_id = ? OR edge.target_id = ?){kind_filter}
                ORDER BY {CONNECTION_KIND_ORDER_SQL}, neighbor.label COLLATE NOCASE, edge.id
                LIMIT ? OFFSET ?
                """,
                parameters,
            ).fetchall()
            object_ids = [row["id"] for row in rows]
            identifiers = identifiers_for(database, object_ids)
            evidence = evidence_for(database, [row["connection_id"] for row in rows])

            relations = []
            for row in rows:
                relations.append(
                    {
                        "id": row["connection_id"],
                        "direction": "outgoing" if row["source_id"] == selected["id"] else "incoming",
                        "object": object_payload(row, identifiers.get(row["id"])),
                        "statement": row["statement"],
                        "evidence": evidence.get(row["connection_id"], []),
                    }
                )

        return jsonify({"items": relations, "limit": limit, "offset": offset, "total": count})

    @app.get("/sitemap.xml")
    @app.get("/sitemap-curated.xml")
    @app.get("/sitemap-graph.xml")
    @app.get("/graph.jsonld")
    @app.get("/impact.atom")
    def discovery_document():
        candidates = [request.path]
        if request.accept_encodings["gzip"] > 0:
            candidates.insert(0, request.path + ":gzip")
        with connect() as database:
            for key in candidates:
                row = database.execute("SELECT doc.value, tag.value AS etag FROM metadata doc "
                                       "JOIN metadata tag ON tag.key=doc.key || ':etag' WHERE doc.key=?", (key,)).fetchone()
                if row:
                    break
        if not row:
            abort(404)
        mime = {"/graph.jsonld": "application/ld+json", "/impact.atom": "application/atom+xml"}
        response = Response(row["value"], mimetype=mime.get(request.path, "application/xml"))
        response.vary.add("Accept-Encoding")
        response.set_etag(row["etag"])
        if key.endswith(":gzip"):
            response.headers["Content-Encoding"] = "gzip"
        response.headers["Cache-Control"] = "public, max-age=3600"
        return response

    @app.get("/work-data/<slug>/<kind>.json")
    def work_tab(slug, kind):
        base = f"work-data/{slug}/{kind}.json"
        compressed = request.accept_encodings["gzip"] > 0 and (ROOT / (base + ".gz")).is_file()
        response = send_from_directory(ROOT, base + (".gz" if compressed else ""), mimetype="application/json",
                                       max_age=300)
        if compressed:
            response.headers["Content-Encoding"] = "gzip"
        response.vary.add("Accept-Encoding")
        return response

    @app.get("/publications.html")
    def publications():
        with connect() as database:
            return render_works(database, ROOT, SITE_ORIGIN)

    def render_questions(rows, *, single=False):
        cards = [{**dict(row), **json.loads(row["properties"])} for row in rows]
        for card in cards:
            card["linked_answer"] = Markup(link_tools(card["description"]))
            card["mentions"] = [{"@id": SITE_ORIGIN + url} for url in tool_paths(card["description"])]
            card["about"] = [{"@id": SITE_ORIGIN + w["url"]} for w in card["related_works"]]
        return render_template("questions.html", cards=cards, single=single, origin=SITE_ORIGIN)

    @app.get("/questions.html")
    def questions():
        with connect() as database:
            rows = database.execute(
                "SELECT label, description, properties, url AS path FROM objects "
                "WHERE kind = 'question' ORDER BY json_extract(properties, '$.position'), id"
            ).fetchall()
        return render_questions(rows)

    @app.get("/links.html")
    def links_and_quotes():
        return render_template("links.html", origin=SITE_ORIGIN,
                               links=json.loads((ROOT / "db/links.json").read_text()),
                               quotes=json.loads((ROOT / "db/quotes.json").read_text()))

    @app.get("/software")
    def software_directory():
        with connect() as database:
            software = database.execute(
                "SELECT label, url, json_extract(properties,'$.guide.question') AS task FROM objects "
                "WHERE kind = 'software' ORDER BY label COLLATE NOCASE"
            ).fetchall()
        return render_template("software_directory.html", software=software, origin=SITE_ORIGIN)

    @app.get("/works/<slug>.html")
    def legacy_work_page(slug: str):
        with connect() as database:
            row = database.execute("SELECT path FROM routes WHERE object_id = ?",
                                   (f"work:{slug}",)).fetchone()
        if not row:
            abort(404)
        return redirect(row["path"], code=308)

    @app.get("/object.html")
    def legacy_object_route():
        object_id = request.args.get("id", "")
        if object_id:
            with connect() as database:
                row = database.execute(
                    "SELECT path FROM routes WHERE object_id = COALESCE("
                    "(SELECT object_id FROM catalog_aliases WHERE old_id = ?), ?)", (object_id, object_id)
                ).fetchone()
            if row:
                return redirect(row["path"], code=308)
            abort(404)
        return redirect("/publications.html", code=308)

    @app.get("/<route_kind>/<slug>")
    def object_page(route_kind: str, slug: str):
        if route_kind not in ROUTE_KIND_TO_OBJECT_KIND:
            return static_site(f"{route_kind}/{slug}")
        with connect() as database:
            selected = route_row(database, route_kind, slug)
            if not selected:
                abort(404)
            if selected["path"] != request.path:
                return redirect(selected["path"], code=308)
            if route_kind == "impact":
                return render_impact_page(database, selected, SITE_ORIGIN)
            if route_kind == "question":
                return render_questions([selected], single=True)
            if route_kind == "work":
                properties = json.loads(selected["properties"] or "{}")
                work_slug = properties.get("slug") or selected["id"].removeprefix("work:")
                work_page = ROOT / "works" / f"{work_slug}.html"
                if work_page.is_file() and ROOT / "works" in work_page.resolve().parents:
                    return render_rich_work(database, selected, work_page, SITE_ORIGIN)
            return render_object_page(database, selected, origin=SITE_ORIGIN, evidence_for=evidence_for)

    @app.get("/", defaults={"asset_path": "index.html"})
    @app.get("/<path:asset_path>")
    def static_site(asset_path: str):
        if asset_path == "index.html" and (tags := discovery.verification_tags(discovery.STATE)):
            return (ROOT / asset_path).read_text().replace("<head>", "<head>\n" + tags, 1)
        if re.fullmatch(r"[a-f0-9]{32}\.txt", asset_path):
            key = discovery.read_public_value(discovery.STATE, "indexnow")
            if key and asset_path == key + ".txt":
                return Response(key, mimetype="text/plain", headers={"X-Robots-Tag": "noindex"})
        path = ROOT / asset_path
        if not path.is_file() or ROOT not in path.resolve().parents:
            abort(404)
        # For compressible assets, select the representation before evaluating
        # If-None-Match. Keep file streaming and ranges for images and downloads.
        text = path.suffix.lower() in {".html", ".js", ".mjs", ".css", ".txt"}
        return send_from_directory(ROOT, asset_path, conditional=not text)

    return app


app = create_app()
