"""Build public discovery documents from the same reviewed rows as the API."""
import json
import re
from datetime import date
from xml.etree import ElementTree as ET

ORIGIN = "https://sina.bio"
SM = "http://www.sitemaps.org/schemas/sitemap/0.9"
ATOM = "http://www.w3.org/2005/Atom"
IMAGE = "http://www.google.com/schemas/sitemap-image/1.1"
ET.register_namespace("image", IMAGE)
COLLECTIONS = {"/", "/blog.html", "/publications.html", "/impact.html", "/questions.html",
               "/links.html", "/software", "/tools.html", "/stats"}

# Last substantive structured-data revisions. Never use the build clock, file
# mtimes, or a study's publication date to claim the website changed.
REVISIONS = {"work": "2026-12-11", "publication": "2026-12-11",
             "question": "2026-12-11", "post": "2026-12-10", "guide": "2026-12-21"}


def modified(kind, *stamps):
    return max(date.fromisoformat(s).isoformat() for s in [REVISIONS[kind], *stamps] if s)


def enrich_catalog(root, records, works):
    """Editorial tool information is not a new scientific assertion or graph edge."""
    if not root:
        return
    by_url = {o["url"]: o for o in records}
    catalog = root / "db/publications.json"
    if catalog.exists():
        from work_bibliography import slug
        by_id = {o["id"]: o for o in records}
        for entry in json.loads(catalog.read_text()):
            work = works["work:" + slug(entry["title"])]
            changes = [entry.get("updated")]
            for vid in work["properties"].get("version_ids", []):
                props = by_id[vid]["properties"]
                dates = [v.get("updated") for v in entry.get("links", [])
                         if props.get("url") and (v.get("url") or v.get("doi")) == props["url"]]
                props["updated"] = modified("publication", *dates)
                changes.append(props["updated"])
            work["properties"]["updated"] = modified("work", *changes)
    guides = root / "db/tool-guides.json"
    for slug, t in (json.loads(guides.read_text()) if guides.exists() else {}).items():
        route = "/software/" + slug
        work = works[t["work"]] if "work" in t else None
        if not re.fullmatch(r"[a-z0-9-]+", slug) or not all(
            u.startswith("https://") for u in (t["repository"], t["citation"][1],
                                                t["documentation"], t.get("implementation", t["repository"]))
        ):
            raise ValueError(f"Invalid tool guide: {slug}")
        obj = by_url.get(route)
        if obj is None:
            obj = {"id": "software:" + slug, "kind": "software", "label": t["name"],
                   "url": route, "route": ("software", slug), "properties": {},
                   "identifiers": [{"namespace": "repository", "value": t["repository"]}]}
            records.append(obj)
        if not any(i.get("value", "").lower().rstrip("/") == t["repository"].lower().rstrip("/")
                   for i in obj["identifiers"]):
            raise ValueError(f"Repository does not match the indexed tool: {slug}")
        obj.update(label=t["name"], description=t["answer"], content=t["task"] + "\n" + t["answer"])
        # Keep package names searchable when a method has multiple implementations.
        for alias in t.get("aliases", []):
            obj["identifiers"].append({"namespace": "software_name", "value": alias})
        # Search vocabulary belongs to the local index, not the displayed description.
        obj["search_terms"] = t["purpose"] + " " + t.get("terms", "")
        obj["properties"]["updated"] = date.fromisoformat(t["updated"]).isoformat()
        guide = obj["properties"]["guide"] = {
            "purpose": t["purpose"], "question": t["task"], "guide_url": "/tools.html#" + slug,
            "implementation": t.get("implementation", t["repository"]),
            "documentation": t["documentation"],
            "citation": {"label": t["citation"][0], "url": t["citation"][1]},
            "method_work": work is not None and "context" not in t,
        }
        if work is not None:
            guide["work"] = {k: work[k] for k in ("id", "label", "url")}
            guide["relationship"] = t.get("context", "Related research")
        for key in ("source_label", "documentation_label"):
            if key in t:
                guide[key] = t[key]
        if t.get("examples"):
            guide["examples"] = t["repository"]
    history_path = root / "db/impact-history.json"
    history = json.loads(history_path.read_text()) if history_path.exists() else {}
    if history_path.exists():
        cards = {o["url"].split("/")[-1] for o in records if o["kind"] == "impact"}
        if cards != set(history):
            raise ValueError("Impact history does not match published cards; run scripts/update-impact-history.py")
        for key, dates in history.items():
            if date.fromisoformat(dates["updated"]) < date.fromisoformat(dates["documented"]):
                raise ValueError(f"Impact update predates documentation: {key}")
    related_records = [o for o in records if o["kind"] in {"impact", "question"}]
    for obj in sorted(related_records, key=lambda o: (o["properties"].get("date", ""), o["id"]), reverse=True):
        props = obj["properties"]
        for work in props["related_works"]:
            work["url"] = works[work["id"]]["url"]
            target = works[work["id"]]["properties"]
            key = "questions" if obj["kind"] == "question" else "impacts"
            target.setdefault(key, []).append({k: obj[k] for k in ("id", "label", "url")})
        if obj["kind"] == "impact":
            if stamp := history.get(obj["url"].split("/")[-1]):
                props.update(documented=stamp["documented"], updated=stamp["updated"])
        if props.get("updated"):
            for related in props["related_works"]:
                target = works[related["id"]]["properties"]
                target["updated"] = modified("work", target.get("updated"), props["updated"])
    for obj in records:
        guide = obj["properties"].get("guide")
        if not guide or not guide["method_work"]:
            continue
        related = [r for r in related_records if any(
            w["id"] == guide["work"]["id"] for w in r["properties"]["related_works"])]
        guide["questions"] = [{"label": r["label"], "url": r["url"]} for r in related if r["kind"] == "question"]
        latest = max((r for r in related if r["kind"] == "impact"),
                     key=lambda r: (r["properties"]["date"], r["id"]), default=None)
        if latest:
            guide["impact"] = {"label": latest["label"], "url": latest["url"]}


