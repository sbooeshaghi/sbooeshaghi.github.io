from __future__ import annotations

import json
import sqlite3
import unittest
from html.parser import HTMLParser

from flask import Flask

from backend.object_discovery import EVIDENCE_LENGTH, PAGE_SIZE, PREVIEW_SIZE, render_object_page


class HtmlRecord(HTMLParser):
    """Inspect actual links, not URLs that occur inside script text or attributes."""

    def __init__(self, html):
        super().__init__()
        self.anchors = []
        self.links = {}
        self.meta = []
        self.schema = {}
        self.in_schema = False
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a":
            self.anchors.append(attrs.get("href"))
        elif tag == "link":
            self.links[attrs.get("type") or attrs.get("rel")] = attrs.get("href")
        elif tag == "meta":
            self.meta.append((attrs.get("name"), attrs.get("content")))
        elif tag == "script" and attrs.get("type") == "application/ld+json":
            self.in_schema = True

    def handle_data(self, data):
        if self.in_schema:
            self.schema = json.loads(data)

    def handle_endtag(self, tag):
        if tag == "script":
            self.in_schema = False


class ObjectDiscoveryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db = cls.db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        db.executescript("""
            CREATE TABLE objects(id TEXT PRIMARY KEY, kind TEXT, label TEXT, description TEXT, properties TEXT);
            CREATE TABLE routes(path TEXT PRIMARY KEY, object_id TEXT);
            CREATE TABLE connections(id TEXT PRIMARY KEY, source_id TEXT, target_id TEXT, statement TEXT);
            CREATE TABLE identifiers(object_id TEXT, namespace TEXT, value TEXT);
        """)

        def object_record(key, kind, path, title, description="", **props):
            db.execute("INSERT INTO objects VALUES (?,?,?,?,?)",
                       (key, kind, title, description, json.dumps(props)))
            db.execute("INSERT INTO routes VALUES (?,?)", (path, key))

        object_record("work:x", "work", "/work/example", "Example & study",
                      version_ids=["version:journal", "version:preprint"])
        object_record("version:journal", "publication", "/publication/example-journal", "Example & study",
                      authors=[{"name": "First Author"}, {"name": "Second Author"}],
                      work_id="work:x", doi="10.1234/example", venue="Journal of Examples", date="2026-05-01",
                      url="https://doi.org/10.1234/example", provenance="/private/locator")
        object_record("version:preprint", "publication", "/publication/example-preprint", "Example & study",
                      work_id="work:x", doi="10.1111/preprint", venue="Preprint server", year=2025,
                      url="https://example.org/manuscript/v1")
        object_record("software:tool", "software", "/software/tool", "Simple Tool", "An example tool.")
        object_record("person:p", "person", "/author/example", "Example Author")
        object_record("document:s", "source_document", "/source/example", "Public manuscript",
                      "/private/source-text", version_id="version:preprint", pdf_path="/private/copy.pdf")
        for key, namespace, value in (
            ("software:tool", "repository", "https://example.org/software"),
            ("software:tool", "package_registry", "https://example.org/package"),
            ("software:tool", "url", "file:///private/copy"),
            ("person:p", "local", "/private/identifier"),
            ("person:p", "orcid", "https://orcid.org/0000-0002-6442-4502"),
        ):
            db.execute("INSERT INTO identifiers VALUES (?,?,?)", (key, namespace, value))
        db.execute("INSERT INTO connections VALUES (?,?,?,?)",
                   ("tool-edge", "version:preprint", "software:tool", "This version introduces Simple Tool."))
        db.execute("INSERT INTO connections VALUES (?,?,?,?)",
                   ("author-edge", "version:journal", "person:p", "Authorship"))
        for i in range(PAGE_SIZE + 2):
            key = f"claim:{i:02d}"
            object_record(key, "claim", f"/claim/n-{i:02d}", f"Claim {i:02d}", source_work_id="work:x")
            db.execute("INSERT INTO connections VALUES (?,?,?,?)",
                       (f"edge:{i:02d}", key, "software:tool", f"Statement {i:02d}."))

        app = Flask("backend")
        app.testing = True

        def evidence_for(database, ids):
            return {"tool-edge": [
                {"span": "/private/no-public-source", "source": {"label": "/private/source-log"}},
                {"span": "Documented quote <text> " + "z" * (EVIDENCE_LENGTH + 10),
                 "source": {"path": "/source/example", "label": "Public manuscript"}},
            ]} if "tool-edge" in ids else {}

        @app.get("/<route>/<slug>")
        def object_page(route, slug):
            selected = db.execute(
                "SELECT o.*, r.path FROM objects o JOIN routes r ON r.object_id = o.id WHERE r.path=?",
                (f"/{route}/{slug}",),
            ).fetchone()
            return render_object_page(db, selected, origin="https://sina.bio", evidence_for=evidence_for)

        cls.client = app.test_client()

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def page(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        return response.text, HtmlRecord(response.text)

    def test_paper_links_have_version_identity_and_citation_data_without_scripts(self):
        html, work = self.page("/work/example")
        self.assertIn("/publication/example-journal", work.anchors)
        self.assertIn("/publication/example-preprint", work.anchors)
        self.assertIn("Journal of Examples · 2026-05-01", html)
        self.assertIn("Preprint server · 2025", html)
        html, journal = self.page("/publication/example-journal")
        self.assertIn("<h1>Example &amp; study</h1>", html)
        self.assertIn(("citation_doi", "10.1234/example"), journal.meta)
        self.assertEqual(journal.schema["@type"], "ScholarlyArticle")
        self.assertEqual(journal.schema["name"], "Example & study")
        self.assertEqual([v for k, v in journal.meta if k == "citation_author"], ["First Author", "Second Author"])
        self.assertEqual(journal.anchors.count("https://doi.org/10.1234/example"), 1)
        self.assertIn("/work/example", journal.anchors)
        self.assertEqual(journal.links["canonical"], "https://sina.bio/publication/example-journal")
        self.assertNotIn("/private/", html)
        _, preprint = self.page("/publication/example-preprint")
        self.assertIn("https://example.org/manuscript/v1", preprint.anchors)
        self.assertIn("https://doi.org/10.1111/preprint", preprint.anchors)
        self.assertIn("/software/tool", preprint.anchors)

    def test_software_author_source_and_representations_are_actual_links(self):
        html, tool = self.page("/software/tool")
        for href in ("https://example.org/software", "https://example.org/package",
                     "/publication/example-preprint", "/source/example", "/llms.txt"):
            self.assertIn(href, tool.anchors)
        for fmt, mime in (("json", "application/json"), ("markdown", "text/markdown")):
            url = f"/api/fetch?id=software%3Atool&format={fmt}"
            self.assertIn(url, tool.anchors)
            self.assertEqual(tool.links[mime], url)
        self.assertIn("Documented quote &lt;text&gt;", html)
        self.assertEqual(tool.schema["codeRepository"], ["https://example.org/software"])
        self.assertNotIn("author", tool.schema)
        self.assertNotIn("z" * EVIDENCE_LENGTH, html)
        self.assertNotIn("/private/", html)
        html, person = self.page("/author/example")
        description = dict(person.meta)["description"]
        self.assertIn("Example Author", description)
        self.assertIn("Example & study", description)
        self.assertIn("https://orcid.org/0000-0002-6442-4502", person.anchors)
        self.assertNotIn("/private/", html)
        html, source = self.page("/source/example")
        self.assertIn("/publication/example-preprint", source.anchors)
        self.assertNotIn("/private/", html)

    def test_every_relation_kind_has_a_bounded_preview_and_plain_html_pagination(self):
        _, overview = self.page("/software/tool")
        self.assertEqual(sum(href.startswith("/claim/") for href in overview.anchors), PREVIEW_SIZE)
        to_all = "/software/tool?related=claim&page=1#connected-records"
        self.assertIn(to_all, overview.anchors)
        _, first = self.page(to_all)
        self.assertEqual(sum(href.startswith("/claim/") for href in first.anchors), PAGE_SIZE)
        to_rest = "/software/tool?related=claim&page=2#connected-records"
        self.assertIn(to_rest, first.anchors)
        _, second = self.page(to_rest)
        self.assertIn(f"/claim/n-{PAGE_SIZE + 1:02d}", second.anchors)
        self.assertIn(to_all, second.anchors)
        self.assertIn("/software/tool#connected-records", second.anchors)


if __name__ == "__main__":
    unittest.main()
