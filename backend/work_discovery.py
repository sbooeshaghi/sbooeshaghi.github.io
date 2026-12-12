"""HTML discovery over the published catalog, not the much larger citing corpus."""

import json
import re
import unicodedata
from functools import lru_cache
from urllib.parse import urlencode

from flask import render_template


def _read(root, name):
    return json.loads((root / "db" / name).read_text())


def _words(text):
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", ascii_text.lower()).strip()


def reading_link(versions):
    """Link to the paper itself, not a later correction or an unversioned DOI for a revision."""
    notices = r"^(?:(?:author|publisher)\s+)?(?:correction|erratum|corrigendum|retraction)\b"
    preprint = None
    for v in versions:  # Newest first, as in the complete version list below.
        venue = v["venue"] or ""
        if any(re.match(notices, field, re.I) for field in (venue, v["label"])):
            continue
        href = v["version_href"] or ""
        if not href.startswith(("https://", "http://")):
            if not (v["doi"] or "").startswith("10."):
                continue
            href = "https://doi.org/" + v["doi"]
        is_preprint = bool(re.match(r"(?:bioRxiv|medRxiv|arXiv)\b", venue, re.I))
        resource_type = v["resource_type"] if "resource_type" in v.keys() else None
        label = {"dataset": "Open the dataset", "thesis": "Read the thesis"}.get(resource_type)
        link = {"href": href, "label": label or ("Read the preprint" if is_preprint else "Read the paper"),
                "venue": venue, "year": (v["date"] or "")[:4]}
        if not is_preprint:
            return link
        preprint = preprint or link
    return preprint


@lru_cache(maxsize=4)
def selected_works(root):
    # The authored catalog, in editorial order. Do not infer authorship from a
    # search hit, a citation edge, or the name of an indexed software project.
    return {
        "work:" + _words(item["title"].replace("&", " and ")).replace(" ", "-"): item
        for item in _read(root, "publications.json")
    }


@lru_cache(maxsize=4)
def _metrics(root):
    citations = {slug: len(row.get("cited_by") or [])
                 for slug, row in _read(root, "cited-by.json")["works"].items()}
    coauthors = set()
    for work in _read(root, "publication-authors.json")["works"].values():
        for version in work.get("versions", []):
            for author in version.get("authors", []):
                name = _words(author.get("name") or "")
                orcid = (author.get("orcid") or "").rstrip("/").split("/")[-1].upper()
                if (name and name not in {"a sina booeshaghi", "ali s booeshaghi",
                                          "sina booeshaghi", "ali sina booeshaghi"}
                        and orcid != "0000-0002-6442-4502"):
                    coauthors.add(orcid or name)
    return citations, len(coauthors)


def render_works(database, root, origin):
    selected = selected_works(root)
    rows = dict(database.execute(
        "SELECT id, url FROM objects WHERE id IN (SELECT value FROM json_each(?))",
        (json.dumps(list(selected)),),
    ).fetchall())
    counts, coauthors = _metrics(root)
    works = []
    for work_id, item in selected.items():
        works.append({
            "title": item["title"], "summary": item["summary"], "url": rows[work_id],
            "versions": item.get("versions") or item.get("links", []),
            "citations": counts.get(work_id.removeprefix("work:"), 0),
            "resource_type": item.get("resource_type", ""),
        })
    ranked = sorted((w["citations"] for w in works), reverse=True)
    metrics = [(len(works), "works"), (coauthors, "coauthors"), (sum(ranked), "citations"),
               (sum(n >= rank for rank, n in enumerate(ranked, 1)), "h-index")]
    return render_template("publications.html", works=works, metrics=metrics, origin=origin)


