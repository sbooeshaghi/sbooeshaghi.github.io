#!/usr/bin/env python3
"""Black-box HTML → catalog → evidence checks. Usage: python3 scripts/check-agent-discovery.py <origin>"""

import argparse
import json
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
    def get(local, accept):
        request = Request(origin.rstrip("/") + local, headers={"Accept": accept})
        with urlopen(request, timeout=20) as response:
            assert response.headers.get_content_type() == accept, (local, response.headers)
            return response.read().decode()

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
    assert "/questions.html" in Page(get("/", "text/html")).links
    questions_page = Page(get("/questions.html", "text/html"))
    assert {u for u in questions_page.links if u.startswith("/question/")} == set(questions)
    assert "/tools.html" in questions_page.links
    published = Page(get("/publications.html", "text/html"))
    impact_page = Page(get("/impact.html", "text/html"))
    assert {a["href"] for a in published.anchors if a.get("class") == "publication-page-link"} == set(works)
    assert {u for u in impact_page.links if u.startswith("/impact/")} == set(impacts)
    assert {u for u in Page(get("/software", "text/html")).links if u.startswith("/software/")} == set(software)
    sitemap = ElementTree.fromstring(get("/sitemap.xml", "application/xml"))
    listed = {path(node.text) for node in sitemap.findall(".//{*}loc")}
    assert (works.keys() | impacts.keys() | questions.keys() | software.keys() | {"/tools.html", "/questions.html"}) <= listed

    figure_count = 0
    linked_impacts = set()
    for item in [*works.values(), *impacts.values(), *questions.values()]:
        url = path(item["url"])
        human = Page(get(url, "text/html"))
        assert any(a.get("rel") == "canonical" and path(a["href"]) == url for a in human.metadata), url
        assert {"text/markdown", "application/json"} <= {
            a.get("type") for a in human.metadata if a.get("rel") == "alternate"
        }, url
        record = json.loads(get(url, "application/json"))["object"]
        assert record["id"] == item["id"] and record["url"] == item["url"], url
        metadata = record["metadata"]
        if item["kind"] in {"impact", "question"}:
            for source in metadata["sources"]:
                assert source["url"] in human.links, (url, source)
            assert any(h in works for h in human.links), url
        else:
            linked_impacts.update(h for h in human.links if h in impacts)
            for figure in metadata.get("figures", []):
                assert path(figure["url"]) in human.links and figure["source_url"] in human.links, url
                image = Request(origin.rstrip("/") + path(figure["url"]), method="HEAD")
                with urlopen(image, timeout=10) as asset:
                    assert asset.headers.get_content_maintype() == "image", figure["url"]
                figure_count += 1
    # Every case with an authored Work should also be reachable in reverse,
    # including cases with multiple related papers.
    assert linked_impacts == impacts.keys(), set(impacts) - linked_impacts
    for url in software:
        html = get(url, "text/html")
        assert "SoftwareSourceCode" in html and "<h1" in html and "Loading indexed object" not in html, url
    guide = catalog(q="seqcheck", kind="guide")
    assert "/tools.html" in guide
    markdown = get("/tools.html", "text/markdown")
    assert "https://github.com/sbooeshaghi/seqcheck" in markdown and "btae168" in markdown
    assert "/software/seqspec" in Page(get("/tools.html", "text/html")).links
    print(f"Verified {len(works)} authored Works, {len(impacts)} impact permalinks, {len(questions)} questions, "
          f"{figure_count} Work figures, {len(software)} software records, sitemap coverage, and the searchable tools guide.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("origin", help="e.g. http://127.0.0.1:18786, or the site after deployment")
    check(cli.parse_args().origin)
