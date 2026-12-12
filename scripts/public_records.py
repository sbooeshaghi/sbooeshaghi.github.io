"""Narrow corrections for both website projections, never the accepted snapshot."""
import json
import re
from collections import defaultdict


INSPECTOR = re.compile(r'(<script id="workRelationData" type="application/json">)(.*?)(</script>)', re.S)
NOTICES = frozenset({
    "All rights reserved.",
    "No reuse allowed without permission.",
    "(which was not certified by peer review) is the author/funder.",
})
KITE_ID = "software:repository:30e4d9d8622d1141e785"
KB_ID = "software:kb-python"
KITE_DESCRIPTION = ("kITE is a portable, modular workflow implemented in kb-python for "
                    "quantifying orthogonal barcode-based sequence census assays.")


def notice(title, description):
    # Only entire standalone statements. Never trim a quote, caption or evidence span.
    return title in NOTICES and (not description or description == title)


def kb_statement(statement):
    return statement in {"This publication identifies or uses kb-python.",
                         "This claim identifies or characterizes kb-python."}


def project_records(graph):
    dropped = {o["id"] for o in graph["objects"] if o["kind"] == "claim"
               and notice(o["label"], o.get("description"))}
    graph["objects"] = [o for o in graph["objects"] if o["id"] not in dropped]
    graph["connections"] = [e for e in graph["connections"]
                            if e["source"] not in dropped and e["target"] not in dropped]
    # This snapshot grouped both tools by their shared repository. Keep the published
    # kITE ID, and use the same kb-python ID as the curated tool directory.
    objects = {o["id"]: o for o in graph["objects"]}
    kite = objects.get(KITE_ID)
    if not kite or KB_ID in objects:
        return
    props = kite["properties"]
    if "kb-python" not in props["aliases"] or KITE_DESCRIPTION not in props["descriptions"]:
        raise ValueError("Review the kITE/kb-python split for this snapshot")
    graph["objects"].append({
        "id": KB_ID, "kind": "software", "label": "kb-python", "description": kite["description"],
        "properties": {"aliases": ["kb-python"], "identifiers": props["identifiers"],
                       "descriptions": [d for d in props["descriptions"] if d != KITE_DESCRIPTION]},
    })
    kite["description"] = KITE_DESCRIPTION
    props.update(aliases=["kITE"], descriptions=[KITE_DESCRIPTION])
    for edge in graph["connections"]:
        if edge["target"] == KITE_ID and kb_statement(edge["statement"]):
            edge["target"] = KB_ID


def version_citations(root, work):
    """Use the reviewed version-specific BibTeX already shipped by the Versions tab."""
    path = root / "works" / (work["id"].removeprefix("work:") + ".html")
    if not path.exists() or not (match := INSPECTOR.search(path.read_text())):
        return {}
    data = json.loads(match[2])
    citations = {v["objectId"]: v["bibtex"] for v in data["connections"] if v["type"] == "versions"}
    if (data["work"]["id"] != work["id"] or set(citations) != set(work["properties"]["version_ids"])
            or not all(v.strip().startswith("@") for v in citations.values())):
        raise ValueError(f"Rebuild the Versions tab for {work['id']}")
    return citations


def link_authors(records, edges):
    """Link only verified ORCIDs or unambiguous bylines on an actual authorship edge."""
    people = {o["id"]: o for o in records if o["kind"] == "person"}
    authors = defaultdict(list)
    for edge in edges:
        if edge["target"] in people:
            authors[edge["source"]].append(people[edge["target"]])
    for record in records:
        if record["kind"] != "publication" or record["id"] not in authors:
            continue
        by_name, by_orcid = defaultdict(set), defaultdict(set)
        for person in authors[record["id"]]:
            for name in [person["label"], *person["properties"].get("aliases", [])]:
                by_name[name].add(person["id"])
            for i in person["identifiers"]:
                if i["namespace"] == "orcid":
                    by_orcid[i["value"]].add(person["id"])
        for author in record["properties"].get("authors") or []:
            matches = (by_orcid[author["orcid"]] if author.get("orcid") else by_name[author["name"]])
            if len(matches) != 1:
                continue
            person = people[next(iter(matches))]
            author["profile"] = person["url"]
            for i in person["identifiers"]:
                if i["namespace"] == "orcid":
                    author.setdefault("orcid", i["value"])
