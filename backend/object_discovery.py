"""HTML discovery for scientific objects in the accepted public SQLite index."""

from __future__ import annotations

import json
import re
import sqlite3
import textwrap
from collections.abc import Callable
from urllib.parse import quote, urlencode, urlsplit

from flask import render_template, request

from .bylines import CONSORTIA, authors as byline_authors


KINDS = {
    "work": ("Work", "Works"),
    "publication": ("Publication", "Publications"),
    "person": ("Author", "Authors"),
    "software": ("Software", "Software"),
    "result": ("Result", "Results"),
    "claim": ("Claim", "Claims"),
    "source_document": ("Source document", "Source documents"),
}
PREVIEW_SIZE = 3
PAGE_SIZE = 12
EVIDENCE_LENGTH = 400


def _external(value):
    """Only offer navigable HTTP(S) identifiers; never treat local locators as links."""
    if not isinstance(value, str) or not value or re.search(r"[\s\\\x00-\x1f\x7f]", value):
        return ""
    try:
        url = urlsplit(value)
        if url.scheme in {"http", "https"} and url.hostname and not (url.username or url.password):
            return value
    except ValueError:
        pass
    return ""


def _doi(value):
    if not isinstance(value, str):
        return ""
    match = re.fullmatch(r"(?:https?://(?:dx\.)?doi\.org/|doi:\s*)?(10\.\d{4,9}/[^\s\\]+)", value, re.I)
    return match[1] if match else ""


def _public_links(database, row, props):
    records = database.execute(
        "SELECT namespace, value FROM identifiers WHERE object_id = ? AND namespace != 'local' "
        "ORDER BY namespace, value", (row["id"],)
    )
    identifiers = [(item["namespace"], item["value"]) for item in records]
    guide = props.get("guide") or {}
    if guide.get("implementation"):
        if not guide.get("examples"):
            identifiers = [(ns, value) for ns, value in identifiers if ns != "repository"]
        identifiers = [("repository", guide["implementation"]), *identifiers]
    if row["kind"] == "publication":
        # Some versions have an explicit revision URL distinct from the DOI.
        identifiers = [("version", props.get("url")), ("doi", props.get("doi")), *identifiers]
    links = {}
    doi = ""
    for namespace, value in identifiers:
        if not isinstance(value, str):
            continue
        href, label = "", ""
        if namespace == "doi" and (valid_doi := _doi(value)):
            doi = doi or valid_doi
            href = "https://doi.org/" + quote(valid_doi, safe="/():-._;%")
            label = "DOI: " + valid_doi
        elif namespace == "orcid":
            match = re.fullmatch(r"(?:https?://orcid\.org/)?(\d{4}-\d{4}-\d{4}-\d{3}[\dX])", value, re.I)
            if match:
                href, label = "https://orcid.org/" + match[1], "ORCID: " + match[1]
        elif namespace == "pmid" and re.fullmatch(r"\d+", value):
            href, label = f"https://pubmed.ncbi.nlm.nih.gov/{value}/", f"PubMed: {value}"
        elif namespace == "arxiv" and re.fullmatch(r"(?:arXiv:)?[\w./-]+", value, re.I):
            reference = re.sub(r"^arxiv:", "", value, flags=re.I)
            href, label = "https://arxiv.org/abs/" + quote(reference, safe="/"), "arXiv: " + reference
        elif namespace == "repository" and value == guide.get("examples"):
            namespace, href, label = "examples", _external(value), "Examples"
        elif namespace in {"url", "repository", "package_registry", "version"}:
            href = _external(value)
            label = {
                "repository": "Software repository", "package_registry": "Package registry",
                "version": {"dataset": "Open the dataset", "thesis": "Read the thesis"}.get(
                    props.get("resource_type"), "Read this publication version"), "url": "Original resource",
            }[namespace]
        if href and (href not in links or namespace == "doi"):
            # Keep the identifier legible even when the version URL itself is the DOI.
            links[href] = {"href": href, "label": label, "namespace": namespace}
    return list(links.values()), doi


def _author_summary(database, person):
    """Use an indexed title, independent of the selected relations tab or page."""
    name = person["label"]
    if person["path"] == "/author/a-sina-booeshaghi":
        return ("Explore A. Sina Booeshaghi’s publications on single-cell genomics, RNA isoforms "
                "and open-source instruments, with links to papers and preprints.")
    example = database.execute("""
        SELECT p.label FROM connections c JOIN objects p ON p.id = c.source_id
        WHERE c.target_id = ? AND p.kind = 'publication' AND p.label != ''
        ORDER BY length(p.label), p.label LIMIT 1
    """, (person["id"],)).fetchone()
    if not example:
        return f"Find {name} in the sina.bio research index and explore the records linked to this author."
    title = textwrap.shorten(example["label"], width=max(60, 119 - len(name)), placeholder="…")
    return f"Explore research by {name} on sina.bio, including “{title}”."


