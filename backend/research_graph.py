"""Compact Schema.org export of the public research catalog, not a second index."""
import json
from collections import defaultdict

from .bylines import CONSORTIA, authors
from .research_links import PROFILE, tool_paths


def research_graph(records, authored, edges, origin):
    by_id = {r["id"]: r for r in records}
    by_path = {r["url"]: r for r in records}
    selected = set(authored)
    selected.update(r["id"] for r in records if r["kind"] in {"software", "impact", "question"}
                    or r["url"] == PROFILE or (r["kind"] == "result"
                    and r["properties"].get("source_work_id") in authored))
    for work in authored:
        selected.update(by_id[work]["properties"].get("version_ids", []))
    for key in sorted(selected):
        record = by_id[key]
        if record["kind"] == "publication":
            for a in authors(record["properties"].get("authors") or []):
                if a.get("profile") in by_path:
                    selected.add(by_path[a["profile"]]["id"])

    # Only explicit mentions and catalog links. No inferences from coauthorship
    # or from a shared source-code repository.
    links = defaultdict(set)
    for e in edges:
        if e["source"] in selected and e["target"] in selected:
            target = by_id[e["target"]]
            if target["kind"] in {"software", "work", "result"}:
                links[e["source"]].add(target["url"])

    def ref(path):
        return {"@id": origin + path}

    def refs(paths):
        return [ref(p) for p in sorted(set(paths))]

    types = {"work": "CreativeWork", "publication": "ScholarlyArticle", "result": "CreativeWork",
             "person": "Person", "software": "SoftwareSourceCode", "impact": "WebPage", "question": "Question"}
    nodes = []
    for key in sorted(selected):
        r = by_id[key]
        props, kind = r["properties"], r["kind"]
        typ = {"dataset": "Dataset", "thesis": "Thesis"}.get(props.get("resource_type"), types[kind])
        node = {**ref(r["url"]), "@type": typ, "name": r["label"]}
        if kind != "person" and r.get("description") and r["description"] != r["label"]:
            node["description"] = r["description"]
        if props.get("updated"):
            node["dateModified"] = props["updated"]
        if kind == "person":
            if r["label"] in CONSORTIA:
                node["@type"] = "Organization"
            orcids = [i["value"] for i in r["identifiers"] if i["namespace"] == "orcid"]
            if orcids:
                node["sameAs"] = orcids
        elif kind == "work":
            node["workExample"] = [ref(by_id[v]["url"]) for v in props.get("version_ids", [])]
            related = [*props.get("impacts", []), *props.get("questions", [])]
            if related:
                node["subjectOf"] = refs(v["url"] for v in related)
        elif kind == "publication":
            parent = by_id[props["work_id"]]["url"]
            node["exampleOfWork"] = ref(parent)
            links[key].discard(parent)
            if props.get("doi"):
                node["sameAs"] = "https://doi.org/" + props["doi"]
            if props.get("date"):
                node["datePublished"] = props["date"]
            node["creator" if typ == "Dataset" else "author"] = [
                ref(a["profile"]) if a.get("profile") else {"name": a["name"]}
                for a in authors(props.get("authors") or [])]
        elif kind == "result":
            node["isBasedOn"] = ref(by_id[props["source_publication_id"]]["url"])
        elif kind == "software":
            repositories = [i["value"] for i in r["identifiers"] if i["namespace"] == "repository"]
            if repositories:
                node["codeRepository"] = repositories
            if guide := props.get("guide"):
                if guide.get("implementation"):
                    node["codeRepository"] = [guide["implementation"]]
                node["citation"] = guide["citation"]["url"]
                if guide.get("work"):
                    links[key].add(guide["work"]["url"])
        elif kind in {"impact", "question"}:
            node["about"] = refs(w["url"] for w in props["related_works"])
            node["citation"] = [s["url"] for s in props["sources"]]
            if kind == "question":
                node["acceptedAnswer"] = {"@type": "Answer", "text": node.pop("description")}
            links[key].update(tool_paths(r["description"]))
        if links[key]:
            node["mentions"] = refs(links[key])
        nodes.append(node)
    return json.dumps({"@context": "https://schema.org", "@graph": nodes},
                      ensure_ascii=False, separators=(",", ":"))
