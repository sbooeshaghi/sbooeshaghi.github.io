#!/usr/bin/env python3
"""Black-box HTML → catalog → evidence checks. Usage: python3 scripts/check-agent-discovery.py <origin>"""

import argparse
import json
import re
from collections import defaultdict
from html.parser import HTMLParser
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree


class Page(HTMLParser):
    def __init__(self, body):
        super().__init__()
        self.anchors = []
        self.metadata = []
        self.feed(body)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a" and attrs.get("href"):
            self.anchors.append(attrs)
        if tag == "link":
            self.metadata.append(attrs)

    @property
    def links(self):
        return {a["href"] for a in self.anchors}


def path(url):
    return urlsplit(url).path


def check(origin):
    tagged = set()

    def get(local, accept):
        request = Request(origin.rstrip("/") + local, headers={"Accept": accept, "User-Agent": "sina.bio-check"})
        with urlopen(request, timeout=20) as response:
            assert response.headers.get_content_type() == accept, (local, response.headers)
            body = response.read().decode()
        if accept == "text/html":
            head = body.split("</head>", 1)[0]
            assert head.count("googletagmanager.com/gtag/js?id=G-6P1ZQ0CC8F") == 1, local
            assert len(re.findall(r'gtag\("config",\s*"G-6P1ZQ0CC8F"\)', head)) == 1, local
            tagged.add(local)
        return body

    def catalog(**query):
        items = []
        while True:
            args = {**query, "offset": len(items), "limit": 50}
            page = json.loads(get("/api/search?" + urlencode(args), "application/json"))
            items.extend(page["items"])
            if len(items) == page["total"]:
                return {path(item["url"]): item for item in items}
            assert page["items"] and len(items) < page["total"], args

    works = catalog(kind="work", scope="authored")
    impacts = catalog(kind="impact")
    questions = catalog(kind="question")
    software = catalog(kind="software")
    assert works and impacts and questions
    home = Page(get("/", "text/html"))
    assert "/questions.html" in home.links
    assert "/stats" in home.links
    traffic = json.loads(get("/stats", "application/json"))
    assert "months" in traffic and "rows" not in traffic
    assert get("/stats", "text/markdown").startswith("# sina.bio traffic")
    assert any(a.get("rel") == "service-desc" and path(a["href"]) == "/openapi.json" for a in home.metadata)
    spec = json.loads(get("/openapi.json", "application/json"))
    assert {"/api/search", "/api/fetch", "/api/stats"} <= spec["paths"].keys()
    assert any(a.get("type") == "application/ld+json" and path(a["href"]) == "/graph.jsonld" for a in home.metadata)
    nodes = json.loads(get("/graph.jsonld", "application/ld+json"))["@graph"]
    ids = {node["@id"] for node in nodes}
    assert len(nodes) == len(ids)
    for collection in (works, impacts, questions, software):
        assert {o["url"] for o in collection.values()} <= ids
    def check_refs(value):
        if isinstance(value, list):
            for part in value:
                check_refs(part)
        if isinstance(value, dict):
            if "@id" in value:
                assert value["@id"] in ids, value["@id"]
            for part in value.values():
                check_refs(part)
    check_refs(nodes)
    questions_page = Page(get("/questions.html", "text/html"))
    assert {u for u in questions_page.links if u.startswith("/question/")} == set(questions)
    assert "/tools.html" in questions_page.links
    published = Page(get("/publications.html", "text/html"))
    impact_page = Page(get("/impact.html", "text/html"))
    assert {a["href"] for a in published.anchors if a.get("class") == "publication-page-link"} == set(works)
    assert {u for u in impact_page.links if u.startswith("/impact/")} == set(impacts)
    assert {u for u in Page(get("/software", "text/html")).links if u.startswith("/software/")} == set(software)
    sitemap = ElementTree.fromstring(get("/sitemap.xml", "application/xml"))
    children = {path(node.text) for node in sitemap.findall(".//{*}loc")}
    assert children == {"/sitemap-curated.xml", "/sitemap-graph.xml"}
    curated, graph = [
        {path(n.text) for n in ElementTree.fromstring(get("/sitemap-" + name + ".xml",
            "application/xml")).findall("{*}url/{*}loc")} for name in ("curated", "graph")]
    assert not curated & graph
    assert graph and all(url.startswith(("/author/", "/result/")) for url in graph)
    assert (works.keys() | impacts.keys() | questions.keys() | software.keys() | {"/tools.html", "/questions.html", "/stats"}) <= curated

    figure_count = 0
    versions = {}
    linked_impacts = set()
    linked_questions = set()
    forward, reverse = defaultdict(set), defaultdict(set)
    image_ns = "{http://www.google.com/schemas/sitemap-image/1.1}"
    mapped_images = {path(e.text) for e in ElementTree.fromstring(
        get("/sitemap-curated.xml", "application/xml")).iter(image_ns + "loc")}
    curation = {}
    for item in [*works.values(), *impacts.values(), *questions.values()]:
        url = path(item["url"])
        html = get(url, "text/html")
        human = Page(html)
        assert any(a.get("rel") == "canonical" and path(a["href"]) == url for a in human.metadata), url
        assert {"text/markdown", "application/json"} <= {
            a.get("type") for a in human.metadata if a.get("rel") == "alternate"
        }, url
        record = json.loads(get(url, "application/json"))["object"]
        assert record["id"] == item["id"] and record["url"] == item["url"], url
        metadata = record["metadata"]
        schemas = [json.loads(body) for body in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)]
        assert any(data.get("dateModified") == metadata["updated"] for data in schemas), url
        if item["kind"] in {"impact", "question"}:
            for data in schemas:
                for ref in data.get("mentions", []):
                    assert ref["@id"] in ids and path(ref["@id"]) in human.links, (url, ref)
        images = {im["contentUrl"]: im for data in schemas for im in data.get("image", [])}
        for figure in metadata.get("figures", []):
            image = images[figure["url"]]
            assert image["caption"] == figure["caption"] and image["isBasedOn"] == figure["source_url"], url
            if figure.get("license_url"):
                assert image["license"] == figure["license_url"], url
        if item["kind"] in {"impact", "question"}:
            for source in metadata["sources"]:
                assert source["url"] in human.links, (url, source)
            assert any(h in works for h in human.links), url
            for w in metadata["related_works"]:
                assert path(w["url"]) in human.links, (url, w)
                forward[path(w["url"])].add(url)
            if item["kind"] == "impact":
                curation[url] = metadata["updated"]
                assert metadata["documented"] <= metadata["updated"], url
        else:
            tab = json.loads(get("/work-data/" + metadata["slug"] + "/versions.json", "application/json"))
            entries = {v["objectId"]: v["bibtex"] for v in tab["connections"]}
            assert entries.keys() == set(metadata["version_ids"]), url
            versions.update(entries)
            linked_impacts.update(h for h in human.links if h in impacts)
            linked_questions.update(h for h in human.links if h in questions)
            for k in ("questions", "impacts"):
                for related in metadata.get(k, []):
                    assert path(related["url"]) in human.links, (url, related)
                    reverse[url].add(path(related["url"]))
            for figure in metadata.get("figures", []):
                assert path(figure["url"]) in human.links and figure["source_url"] in human.links, url
                assert path(figure["url"]) in mapped_images, figure["url"]
                image = Request(origin.rstrip("/") + path(figure["url"]), method="HEAD")
                with urlopen(image, timeout=10) as asset:
                    assert asset.headers.get_content_maintype() == "image", figure["url"]
                figure_count += 1
    published_versions = {}
    for url in sorted(p for p in curated if p.startswith("/publication/")):
        version = json.loads(get(url + "?limit=1", "application/json"))["object"]
        props = version["metadata"]
        assert props["bibtex"].strip().startswith("@") and props["updated"], url
        published_versions[version["id"]] = props["bibtex"]
        html = get(url, "text/html")
        assert 'name="citation_author"' in html and 'name="citation_title"' in html, url
        if props.get("doi"):
            assert 'name="citation_doi"' in html, url
    assert published_versions == versions and versions, "Version sitemap/API/Work citations disagree"
    # Every case with an authored Work should also be reachable in reverse,
    # including cases with multiple related papers.
    assert linked_impacts == impacts.keys(), set(impacts) - linked_impacts
    assert linked_questions == questions.keys(), set(questions) - linked_questions
    assert forward == reverse
    feed = ElementTree.fromstring(get("/impact.atom", "application/atom+xml"))
    updated = []
    for entry in feed.findall("{*}entry"):
        url = path(entry.findtext("{*}id"))
        stamp = entry.findtext("{*}updated")[:10]
        assert curation[url] == stamp, url
        updated.append(stamp)
    assert updated and updated == sorted(updated, reverse=True)
    posts = catalog(kind="post")
    for url in posts:
        html = get(url, "text/html")
        schema = next(data for text in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
                      if (data := json.loads(text)).get("@type") == "BlogPosting")
        record = json.loads(get(url, "application/json"))["object"]
        assert [a["name"] for a in schema["author"]] == record["metadata"]["authors"], url
        assert schema["datePublished"] == record["metadata"]["date"] and path(schema["@id"]) == url
        assert schema.get("image", []) == record["metadata"]["images"]
        assert {"application/json", "text/markdown"} <= {a.get("type") for a in Page(html).metadata}
        assert record["text"] in get(url, "text/markdown") and 'property="og:image"' in html, url
    for url in software:
        html = get(url, "text/html")
        assert "SoftwareSourceCode" in html and "<h1" in html and "Loading indexed object" not in html, url
    guide = catalog(q="seqcheck", kind="guide")
    assert "/tools.html" in guide
    markdown = get("/tools.html", "text/markdown")
    assert "https://github.com/sbooeshaghi/seqcheck" in markdown and "btae168" in markdown
    assert "/software/seqspec" in Page(get("/tools.html", "text/html")).links
    for url in sorted(curated - tagged):
        get(url, "text/html")
    print(f"Verified one Analytics tag per curated page ({len(curated)} URLs).")
    print(f"Verified {len(works)} authored Works, {len(versions)} citable versions, "
          f"{len(impacts)} impact permalinks, {len(questions)} questions, "
          f"{figure_count} Work figures, {len(software)} software records and {len(posts)} essays, "
          "including reciprocal links, source captions, sitemaps, the impact feed, and article metadata.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("origin", help="e.g. http://127.0.0.1:18786, or the site after deployment")
    check(cli.parse_args().origin)