def _version_note(kind, props):
    if kind != "publication":
        return ""
    return " · ".join(str(x) for x in [props.get("venue"), props.get("date") or props.get("year")] if x)


def _structured_authors(byline, origin):
    for author in byline_authors(byline):
        name = author["name"]
        data = {"@type": "Organization" if name in CONSORTIA else "Person", "name": name}
        if profile := author.get("profile"):
            data["@id"] = data["url"] = origin + profile
        orcid = author.get("orcid", "")
        if re.fullmatch(r"https://orcid\.org/\d{4}-\d{4}-\d{4}-\d{3}[\dX]", orcid or ""):
            data["sameAs"] = orcid
        yield data


def _schema(kind, canonical, label, description, links, authors, date):
    """Describe only the record itself; a relation never implies authorship."""
    schema_type = {
        "publication": "ScholarlyArticle", "person": "Person", "software": "SoftwareSourceCode",
        "work": "CreativeWork", "source_document": "DigitalDocument",
    }.get(kind, "CreativeWork")
    data = {"@context": "https://schema.org", "@type": schema_type, "@id": canonical,
            "url": canonical, "name": label}
    if description:
        data["description"] = description
    if kind == "publication":
        if authors:
            data["author"] = authors
        if date:
            data["datePublished"] = str(date)
    equivalents = [link["href"] for link in links if link["namespace"] in {"doi", "orcid"}]
    if equivalents:
        data["sameAs"] = equivalents
    if kind == "software":
        repositories = [link["href"] for link in links if link["namespace"] == "repository"]
        if repositories:
            data["codeRepository"] = repositories
    return data


def _context_links(database, row, props):
    """Canonical version/work links also exist when the graph lacks a matching edge."""
    if row["kind"] == "work":
        ids = props.get("version_ids") or []
    elif row["kind"] == "publication":
        ids = [props.get("work_id")]
    elif row["kind"] == "source_document":
        ids = [props.get("version_id")]
    elif row["kind"] in {"claim", "result"}:
        ids = [props.get("source_publication_id"), props.get("source_work_id")]
    else:
        return []
    ids = list(dict.fromkeys(x for x in ids if isinstance(x, str) and x))[:20]
    if not ids:
        return []
    placeholders = ",".join("?" for _ in ids)
    rows = database.execute(
        "SELECT o.id, o.kind, o.label, o.properties, r.path FROM objects o "
        f"JOIN routes r ON r.object_id = o.id WHERE o.id IN ({placeholders}) "
        "AND o.kind IN ('work','publication')", ids,
    )
    by_id = {item["id"]: item for item in rows}
    return [
        {"title": item["label"], "path": item["path"], "kind": KINDS[item["kind"]][0],
         "note": _version_note(item["kind"], json.loads(item["properties"]))}
        for object_id in ids if (item := by_id.get(object_id)) is not None
    ]


NEIGHBORS = """
    FROM connections e
    JOIN objects n ON n.id = CASE WHEN e.source_id = :id THEN e.target_id ELSE e.source_id END
    JOIN routes r ON r.object_id = n.id
    WHERE (e.source_id = :id OR e.target_id = :id)
"""


def _relation_groups(database, row, evidence_for):
    params = {"id": row["id"], "size": PREVIEW_SIZE}
    counts = {
        item["kind"]: item["n"] for item in database.execute(
            f"SELECT n.kind, count(*) AS n {NEIGHBORS} GROUP BY n.kind", params
        ) if item["kind"] in KINDS
    }
    kind = request.args.get("related", "")
    fields = """
        e.id, e.statement, n.kind, n.label, r.path,
        CASE WHEN n.kind = 'publication' THEN json_extract(n.properties, '$.venue') END AS venue,
        CASE WHEN n.kind = 'publication' THEN coalesce(json_extract(n.properties, '$.date'),
             json_extract(n.properties, '$.year')) END AS date
    """
    sort = "n.label COLLATE NOCASE, e.id"
    if kind in counts:
        last_page = (counts[kind] + PAGE_SIZE - 1) // PAGE_SIZE
        page = max(1, min(request.args.get("page", 1, type=int), last_page))
        params.update(kind=kind, size=PAGE_SIZE, offset=(page - 1) * PAGE_SIZE)
        rows = database.execute(
            f"SELECT {fields} {NEIGHBORS} AND n.kind = :kind ORDER BY {sort} LIMIT :size OFFSET :offset",
            params,
        ).fetchall()
        kinds = [kind]
    else:
        kind, page = "", 1
        rows = database.execute(
            f"SELECT * FROM (SELECT {fields}, row_number() OVER (PARTITION BY n.kind ORDER BY {sort}) "
            f"AS position {NEIGHBORS}) WHERE position <= :size ORDER BY kind, position", params,
        ).fetchall()
        kinds = [key for key in KINDS if key in counts]
    evidence = evidence_for(database, [item["id"] for item in rows])
    groups = []
    for key in kinds:
        def page_url(number):
            return row["path"] + "?" + urlencode({"related": key, "page": number}) + "#connected-records"

        items = []
        for record in rows:
            if record["kind"] != key:
                continue
            # The first span with a public, routed source is sufficient for a preview.
            example = None
            for span in evidence.get(record["id"], []):
                source = span.get("source") or {}
                if not (source.get("path") and span.get("span")):
                    continue
                quote_text = span["span"]
                if len(quote_text) > EVIDENCE_LENGTH:
                    quote_text = quote_text[:EVIDENCE_LENGTH].rstrip() + "…"
                example = {"quote": quote_text, "path": source["path"], "label": source["label"]}
                break
            items.append({"title": record["label"], "path": record["path"], "evidence": example,
                          "statement": record["statement"], "note": _version_note(key, dict(record))})
        total = counts[key]
        groups.append({
            "label": KINDS[key][1], "items": items, "count": total,
            "all": page_url(1) if not kind and total > PREVIEW_SIZE else "",
            "previous": page_url(page - 1) if kind and page > 1 else "",
            "next": page_url(page + 1) if kind and page * PAGE_SIZE < total else "",
            "start": (page - 1) * PAGE_SIZE + 1 if kind else 1,
        })
    return counts, groups, bool(kind)


