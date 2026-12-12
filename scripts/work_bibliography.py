"""Project reviewed bibliography onto the website copy of the accepted graph.

Only catalog versions explicitly marked with a resource_type participate. This
adds bibliographic facts, never inferred citations, results, claims or spans.
The extraction snapshot on disk remains unchanged.
"""
import json
import re
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path


def slug(text):
    text = unicodedata.normalize("NFKD", text.replace("&", " and "))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def doi(value):
    match = re.search(r"(10\.\d{4,9}/[^?#\s]+)", value or "", re.I)
    return re.sub(r"v\d+$", "", match[1].lower()) if match else ""


def apply_bibliography(graph, root):
    catalog = root / "db/publications.json" if root else None
    if not catalog or not catalog.is_file():
        return {}
    entries = json.loads(catalog.read_text())
    batches = [(w, [v for v in w.get("links", []) if v.get("resource_type")])
               for w in entries]
    if not any(versions for _, versions in batches):
        return {}
    bylines = json.loads((root / "db/publication-authors.json").read_text())["works"]
    objects = {o["id"]: o for o in graph["objects"]}
    edges = {e["id"]: e for e in graph["connections"]}
    by_doi, by_name, by_orcid = defaultdict(set), defaultdict(set), defaultdict(set)
    merged = {}

    def obj(key, kind, label):
        return objects.setdefault(key, {"id": key, "kind": kind, "label": label, "description": "",
                                        "properties": {"identifiers": []}})

    def identifier(o, namespace, value):
        pair = {"namespace": namespace, "value": value}
        if value and pair not in o["properties"].setdefault("identifiers", []):
            o["properties"]["identifiers"].append(pair)

    def edge(key, source, target, statement, **props):
        edges[key] = {"id": key, "source": source, "target": target,
                      "statement": statement, "properties": props, "evidence": []}

    for o in objects.values():
        p = o["properties"]
        if o["kind"] == "publication":
            for val in [p.get("doi"), p.get("url"), *(i["value"] for i in p.get("identifiers", [])
                                                       if i["namespace"] in {"doi", "url"})]:
                if (key := doi(val)):
                    by_doi[key].add(o["id"])
        elif o["kind"] == "person":
            for name in [o["label"], *p.get("aliases", [])]:
                by_name[slug(name)].add(o["id"])
            for i in p.get("identifiers", []):
                if i["namespace"] == "orcid":
                    by_orcid[i["value"]].add(o["id"])

    def person(author):
        name, orcid = author["name"], author.get("orcid")
        names = by_name[slug(name)]
        matches = by_orcid[orcid] if orcid else names
        if orcid and not matches and len(names) == 1:
            # A verified identifier can enrich an unambiguous ungrounded record,
            # but never merge two different source ORCIDs on a name match.
            candidate = objects[next(iter(names))]
            if not any(i["namespace"] == "orcid" for i in candidate["properties"]["identifiers"]):
                matches = names
        if len(matches) > 1:
            return None  # Keep the complete byline; don't guess a person link.
        key = next(iter(matches), None) or ("person:orcid:" + orcid.rsplit("/", 1)[-1]
                                            if orcid else "person:local:" + slug(name))
        o = obj(key, "person", name)
        by_name[slug(name)].add(key)
        if orcid:
            by_orcid[orcid].add(key)
            identifier(o, "orcid", orcid)
        return key

    for item, versions in batches:
        if not versions:
            continue
        short = slug(item["title"])
        wid = "work:" + short
        work = obj(wid, "work", item["title"])
        wp = work["properties"]
        wp["slug"] = short
        if "resource_type" in item:
            wp["resource_type"] = item["resource_type"]
            work["description"] = item["summary"]
        previous = wp.get("version_ids", [])
        added = []
        for v in versions:
            d = doi(v.get("doi"))
            url = v.get("url") or v["doi"]
            byline, = [r for r in bylines[short]["versions"]
                       if (d and doi(r["doi"]) == d) or (not d and r.get("url") == url)]
            if not byline["authors"]:
                raise ValueError(f"Missing authors for {url}")
            ids = by_doi[d] if d else set()
            if v.get("existing_publication_id"):
                ids = ids | {v["existing_publication_id"]}
            if len(ids) > 1:
                raise ValueError(f"Ambiguous catalog version {d}: {ids}")
            vid = next(iter(ids), None) or ("publication:doi:" + d if d else
                                            "publication:handle:" + v["handle"])
            pub = obj(vid, "publication", v["title"])
            old = pub["properties"].get("work_id")
            if old and old != wid:
                if not old.startswith("work:citing:") or objects[old]["properties"].get("version_ids") != [vid]:
                    raise ValueError(f"Cannot merge {old} into {wid}: review the versions")
                merged[old] = wid
            pub["label"] = v["title"]
            pub["properties"].update(work_id=wid, doi=d, url=url, date=v["date"],
                                     venue=v["name"], authors=byline["authors"],
                                     resource_type=v["resource_type"])
            identifier(pub, "doi", d)
            identifier(pub, "url", url)
            if v.get("handle"):
                identifier(pub, "handle", v["handle"])
            if not any(e["source"] == vid and e["target"] in (wid, old)
                       for e in edges.values()):
                edge(f"catalog:{vid}:{wid}", vid, wid, f"This is a citable version of {item['title']}.")
            for n, a in enumerate(byline["authors"], 1):
                pid = person(a)
                if pid:
                    edge(f"catalog:{vid}:author:{n}", vid, pid,
                         f"{a['name']} is credited on this {v['resource_type'].replace('-', ' ')}.",
                         author_position=n)
            added.append(vid)
        wp["version_ids"] = sorted(dict.fromkeys([*previous, *added]),
                                   key=lambda key: objects[key]["properties"].get("date", ""), reverse=True)
        for other in item.get("related_works", []):
            if other["id"] not in objects:
                raise ValueError(f"Unknown related work: {other['id']}")
            edge(f"catalog:{wid}:related:{other['id']}", wid, other["id"], other["statement"])

    # Reparent the existing version and its citation edges without replacing
    # evidence or IDs. The site stores the retired work identities as aliases.
    for e in edges.values():
        if e["target"] in merged and objects[e["source"]]["kind"] == "publication" and (
                objects[e["source"]]["properties"].get("work_id") == merged[e["target"]]):
            e["statement"] = "This publication is a citable version of the work."
        for field in ("source", "target"):
            e[field] = merged.get(e[field], e[field])
        props = e.get("properties", {})
        if props.get("source_work_id") in merged:
            props["source_work_id"] = merged[props["source_work_id"]]
    for key in merged:
        del objects[key]
    graph["objects"] = list(objects.values())
    graph["connections"] = list(edges.values())
    return merged


if __name__ == "__main__":
    from public_records import project_records

    root = Path(__file__).resolve().parents[1]
    graph = json.loads((root / "db/resource-index.json").read_text())
    apply_bibliography(graph, root)
    project_records(graph)
    json.dump(graph, sys.stdout, ensure_ascii=False, separators=(",", ":"))