def documents(records, authored):
    by_path = {o["url"]: o for o in records if o["kind"] not in {"quote", "link"}
               and o["url"].startswith("/") and "#" not in o["url"]}
    curated = COLLECTIONS | {p for p,o in by_path.items() if o["kind"] in {
        "question", "impact", "post", "software", "guide"} or o["id"] in authored
        or (o["kind"] == "publication" and o["properties"].get("work_id") in authored)
        or p == "/author/a-sina-booeshaghi"}
    # A sitemap recommends landing pages, not every addressable graph node.
    # Keep claims, source files, and citing stubs linked and queryable through the API.
    graph = {p for p,o in by_path.items() if
             (o["kind"] == "person" and any(i["namespace"] == "orcid" for i in o["identifiers"]))
             or (o["kind"] == "result" and o["properties"].get("source_work_id") in authored)
             } - curated
    indexes = {"work": "/publications.html", "post": "/blog.html",
               "impact": "/impact.html", "question": "/questions.html"}
    dates = {p: o["properties"]["updated"] for p, o in by_path.items() if o["properties"].get("updated")}
    for p, stamp in list(dates.items()):
        if index_path := indexes.get(by_path[p]["kind"]):
            dates[index_path] = max(dates.get(index_path, ""), stamp)
    def xml(root):
        return ET.tostring(root, encoding="utf-8", xml_declaration=True).decode()
    index = ET.Element("sitemapindex", xmlns=SM)
    pages = {}
    for label, paths in (("curated", curated), ("graph", graph)):
        # Root-level maps cover the entire site without a webmaster-account submission.
        name = f"/sitemap-{label}.xml"
        ET.SubElement(ET.SubElement(index, "sitemap"), "loc").text = ORIGIN + name
        root = ET.Element("urlset", xmlns=SM)
        for path in sorted(paths):
            item = ET.SubElement(root, "url")
            ET.SubElement(item, "loc").text = ORIGIN + path
            props = by_path.get(path, {}).get("properties", {})
            if path in dates:
                ET.SubElement(item, "lastmod").text = dates[path]
            # Advertise only locally published, approved images, on the page
            # carrying their caption and credit. External evidence stays a citation.
            images = [f["url"] for f in props.get("figures", []) if f.get("url")]
            images.extend(props.get("images", []))
            for url in dict.fromkeys(images):
                if url.startswith(("/img/", "/posts/")):
                    url = ORIGIN + url
                if url.startswith(ORIGIN + "/"):
                    ET.SubElement(ET.SubElement(item, f"{{{IMAGE}}}image"), f"{{{IMAGE}}}loc").text = url
        pages[name] = xml(root)
    pages["/sitemap.xml"] = xml(index)
    feed = ET.Element("feed", xmlns=ATOM)
    ET.SubElement(feed, "id").text = ORIGIN + "/impact.atom"
    ET.SubElement(feed, "title").text = "New and updated evidence of research impact | Sina Booeshaghi"
    ET.SubElement(feed, "link", href=ORIGIN + "/impact.atom", rel="self")
    ET.SubElement(feed, "link", href=ORIGIN + "/impact.html")
    ET.SubElement(ET.SubElement(feed, "author"), "name").text = "A. Sina Booeshaghi"
    impacts = sorted((o for o in records if o["kind"] == "impact" and o["properties"].get("updated")),
                     key=lambda o: (o["properties"]["updated"], o["id"]), reverse=True)
    if impacts:
        def iso(stamp): return stamp + "T00:00:00Z"
        ET.SubElement(feed, "updated").text = iso(impacts[0]["properties"]["updated"])
        for o in impacts[:40]:
            entry = ET.SubElement(feed, "entry")
            url = ORIGIN + o["url"]
            for key,val in (("id", url), ("title", o["label"]), ("summary", o["description"]),
                            ("published", iso(o["properties"]["documented"])),
                            ("updated", iso(o["properties"]["updated"]))):
                ET.SubElement(entry, key).text = val
            ET.SubElement(entry, "link", href=url)
        pages["/impact.atom"] = xml(feed)
    return pages