def render_object_page(
    database: sqlite3.Connection,
    selected: sqlite3.Row,
    *,
    origin: str,
    evidence_for: Callable[[sqlite3.Connection, list[str]], dict[str, list[dict]]],
) -> str:
    """Render a route_row from an open public DB, reusing the API's evidence projection."""
    props = json.loads(selected["properties"] or "{}")
    kind = selected["kind"]
    label = selected["label"]
    description = selected["description"].strip()
    if kind == "source_document":
        description = "Source document retained for grounded evidence."
    elif description == label.strip():
        description = ""
    links, doi = _public_links(database, selected, props)
    counts, groups, expanded = _relation_groups(database, selected, evidence_for)
    authors = []
    if kind == "publication":
        authors = [a["name"] for a in props.get("authors") or []
                   if isinstance(a, dict) and isinstance(a.get("name"), str) and a["name"]]
    versions = _context_links(database, selected, props)
    note = _version_note(kind, props)
    typed = {"dataset": "Dataset", "thesis": "Thesis"}.get(props.get("resource_type"))
    kind_label = typed or KINDS[kind][0]
    canonical = origin.rstrip("/") + selected["path"]
    date = props.get("date") or props.get("year")
    guide = props.get("guide") if kind == "software" else None
    page_title = (f"{label}: {guide['purpose']}" if guide else
                  f"{label}{' — ' + note if note else ''} | {kind_label}")
    meta_description = description or f"{kind_label}: {label}"
    if kind == "person" and not description:
        meta_description = _author_summary(database, selected)
    byline = list(_structured_authors(props.get("authors") or [], origin)) if authors else []
    schema = _schema(kind, canonical, label, description, links, byline, date)
    if props.get("updated"):
        schema["dateModified"] = props["updated"]
    journal = ""
    if kind == "publication":
        if doi:
            schema["identifier"] = doi
        venue = props.get("venue", "")
        if (venue and not typed and props.get("resource_type") != "preprint"
                and not re.match(r"(bioRxiv|medRxiv|arXiv|Preprint|Correction)\b", venue, re.I)):
            journal = venue
            schema["isPartOf"] = {"@type": "Periodical", "name": journal}
        if versions:
            schema["exampleOfWork"] = {"@id": origin + versions[0]["path"]}
    if typed:
        schema["@type"] = typed
        if typed == "Dataset" and "author" in schema:
            schema["creator"] = schema.pop("author")
    if guide:
        schema["citation"] = guide["citation"]["url"]
        if guide.get("work"):
            schema["mentions"] = {"@id": origin + guide["work"]["url"]}
        schema["subjectOf"] = {"@id": origin + guide["guide_url"]}
    if kind in {"result", "claim"} and versions:
        schema["isBasedOn"] = [{"@id": origin + v["path"]} for v in versions]
    return render_template(
        "scientific_object.html", title=label, kind=kind, kind_label=kind_label,
        description=description, meta_description=meta_description, page_title=page_title + " | Sina Booeshaghi",
        path=selected["path"], canonical=canonical,
        links=links, doi=doi, note=note, authors=authors, byline=byline, journal=journal, date=date,
        dataset=typed == "Dataset",
        schema=schema,
        context_links=versions, counts=counts, groups=groups, expanded=expanded, guide=guide,
        research_questions=guide.get("questions", []) if guide else [],
        downstream=guide.get("impact") if guide else None,
        representations={fmt: "/api/fetch?" + urlencode({"id": selected["id"], "format": fmt})
                         for fmt in ("json", "markdown")},
    )