def render_rich_work(database, selected, path, origin):
    # Keep the generated, interactive article. Add ordinary links using the
    # actual canonical routes in the current snapshot (some slugs are hashed).
    html = path.read_text()
    properties = json.loads(selected["properties"])
    version_ids = properties.get("version_ids", [])
    parameters = (json.dumps(version_ids),)
    versions = database.execute("""
        SELECT o.url, json_extract(o.properties, '$.venue') AS venue,
               json_extract(o.properties, '$.date') AS date,
               json_extract(o.properties, '$.doi') AS doi,
               json_extract(o.properties, '$.url') AS version_href,
               json_extract(o.properties, '$.resource_type') AS resource_type, o.label, o.description
        FROM json_each(?) ids CROSS JOIN objects o ON o.id=ids.value WHERE o.kind='publication'
        ORDER BY date DESC, o.id
    """, parameters).fetchall()
    software = database.execute("""
        SELECT DISTINCT o.label, o.url FROM connections c JOIN objects o ON o.id = c.target_id
        WHERE o.kind = 'software' AND c.source_id IN (SELECT value FROM json_each(?))
        UNION SELECT label,url FROM objects WHERE kind='software'
              AND json_extract(properties,'$.guide.work.id')=? AND json_extract(properties,'$.guide.method_work')=1
        ORDER BY label COLLATE NOCASE
    """, (*parameters, selected["id"])).fetchall()
    questions = database.execute("""
        SELECT o.label,o.description,o.url FROM json_each(?) ids CROSS JOIN objects o ON o.id=ids.value
        ORDER BY json_extract(o.properties,'$.position'),o.id
    """, (json.dumps([q["id"] for q in properties.get("questions", [])]),)).fetchall()
    # Prefer the journal version over preprints and errata. Keep every excerpt
    # attached to its own version rather than presenting it as an independent finding.
    findings = []
    for kind in ("result", "claim"):
        row = database.execute("""
            SELECT COALESCE(NULLIF(o.description,''),o.label) AS label,o.url,
                   v.label AS version,v.url AS version_url FROM json_each(?) ids
            CROSS JOIN objects v ON v.id=ids.value CROSS JOIN connections c ON c.source_id=v.id
            CROSS JOIN objects o ON o.id=c.target_id WHERE o.kind=?
            ORDER BY CASE WHEN lower(v.label) LIKE '%correction:%' THEN 2
                      WHEN lower(COALESCE(json_extract(v.properties,'$.venue'),'')) LIKE '%rxiv%' THEN 1 ELSE 0 END,
                     COALESCE(json_extract(o.properties,'$.result_position'),
                              json_extract(o.properties,'$.claim_position'),10000),o.id LIMIT 1
        """, (*parameters,kind)).fetchone()
        if row:
            findings.append(row)
    impacts = properties.get("impacts", [])
    related = database.execute("""
        SELECT o.label, o.url, json_extract(o.properties, '$.resource_type') AS resource_type, c.statement
        FROM connections c JOIN objects o ON o.id = CASE WHEN c.source_id=? THEN c.target_id ELSE c.source_id END
        WHERE (c.source_id=? OR c.target_id=?) AND o.kind='work' ORDER BY o.label
    """, (selected["id"],)*3).fetchall()
    canonical = origin + selected["path"]
    api = "/api/fetch?" + urlencode({"id": selected["id"]})
    types = {"dataset":"Dataset", "thesis":"Thesis"}
    schema = {"@context":"https://schema.org", "@type":types.get(properties.get("resource_type"), "CreativeWork"), "@id":canonical, "url":canonical,
              "name":selected["label"], "description":selected["description"]}
    if updated := properties.get("updated"):
        schema["dateModified"] = updated
    mentions = [*software, *related, *findings]
    if mentions:
        schema["mentions"] = [{"@id": origin + item["url"]} for item in mentions]
    if impacts or questions:
        schema["subjectOf"] = [{"@id": origin + item["url"]} for item in [*questions, *impacts]]
    if figures := properties.get("figures"):
        schema["image"] = [
            {"@type": "ImageObject", "contentUrl": origin + f["url"], "name": f["label"],
             "caption": f["caption"], "width": f["width"], "height": f["height"],
             "creditText": f["credit"], "license": f["license_url"], "isBasedOn": f["source_url"]}
            for f in figures
        ]
    if versions:
        schema["workExample"] = [{"@type":types.get(v["resource_type"], "ScholarlyArticle"), "@id":origin + v["url"], "name":v["label"],
                                  **({"sameAs":"https://doi.org/" + v["doi"]} if v["doi"] else {})}
                                 for v in versions]
    head = render_template("work_discovery_head.html", canonical=canonical, api=api, schema=schema)
    details = render_template("work_discovery_links.html", versions=versions, software=software,
                              reading=reading_link(versions),
                              impacts=impacts, figures=properties.get("figures", []), api=api,
                              questions=questions, findings=findings, related=related)
    # Put links before the (sometimes large) embedded inspector JSON, so even
    # clients that read only the start of an article reach its citable records.
    marker = '<section class="relationship-inspector"'
    insertion = marker if marker in html else "</article>"
    return html.replace("</head>", head + "</head>", 1).replace(insertion, details + insertion, 1)
