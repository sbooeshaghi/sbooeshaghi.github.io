from __future__ import annotations

import importlib.util
import gzip
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch
from pathlib import Path
from xml.etree.ElementTree import fromstring


ROOT = Path(__file__).resolve().parents[1]


def load_script(name: str):
    path = ROOT / "scripts" / name
    module_name = name.removesuffix(".py").replace("-", "_")
    spec = importlib.util.spec_from_file_location(module_name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(module)
    return module


def load_builder():
    return load_script("build-site-db.py")


class StageTest(unittest.TestCase):
    def test_stage_excludes_raw_post_markdown(self):
        stager = load_script("stage-site.py")
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "source"
            destination = Path(temporary) / "destination"
            source.mkdir()
            (destination / "posts").mkdir(parents=True)
            (destination / "posts" / "stale.md").write_text("stale private draft")
            (destination / "stale.txt").write_text("stale public file")
            for name in stager.ROOT_FILES:
                (source / name).write_text(name)
            for name in stager.PUBLIC_DIRECTORIES:
                (source / name).mkdir()
                (source / name / "public.txt").write_text("public")
            (source / "posts" / "published.html").write_text("published")
            (source / "posts" / "draft.md").write_text("unpublished")
            (source / "db").mkdir()
            for name in stager.PUBLIC_DATABASE_FILES:
                (source / "db" / name).write_text("{}")

            stager.copy_site(source, destination)

            self.assertTrue((destination / "impact.html").is_file())
            self.assertTrue((destination / "impact.js").is_file())
            self.assertTrue((destination / "db" / "work-figures.json").is_file())
            self.assertTrue((destination / "posts" / "published.html").is_file())
            self.assertFalse((destination / "posts" / "draft.md").exists())
            self.assertFalse((destination / "posts" / "stale.md").exists())
            self.assertFalse((destination / "stale.txt").exists())


class SiteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.directory = Path(cls.temporary.name)
        cls.site = cls.directory / "site"
        cls.site.mkdir()
        (cls.site / "index.html").write_text("<html><head></head><body>home</body></html>")
        (cls.site / "tools.html").write_text(
            '<meta name="description" content="Research tool guide"><main><h1>Tools</h1>'
            '<p>A tool for <a href="https://example.org/barcode">barcode checks</a>.</p></main>'
        )
        figure_path = cls.site / "img" / "work-figures" / "test-figure-1.png"
        figure_path.parent.mkdir(parents=True)
        figure_path.write_bytes(b"test image")
        cls.work_figure = {
            "label": "Figure 1",
            "caption": "An exact source caption with < and & characters.",
            "url": "/img/work-figures/test-figure-1.png",
            "source_url": "https://example.org/paper#fig1",
            "publication_doi": "10.1234/test",
            "credit": "Test Author (2026)",
            "license_url": "https://creativecommons.org/licenses/by/4.0/",
            "width": 1000,
            "height": 600,
        }
        (cls.site / "img" / "impact").mkdir(parents=True)
        (cls.site / "img" / "impact" / "test-figure.png").touch()
        (cls.site / "impact.html").write_text(
            """
            <p>Collection introduction.</p>
            <article class="impact-card" id="versioned-method" data-impact-card>
              <header>
                <time class="impact-date" datetime="2026-09-14">September 14, 2026</time>
                <h2>Version one helped a team validate a method</h2>
                <a class="impact-paper-pill" href="https://www.biorxiv.org/content/10.1101/2026.08.14.123456v1">Test Work v1</a>
              </header>
              <p class="impact-description">The team used the preprint method.</p>
              <section class="impact-sources">
                <ul><li><a href="https://example.org/method">Methods</a></li></ul>
              </section>
            </article>
            <article class="impact-card" id="chamber-testing" data-impact-card>
              <header>
                <time class="impact-date" datetime="2026-08">August 2026</time>
                <h2>A Test Work helped researchers test a chamber</h2>
                <a class="impact-paper-pill" title="A Test Work · Journal, 2026"
                   href="https://doi.org/10.1234/TEST">Test Work</a>
              </header>
              <p class="impact-description">The team built <strong>three</strong> pilot chambers.</p>
              <details>
                <figure class="impact-figure">
                  <a href="https://example.org/paper#fig1"><img src="/img/impact/test-figure.png" alt="Pilot chamber." /></a>
                  <figcaption>One chamber. <a href="https://example.org/paper#fig1">Fig. 1</a> ·
                    <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>
                  </figcaption>
                </figure>
                <section class="impact-sources">
                  <ul>
                    <li><a href="https://example.org/paper">An <em>independent</em> study</a> — “three pilot chambers”.</li>
                  </ul>
                </section>
              </details>
            </article>
            """
        )
        (cls.site / "object.html").write_text("object shell")
        (cls.site / "llms.txt").write_text("# Test agent index")
        (cls.site / "works").mkdir()
        (cls.site / "works" / "test.html").write_text("rich work page")
        (cls.site / "posts").mkdir()
        (cls.site / "posts" / "test-post.html").write_text("published post")
        (cls.site / "posts" / "test-post.md").write_text(
            "---\ntitle: Test post\n---\n\nThe orchid lattice appears in this post."
        )
        (cls.site / "posts" / "draft.md").write_text(
            "The unpublished axolotl theorem remains a draft."
        )
        (cls.site / "blog.html").write_text(
            """
            <a class="post-card" href="posts/test-post.html">
              <span class="post-card-title">An Indexed Post</span>
              <time class="post-card-date" datetime="2026-08-28">August 28, 2026</time>
              <span class="post-card-summary">A concise post description.</span>
            </a>
            """
        )
        (cls.site / "db").mkdir()
        (cls.site / "db" / "publications.json").write_text(
            '[{"title":"Test","summary_for":"work:test","summary":"A selected work.","links":[]}]'
        )
        (cls.site / "db" / "questions.json").write_text(json.dumps([
            {"slug": "layer-boundaries", "question": "Which cells mark a tissue boundary?",
             "answer": "We compared cell neighborhoods across a tissue section.",
             "work_id": "work:test", "sources": [{"title": "Fig. 2", "url": "https://example.org/paper#fig2"}]},
            {"slug": "paired-measurements", "question": "Can two measurements disagree?",
             "answer": "We tested each measurement separately.", "work_id": "work:test",
             "sources": [{"title": "Results", "url": "https://example.org/paper#results"}]},
        ]))
        for name in ("cited-by.json", "publication-authors.json"):
            (cls.site / "db" / name).write_text('{"works": {}}')
        (cls.site / "db" / "links.json").write_text(
            json.dumps(
                [
                    {
                        "url": "https://example.org/marmot-observatory",
                        "title": "Marmot Observatory",
                        "description": "A field guide to observing alpine marmots.",
                    }
                ]
            )
        )
        (cls.site / "db" / "quotes.json").write_text(
            json.dumps(
                [
                    {
                        "text": "The river remembers every careful stone.",
                        "origin": "Test proverb",
                        "url": "https://example.org/proverb",
                    }
                ]
            )
        )

        graph = {
            "schema_version": "resource-index-v0",
            "objects": [
                {
                    "id": "work:test",
                    "kind": "work",
                    "label": "A Test Work",
                    "description": "A compact description.",
                    "properties": {
                        "aliases": ["Test Work Alias"],
                        "slug": "test",
                        "identifiers": [
                            {"namespace": "local", "value": "local-secret-work"}
                        ],
                        "provenance": ["/private/work-provenance.json"],
                    },
                },
                {
                    "id": "person:test",
                    "kind": "person",
                    "label": "Test Author",
                    "description": "Test Author",
                    "properties": {
                        "aliases": ["T. Author"],
                        "identifiers": [
                            {
                                "namespace": "orcid",
                                "value": "https://orcid.org/0000-0000-0000-0001",
                            }
                        ],
                        "provenance": ["/private/person-provenance.json"],
                    },
                },
                {
                    "id": "publication:test",
                    "kind": "publication",
                    "label": "A Test Work (journal)",
                    "description": "The journal version.",
                    "properties": {"work_id": "work:test", "doi": "10.1234/test"},
                },
                {
                    "id": "publication:test-v1",
                    "kind": "publication",
                    "label": "A Test Work (v1)",
                    "properties": {
                        "work_id": "work:test",
                        "doi": "10.1101/2026.08.14.123456",
                        "url": "https://www.biorxiv.org/content/10.1101/2026.08.14.123456v1?versioned=true",
                    },
                },
                {
                    "id": "claim:test",
                    "kind": "claim",
                    "label": "The test has a grounded claim.",
                    "description": "The test has a grounded claim.",
                    "properties": {
                        "claim_position": 7,
                        "source_work_id": "work:test",
                        "identifiers": [
                            {"namespace": "local", "value": "local-secret-claim"}
                        ],
                        "provenance": ["/private/claim-provenance.json"],
                    },
                },
                {
                    "id": "document:test",
                    "kind": "source_document",
                    "label": "test-source.pdf",
                    "description": "/private/source/path.txt",
                    "properties": {
                        "document_kind": "manuscript",
                        "page_count": 2,
                        "pdf_path": "/private/source/test-source.pdf",
                        "identifiers": [
                            {"namespace": "local", "value": "local-secret-document"}
                        ],
                    },
                },
            ],
            "connections": [
                {
                    "id": "connection:author",
                    "source": "work:test",
                    "target": "person:test",
                    "statement": "Test Author wrote A Test Work.",
                    "evidence": [],
                    "properties": {},
                },
                {
                    "id": "connection:claim",
                    "source": "work:test",
                    "target": "claim:test",
                    "statement": "A Test Work makes this claim.",
                    "evidence": [
                        {
                            "source": "source:text:document:test",
                            "span": "This exact sentence supports the claim.",
                            "properties": {"document_id": "document:test"},
                        }
                    ],
                    "properties": {},
                },
            ],
            "sources": [
                {
                    "id": "source:text:document:test",
                    "kind": "text",
                    "label": "private-source.txt",
                    "locator": "/private/source/path.txt",
                    "properties": {"document_id": "document:test"},
                }
            ],
        }
        (cls.site / "db" / "work-figures.json").write_text(
            json.dumps({
                "schema_version": "work-figures-v1",
                "works": {"work:test": [cls.work_figure]},
            })
        )
        source = cls.directory / "graph.json"
        source.write_text(json.dumps(graph))
        database = cls.directory / "site.sqlite"
        load_builder().build(source, database, cls.site)
        with closing(sqlite3.connect(database)) as built:
            cls.database_text = " ".join(
                str(value)
                for table, column in [
                    ("objects", "description"),
                    ("objects", "content"),
                    ("objects", "url"),
                    ("objects", "properties"),
                    ("identifiers", "value"),
                    ("sources", "locator"),
                    ("sources", "properties"),
                    ("connections", "properties"),
                    ("evidence", "properties"),
                    ("search_fts", "description"),
                    ("search_fts", "content"),
                    ("search_fts", "identifiers"),
                ]
                for (value,) in built.execute(f"SELECT {column} FROM {table}")
            )

        os.environ["SITE_ROOT"] = str(cls.site)
        os.environ["SITE_DATABASE"] = str(database)
        os.environ["SITE_ORIGIN"] = "https://sina.bio"
        sys.path.insert(0, str(ROOT))
        from backend.app import create_app

        cls.app = create_app()
        cls.app.config.update(TESTING=True)
        cls.client = cls.app.test_client()

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def test_health(self):
        response = self.client.get("/healthz")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json, {"status": "ok"})

    def test_object_route_and_public_projection(self):
        response = self.client.get("/api/objects/work/a-test-work")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["object"]["label"], "A Test Work")
        self.assertEqual(response.json["relation_counts"], {"claim": 1, "person": 1})
        self.assertNotIn("work:test", json.dumps(response.json))

    def test_relation_evidence_links_to_source_object(self):
        response = self.client.get(
            "/api/objects/work/a-test-work/relations?kind=claim"
        )
        self.assertEqual(response.status_code, 200)
        evidence = response.json["items"][0]["evidence"][0]
        self.assertEqual(evidence["span"], "This exact sentence supports the claim.")
        self.assertEqual(evidence["source"]["label"], "test-source.pdf")
        self.assertEqual(evidence["source"]["path"], "/source/test-source-pdf")
        self.assertNotIn("/private/", json.dumps(response.json))

    def test_search_uses_one_shape_for_every_public_kind(self):
        cases = [
            ("barcode checks", "guide"),
            ("grounded claim", "claim"),
            ("orchid lattice", "post"),
            ("alpine marmots", "link"),
            ("careful stone", "quote"),
            ("pilot chambers", "impact"),
            ("cell neighborhoods", "question"),
        ]
        for query, kind in cases:
            with self.subTest(kind=kind):
                response = self.client.get(
                    "/api/search", query_string={"q": query, "kind": kind}
                )
                self.assertEqual(response.status_code, 200)
                item = response.json["items"][0]
                self.assertEqual(item["kind"], kind)
                self.assertEqual(
                    set(item), {"id", "kind", "title", "description", "url"}
                )

    def test_search_lists_a_collection_without_a_query(self):
        response = self.client.get("/api/search?kind=post")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["total"], 1)
        self.assertEqual(response.json["limit"], 20)
        self.assertEqual(response.json["offset"], 0)
        self.assertEqual(response.json["items"][0]["id"], "post:test-post")

    def test_search_lists_and_paginates_impact_cards_newest_first(self):
        cards = self.client.get("/api/search?kind=impact&limit=1").json
        self.assertEqual(cards["total"], 2)
        self.assertEqual(cards["items"][0]["id"], "impact:versioned-method")
        self.assertEqual(cards["items"][0]["url"], "https://sina.bio/impact/versioned-method")
        next_page = self.client.get("/api/search?kind=impact&limit=1&offset=1").json
        self.assertEqual(next_page["items"][0]["id"], "impact:chamber-testing")
        introduction = self.client.get("/api/search?kind=impact&q=collection+introduction").json
        self.assertEqual(introduction["total"], 0)

    def test_search_requires_a_query_or_collection(self):
        response = self.client.get("/api/search")
        self.assertEqual(response.status_code, 400)
        self.assertIn("kind to list", response.json["error"])
        self.assertEqual(response.json["example"], "/api/search?kind=post")

    def test_selected_works_and_explicit_scope(self):
        for params in ({"kind": "work", "scope": "authored"},
                       {"kind": "work", "scope": "authored", "q": "test"}):
            page = self.client.get("/api/search", query_string=params).json
            self.assertEqual([row["id"] for row in page["items"]], ["work:test"])
        self.assertEqual(self.client.get("/api/search?kind=post&scope=authored").status_code, 400)
        self.assertIn('href="/work/a-test-work"', self.client.get("/publications.html").text)

    def test_work_summary_is_searchable_without_replacing_a_version_summary(self):
        search = self.client.get("/api/search?q=selected&kind=work").json["items"]
        self.assertEqual([(item["id"], item["description"]) for item in search],
                         [("work:test", "A selected work.")])
        for object_id, description in (("work:test", "A selected work."),
                                       ("publication:test", "The journal version.")):
            fetched = self.client.get("/api/fetch", query_string={"id": object_id}).json["object"]
            self.assertEqual(fetched["description"], description)

    def test_representations_on_the_canonical_url(self):
        path = "/work/a-test-work"
        raw = self.client.get(path, headers={"Accept": "text/html, */*;q=0.8"})
        self.assertEqual(raw.mimetype, "text/html")
        self.assertIn("Accept", raw.vary)
        data = self.client.get(path, headers={"Accept": "application/json"})
        self.assertEqual(data.json, self.client.get("/api/fetch?id=work:test").json)
        self.assertIn('type="text/html"', data.headers["Link"])
        markdown = self.client.get(path + "?limit=1", headers={"Accept": "text/markdown"})
        self.assertEqual(markdown.mimetype, "text/markdown")
        self.assertIn("id=work%3Atest", markdown.text.split("Next connections:")[-1])
        self.assertEqual(self.client.get("/work/missing", headers={"Accept": "application/json"}).status_code, 404)

    def test_work_without_a_citation_record_shows_zero(self):
        html = self.client.get("/publications.html").text
        self.assertIn('class="publication-citation-metric" aria-label="0 citations"', html)
        self.assertIn('<span class="publication-citation-number">0</span>', html)

    def test_traffic_only_counts_public_targets_and_known_sources(self):
        from backend.dashboard import read_counts
        with tempfile.TemporaryDirectory() as folder, patch("backend.discovery_admin.STATE", Path(folder)):
            human = {"User-Agent": "Mozilla/5.0 Firefox/131", "Referer": "https://scholar.google.com/?private"}
            bot = {"User-Agent": "OAI-SearchBot/1.0"}
            work = "/work/a-test-work"
            for path in ["/healthz", "/dashboard", "/backend/dashboard.html", "/crawls.sqlite"]:
                self.assertEqual(self.client.get(path, headers=human).status_code, 200 if path == "/healthz" else 404)
            self.client.get(work, headers={**human, "Sec-Purpose": "prefetch"})
            self.client.get(work, headers={"User-Agent": "sina.bio-check"})
            self.client.head(work, headers=bot)
            self.client.get(work + "?q=private", headers=human)
            self.client.get("/api/fetch?id=work:test&format=markdown", headers=bot)
            self.client.get("/api/search?q=private", headers=human)
            self.client.get("/api/objects/work/a-test-work/relations", headers=bot)
            rows = read_counts(Path(folder))
            self.assertEqual({row[1:] for row in rows}, {
                ("browser", "scholar.google.com", "Page", work, "HTML", 1),
                ("agent", "OAI-SearchBot", "/api/fetch", work, "Markdown", 1),
                ("agent", "OAI-SearchBot", "/api/objects/<route_kind>/<slug>/relations", work, "JSON", 1),
                ("other", "Browser client", "/api/search", "", "JSON", 1),
            })
            self.assertNotIn(b"private", (Path(folder) / "crawls.sqlite").read_bytes())

    def test_private_attribution_separates_referrer_link_request_and_format(self):
        from backend import dashboard
        from backend.app import connect

        bot = {"User-Agent": "Googlebot/2.1 private-client"}
        work = "/work/a-test-work"
        with tempfile.TemporaryDirectory() as folder, patch("backend.discovery_admin.STATE", Path(folder)):
            def visit(url, **headers):
                response = self.client.get(url, headers={**bot, **headers})
                self.assertEqual(response.status_code, 200)
                response.close()

            visit(work + "?utm_source=x&utm_medium=social&utm_campaign=private-id",
                  **{"User-Agent": "Firefox/129", "Referer": "https://github.com/private?q=private"})
            visit("/api/fetch?id=claim:test&format=md", Referer="https://sina.bio" + work + "?private")
            visit("/api/fetch?id=claim:test", Accept="*/*")
            visit(work, Accept="text/markdown", Referer="https://sina.bio/work/private")
            visit("/api/search?kind=claim&q=privatezzz&utm_source=private")
            visit("/api/search?kind=claim")
            visit("/api/stats?format=md", Referer="https://sina.bio/llms.txt")
            rows = dashboard.read_counts(Path(folder), attribution=True)
            self.assertEqual(sum(row[6] for row in rows), 7)
            self.assertIn(("github.com", "source: x · medium: social", "Default", ""), [r[7:] for r in rows])
            self.assertEqual({(r[5],r[7],r[9]) for r in rows if r[3]=="/api/fetch"}, {
                ("Markdown", work, "Format in URL"), ("JSON", "Direct / unknown", "Default")})
            self.assertIn(("Internal · Work", "", "Listed in Accept", ""), [r[7:] for r in rows])
            self.assertIn(("/llms.txt", "", "Fixed format", ""), [r[7:] for r in rows])
            self.assertEqual({r[10] for r in rows if r[3]=="/api/search"}, {"No results · claim", "List · claim"})
            self.assertNotIn(b"private", (Path(folder) / "crawls.sqlite").read_bytes())
            with connect() as db:
                report = dashboard.render(rows, db, authored=["work:test"])
            payload = json.loads(report.split('id="traffic-data">')[1].split("</script>")[0])
            self.assertEqual({t[3]: t[4] for t in payload["targets"]},
                             {"work:test": "work:test", "claim:test": "work:test"})

    def test_work_data_loads_resolve_to_the_same_work_without_creating_a_view(self):
        from backend import dashboard

        data = self.site / "work-data" / "test"
        data.mkdir(parents=True, exist_ok=True)
        (data / "figures.json").write_text("[]")
        work = "/work/a-test-work"
        with tempfile.TemporaryDirectory() as folder, patch("backend.discovery_admin.STATE", Path(folder)):
            headers = {"User-Agent": "Mozilla/5.0 Firefox/131", "Referer": "https://sina.bio" + work}
            response = self.client.get("/work-data/test/figures.json", headers=headers)
            self.assertEqual(response.status_code, 200)
            response.close()
            rows = dashboard.read_counts(Path(folder), attribution=True)
            self.assertEqual([r[1:] for r in rows], [
                ("other", "Browser client", "Work tab", work, "JSON", 1,
                 work, "", "Fixed format", "Work tab · figures")])

    def test_public_stats_are_delayed_and_suppress_small_groups(self):
        from backend import traffic
        with tempfile.TemporaryDirectory() as folder, patch("backend.discovery_admin.STATE", Path(folder)), \
                patch("backend.app.datetime") as clock:
            from datetime import date
            clock.now.return_value.date.return_value = date(2026, 12, 28)
            self.assertIn('href="/stats?format=json"', self.client.get("/stats").text)
            self.assertEqual(self.client.get("/stats?format=json").json["months"], [])
            with closing(sqlite3.connect(Path(folder) / "crawls.sqlite")) as db, db:
                traffic.increment(db, ("other", "Unknown client", "Page", "/", "HTML"))
                db.execute("DELETE FROM traffic")
                db.executemany("INSERT INTO traffic VALUES(?,?,?,?,?,?,?)", [
                    ("2027-01-12", "browser", "secret", "Page", "/work/a-test-work", "HTML", 9587),
                    ("2027-01-14", "agent", "ClaudeBot", "Page", "/", "HTML", 9),
                    ("2027-01-16", "agent", "bingbot", "Page", "/", "HTML", 1),
                    ("2026-12-18", "browser", "secret", "Page", "/work/a-test-work", "HTML", 6),
                    ("2026-12-19", "browser", "private", "Page", "/impact/chamber-testing", "HTML", 9),
                    ("2026-12-20", "agent", "bingbot", "/api/search", "", "JSON", 30),
                    ("2026-12-20", "agent", "ClaudeBot", "/api/search", "", "Markdown", 5),
                    ("2026-12-20", "agent", "Googlebot", "Page", "/", "HTML", 70),
                    ("2026-12-20", "other", "Unknown client", "/api/fetch", "/work/a-test-work", "Markdown", 5),
                ])
                db.execute("CREATE TABLE traffic_months AS SELECT day AS month, channel, source, action, "
                           "target, format, hits FROM traffic WHERE 0")
                db.execute("INSERT INTO traffic_months VALUES('2026-12-01','browser','secret','Page',"
                           "'/work/a-test-work','HTML',4)")

            clock.now.return_value.date.return_value = date(2027, 1, 20)
            page = self.client.get("/stats")
            self.assertIn("December 2026", page.text)
            self.assertIn("Accept", page.vary)
            self.assertEqual(page.text.count("googletagmanager.com/gtag/js"), 1)
            doc = self.client.get("/stats", headers={"Accept": "application/json"})
            self.assertEqual(doc.json["months"], [{"month": "2026-12", "browser_views": 19,
                                                   "agent_requests": 105, "api_requests": 40}])
            self.assertEqual(doc.json["agents"], [{"label": "Googlebot", "requests": 70}])
            self.assertEqual(doc.json["most_viewed"]["work"][0]["views"], 10)
            self.assertEqual(len(doc.json["api_formats"]), 2)
            md = self.client.get("/stats?month=2026-12&format=md")
            self.assertEqual(md.mimetype, "text/markdown")
            for response in (page, doc, md):
                self.assertIn("A Test Work", response.text)
                for hidden in ["secret", "private", "9587", "ClaudeBot", "bingbot", "chamber-testing"]:
                    self.assertNotIn(hidden, response.text)
            self.assertEqual(self.client.get("/stats?month=2027-01").status_code, 404)
            self.assertEqual(self.client.get("/stats?format=csv").status_code, 400)
            self.assertEqual(set(self.client.get("/api/stats").json), {"objects", "connections"})
            clock.now.return_value.date.return_value = date(2027, 2, 1)
            january = self.client.get("/stats?format=json").json
            self.assertEqual(january["selected_month"], "2027-01")
            self.assertEqual(january["months"][0]["agent_requests"], 10)
            self.assertEqual(january["agents"], [])
            self.assertIsNone(january["months"][0]["api_requests"])
            self.assertNotIn("ClaudeBot", self.client.get("/stats").text)
            self.assertEqual(self.client.get("/stats?month=2026-12&format=json").json["agents"],
                             doc.json["agents"])

    def test_owner_controls_are_private_except_the_configured_public_proofs(self):
        with tempfile.TemporaryDirectory() as folder, patch("backend.discovery_admin.STATE", Path(folder)):
            (Path(folder) / "google").write_text("sample123_TEST")
            (Path(folder) / "bing").write_text("abc123456789")
            (Path(folder) / "indexnow").write_text("d" * 32)
            html = self.client.get("/").text
            self.assertIn('name="google-site-verification" content="sample123_TEST"', html)
            self.assertIn('name="msvalidate.01" content="abc123456789"', html)
            self.assertNotIn("d" * 32, html)
            self.assertEqual(self.client.get("/" + "d" * 32 + ".txt").text, "d" * 32)
            for path in ("/" + "b" * 32 + ".txt", "/google", "/bing", "/indexnow", "/crawls.sqlite"):
                self.assertEqual(self.client.get(path).status_code, 404)

    def test_script_free_collections(self):
        html = self.client.get("/links.html").text
        self.assertIn('class="curated-link-title" href="https://example.org/marmot-observatory"', html)
        self.assertIn('class="quote-copy-button"', html)
        guide = self.client.get("/tools.html", headers={"Accept": "text/markdown"})
        self.assertIn("[barcode checks](https://example.org/barcode)", guide.text)

    def test_questions_show_the_answer_and_evidence_without_javascript(self):
        html = self.client.get("/questions.html").text
        self.assertIn("<h1>Questions</h1>", html)
        self.assertIn("We compared cell neighborhoods", html)
        self.assertIn('href="https://example.org/paper#fig2"', html)
        self.assertIn('href="/tools.html"', html)
        ids = ["layer-boundaries", "paired-measurements"]
        self.assertLess(html.index("/question/" + ids[0]), html.index("/question/" + ids[1]))
        results = self.client.get("/api/search?kind=question").json
        self.assertEqual([item["id"] for item in results["items"]], ["question:" + slug for slug in ids])
        path = "/question/layer-boundaries"
        detail = self.client.get(path)
        self.assertIn("<h1>Which cells mark a tissue boundary?</h1>", detail.text)
        self.assertIn('href="/work/a-test-work"', detail.text)
        self.assertIn('type="application/json" href="/api/fetch?id=question%3Alayer-boundaries"', detail.text)
        obj = self.client.get(path, headers={"Accept": "application/json"}).json["object"]
        self.assertEqual(obj["metadata"]["related_works"][0]["id"], "work:test")
        self.assertEqual(obj["metadata"]["related_works"][0]["url"], "https://sina.bio/work/a-test-work")
        md = self.client.get(path, headers={"Accept": "text/markdown"}).text
        self.assertIn("[Fig. 2](https://example.org/paper#fig2)", md)
        self.assertIn("We compared cell neighborhoods", md)
        self.assertEqual(self.client.get("/question/missing").status_code, 404)

    def test_question_requires_an_indexed_work_and_a_citable_source(self):
        builder = load_builder()
        works = {"work:test": {"id": "work:test", "label": "Test", "url": "/work/test"}}
        card = json.loads((self.site / "db/questions.json").read_text())[0]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "db").mkdir()
            for change in ({"work_id": "work:missing"}, {"sources": []},
                           {"sources": [{"title": "Draft", "url": "file:///draft"}]}):
                with self.subTest(change=change):
                    (root / "db/questions.json").write_text(json.dumps([{**card, **change}]))
                    with self.assertRaisesRegex(ValueError, "layer-boundaries"):
                        builder.question_objects(root, works)

    def test_search_markdown_is_compact_and_directly_fetchable(self):
        response = self.client.get(
            "/api/search?kind=post", headers={"Accept": "text/markdown"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "text/markdown")
        self.assertIn("Accept", response.headers["Vary"])
        self.assertIn("# sina.bio search", response.text)
        self.assertIn("ID: `post:test-post`", response.text)
        self.assertIn(
            "https://sina.bio/api/fetch?id=post%3Atest-post&format=markdown",
            response.text,
        )

    def test_unpublished_post_draft_is_not_indexed(self):
        response = self.client.get("/api/search?q=axolotl+theorem")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["items"], [])
        self.assertEqual(response.json["total"], 0)

    def test_fetch_returns_full_post_in_the_shared_object_shape(self):
        response = self.client.get("/api/fetch?id=post:test-post")
        self.assertEqual(response.status_code, 200)
        obj = response.json["object"]
        self.assertEqual(obj["kind"], "post")
        self.assertEqual(obj["title"], "An Indexed Post")
        self.assertIn("orchid lattice", obj["text"])
        self.assertEqual(obj["metadata"]["content_type"], "text/markdown")
        self.assertEqual(response.json["connections"]["total"], 0)

    def test_fetch_impact_returns_structured_sources_figures_and_related_works(self):
        response = self.client.get("/api/fetch?id=impact:chamber-testing")
        self.assertEqual(response.status_code, 200)
        obj = response.json["object"]
        self.assertEqual(obj["text"], "The team built three pilot chambers.")
        metadata = obj["metadata"]
        self.assertEqual(metadata["date"], "2026-08")
        self.assertEqual(
            metadata["sources"],
            [
                {
                    "title": "An independent study",
                    "url": "https://example.org/paper",
                    "note": "“three pilot chambers”.",
                }
            ],
        )
        figure = metadata["figures"][0]
        self.assertEqual(figure["url"], "https://sina.bio/img/impact/test-figure.png")
        self.assertEqual(figure["alt"], "Pilot chamber.")
        self.assertEqual(figure["caption"], "One chamber. Fig. 1 · CC BY 4.0")
        self.assertEqual(figure["source_url"], "https://example.org/paper#fig1")
        self.assertEqual(figure["caption_links"][-1]["url"], "https://creativecommons.org/licenses/by/4.0/")
        work = metadata["related_works"][0]
        self.assertEqual(work["id"], "work:test")
        self.assertEqual(work["citation_url"], "https://doi.org/10.1234/TEST")
        related = self.client.get("/api/fetch", query_string={"id": work["id"]})
        self.assertEqual(related.json["object"]["title"], "A Test Work")

    def test_impact_preserves_versioned_citation_and_supports_markdown(self):
        card = self.client.get("/api/fetch?id=impact:versioned-method").json["object"]
        self.assertEqual(card["metadata"]["date"], "2026-09-14")
        self.assertEqual(card["metadata"]["figures"], [])
        work = card["metadata"]["related_works"][0]
        self.assertEqual(work["id"], "work:test")
        self.assertEqual(
            work["citation_url"], "https://www.biorxiv.org/content/10.1101/2026.08.14.123456v1"
        )
        response = self.client.get("/api/fetch?id=impact:versioned-method&format=markdown")
        self.assertEqual(response.mimetype, "text/markdown")
        self.assertIn('id: "impact:versioned-method"', response.text)
        self.assertIn(work["citation_url"], response.text)

    def test_impact_builder_rejects_unresolved_related_works(self):
        with self.assertRaisesRegex(ValueError, "versioned-method.*expected one Work"):
            load_builder().published_impact_objects(self.site, [])

    def test_impact_card_date_preserves_precision_and_rejects_invalid_calendar_dates(self):
        date_for = load_builder().impact_card_date
        for stamp in ("2026", "2026-08", "2026-09-14"):
            card = fromstring(f'<article><header><time datetime="{stamp}">Date</time></header></article>')
            self.assertEqual(date_for(card), stamp)
        for stamp in ("", "2026-13", "2025-02-29"):
            card = fromstring(f'<article><header><time datetime="{stamp}">Date</time></header></article>')
            with self.assertRaisesRegex(ValueError, "requires a valid date"):
                date_for(card)

    def test_impact_builder_rejects_cards_out_of_date_order(self):
        graph = json.loads((self.directory / "graph.json").read_text())
        html = (self.site / "impact.html").read_text()
        later_chamber_date = html.replace('datetime="2026-08"', 'datetime="2026-10"')
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "impact.html").write_text(later_chamber_date)
            with self.assertRaisesRegex(ValueError, "newest first.*chamber-testing"):
                load_builder().published_impact_objects(root, graph["objects"])

    def test_fetch_returns_grounded_scientific_connections(self):
        response = self.client.get("/api/fetch?id=claim:test")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["object"]["id"], "claim:test")
        connection = response.json["connections"]["items"][0]
        self.assertEqual(
            connection["evidence"][0]["span"],
            "This exact sentence supports the claim.",
        )
        self.assertEqual(
            connection["evidence"][0]["source"],
            {
                "id": "document:test",
                "title": "test-source.pdf",
                "url": "https://sina.bio/source/test-source-pdf",
            },
        )

    def test_fetch_work_returns_figure_caption_and_citable_provenance(self):
        response = self.client.get("/api/fetch?id=work:test")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json["object"]["metadata"]["figures"],
            [{**self.work_figure, "url": f"https://sina.bio{self.work_figure['url']}"}],
        )
        with self.client.get(self.work_figure["url"]) as image:
            self.assertEqual(image.status_code, 200)
            self.assertEqual(image.mimetype, "image/png")

    def test_fetch_exposes_safe_metadata_but_not_pipeline_provenance(self):
        claim = self.client.get("/api/fetch?id=claim:test").json["object"]
        self.assertEqual(
            claim["metadata"],
            {"claim_position": 7, "source_work_id": "work:test"},
        )
        author = self.client.get("/api/fetch?id=person:test").json["object"]
        self.assertEqual(author["metadata"], {"aliases": ["T. Author"]})
        self.assertEqual(
            author["identifiers"],
            [
                {
                    "namespace": "orcid",
                    "value": "https://orcid.org/0000-0000-0000-0001",
                }
            ],
        )
        self.assertNotIn("provenance", json.dumps([claim, author]))

    def test_fetch_markdown_includes_content_connections_and_evidence(self):
        response = self.client.get(
            "/api/fetch?id=claim:test&format=markdown"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "text/markdown")
        self.assertIn('id: "claim:test"', response.text)
        self.assertIn("## Content", response.text)
        self.assertIn("## Connections (1)", response.text)
        self.assertIn("> This exact sentence supports the claim.", response.text)
        self.assertIn("https://sina.bio/source/test-source-pdf", response.text)

    def test_connection_pagination_has_one_stable_kind_order(self):
        full = self.client.get("/api/fetch?id=work:test&limit=2").json
        first = self.client.get("/api/fetch?id=work:test&limit=1").json
        second = self.client.get(
            "/api/fetch?id=work:test&limit=1&offset=1"
        ).json
        self.assertEqual(
            [item["object"]["kind"] for item in full["connections"]["items"]],
            ["person", "claim"],
        )
        self.assertEqual(
            first["connections"]["items"][0]["object"]["kind"], "person"
        )
        self.assertEqual(
            second["connections"]["items"][0]["object"]["kind"], "claim"
        )

    def test_http_discovery_links_to_llms_and_markdown(self):
        response = self.client.get("/api/search?q=orchid")
        link = response.headers["Link"]
        self.assertIn(
            '<https://sina.bio/llms.txt>; rel="describedby"; type="text/plain"',
            link,
        )
        self.assertIn('rel="alternate"; type="text/markdown"', link)

        page = self.client.get("/work/a-test-work")
        self.assertIn(
            "https://sina.bio/api/fetch?id=work%3Atest&format=markdown",
            page.headers["Link"],
        )
        page.close()

    def test_fetch_errors_are_json(self):
        self.assertEqual(self.client.get("/api/fetch").status_code, 400)
        response = self.client.get("/api/fetch?id=missing")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json, {"error": "Object not found."})

    def test_catalog_contract_and_exact_identifiers(self):
        home = self.client.get("/", headers={"Accept": "application/json"})
        self.assertIn('rel="service-desc"', home.headers["Link"])
        self.assertEqual(home.json["openapi"], "https://sina.bio/openapi.json")
        spec = self.client.get("/openapi.json").json
        self.assertEqual(spec["openapi"], "3.1.0")
        paths = {rule.rule.replace("<", "{").replace(">", "}") for rule in self.app.url_map.iter_rules()
                 if rule.rule.startswith("/api/")}
        self.assertEqual(set(spec["paths"]), paths)
        for query, expected in (("ORCID: 0000-0000-0000-0001", "person:test"),
                                ("0000-0000-0000-0001", "person:test"),
                                ("https://sina.bio/work/a-test-work", "work:test")):
            page = self.client.get("/api/search", query_string={"q": query}).json
            self.assertEqual([item["id"] for item in page["items"]], [expected])
            self.assertEqual(page["match_mode"], "identifier")

    def test_static_and_dynamic_html_revalidate_after_encoding(self):
        for path in ("/", "/questions.html"):
            with self.client.get(path) as plain:
                headers = {"Accept-Encoding": "gzip", "If-None-Match": plain.headers["ETag"]}
                with self.client.get(path, headers=headers) as encoded:
                    self.assertEqual(encoded.status_code, 200)
                    self.assertEqual(gzip.decompress(encoded.data), plain.data)
                    self.assertIn("Accept-Encoding", encoded.vary)
                    headers["If-None-Match"] = encoded.headers["ETag"]
                with self.client.get(path, headers=headers) as replay:
                    self.assertEqual(replay.status_code, 304)

    def test_collections_negotiate_their_own_scope_and_pagination(self):
        home = self.client.get("/", headers={"Accept": "application/json"})
        self.assertEqual(home.json["search"], "https://sina.bio/api/search")
        self.assertIn("Accept", home.vary)
        self.assertIn("# Test agent index", self.client.get("/?format=markdown").text)
        for url, kind in (("/blog.html","post"), ("/impact.html","impact"),
                          ("/questions.html","question"), ("/publications.html","work")):
            response = self.client.get(url, headers={"Accept": "application/json"})
            self.assertTrue(response.json["items"], url)
            self.assertEqual({kind}, {r["kind"] for r in response.json["items"]})
            self.assertIn("Accept", response.vary)
            self.assertIn("type=\"text/markdown\"", response.headers["Link"])
        md = self.client.get("/impact.html?limit=1", headers={"Accept":"text/markdown"}).text
        self.assertIn("kind=impact", md)
        links = self.client.get("/links.html", headers={"Accept":"application/json"}).json
        self.assertEqual(["link", "quote"], [c["kind"] for c in links["collections"]])

    def test_canonical_redirects_keep_query_and_https(self):
        for base, path, expected in [("http://www.sina.bio","/blog.html","/blog.html"),
                                     ("https://www.sina.bio","/index.html","/"),
                                     ("http://sina.bio","/index.html","/")]:
            result = self.client.get(path + "?q=a%2Bb", base_url=base)
            self.assertEqual(result.status_code, 308)
            self.assertEqual(result.headers["Location"], "https://sina.bio" + expected + "?q=a%2Bb")

    def test_negotiated_responses_have_representation_specific_validators(self):
        path = "/work/a-test-work"
        first = self.client.get(path, headers={"Accept":"application/json"})
        compressed = self.client.get(path, headers={"Accept":"application/json","Accept-Encoding":"gzip"})
        self.assertEqual(gzip.decompress(compressed.data), first.data)
        self.assertNotEqual(compressed.headers["ETag"], first.headers["ETag"])
        self.assertTrue({"Accept", "Accept-Encoding"} <= set(compressed.vary))
        replay = {"Accept":"application/json","Accept-Encoding":"gzip","If-None-Match":compressed.headers["ETag"]}
        self.assertEqual(self.client.get(path, headers=replay).status_code, 304)
        self.assertEqual(self.client.get(path, headers={**replay,"Accept":"text/markdown"}).status_code, 200)
        self.assertNotIn("ETag", self.client.get("/healthz").headers)

    def test_work_links_back_to_editorial_records_without_creating_scientific_edges(self):
        payload = self.client.get("/api/fetch?id=work:test").json
        self.assertEqual(payload["connections"]["total"], 2)
        metadata = payload["object"]["metadata"]
        self.assertIn("https://sina.bio/question/layer-boundaries", [r["url"] for r in metadata["questions"]])
        self.assertIn("https://sina.bio/impact/chamber-testing", [r["url"] for r in metadata["impacts"]])
        for short_id in ("work:test","impact:chamber-testing"):
            rows = self.client.get("/api/search", query_string={"q":short_id}).json["items"]
            self.assertEqual([r["id"] for r in rows], [short_id])

    def test_post_markdown_preserves_relative_references_and_literal_code(self):
        builder = load_builder()
        base = "https://sina.bio/posts/example.html"
        md = "![caption](figures/a.png) `[code](example.bin)` [DOI](https://doi.org/10.1234/x)"
        self.assertEqual(builder.article_markdown(md, base), md.replace("](figures/", "](https://sina.bio/posts/figures/"))
        old = builder.PostMarkdown(base)
        old.feed('<p><a href="https://www.google.com/url?q=https%3A%2F%2Fexample.org%2Fpaper">paper</a></p>'
                 '<figure><img alt="chart" src="figures/b.png"><figcaption>original caption</figcaption></figure>')
        self.assertIn("[paper](<https://example.org/paper>)", old.text())
        self.assertIn("![chart](<https://sina.bio/posts/figures/b.png>)", old.text())
        self.assertIn("original caption", old.text())

    def test_sitemap_contains_public_object_pages(self):
        response = self.client.get("/sitemap.xml")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([e.text for e in fromstring(response.data).findall(".//{*}loc")],
                         ["https://sina.bio/sitemap-curated.xml", "https://sina.bio/sitemap-graph.xml"])
        response = self.client.get("/sitemap-curated.xml")
        self.assertIn("https://sina.bio/work/a-test-work", response.text)
        self.assertIn("https://sina.bio/posts/test-post.html", response.text)
        self.assertIn("https://sina.bio/impact.html", response.text)
        self.assertIn("https://sina.bio/questions.html", response.text)
        self.assertIn("https://sina.bio/question/layer-boundaries", response.text)
        self.assertNotIn("https://sina.bio/impact.html#", response.text)
        self.assertNotIn("example.org/marmot-observatory", response.text)
        graph = self.client.get("/sitemap-graph.xml")
        self.assertIn("https://sina.bio/author/test-author", graph.text)
        self.assertNotIn("https://sina.bio/work/a-test-work", graph.text)

    def test_impact_page_is_served_as_public_html(self):
        with self.client.get("/impact.html") as response:
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.mimetype, "text/html")
            self.assertIn('id="chamber-testing"', response.text)
            self.assertIn('<time class="impact-date" datetime="2026-08">August 2026</time>', response.text)

    def test_legacy_object_route_redirects(self):
        response = self.client.get("/object.html?id=person:test")
        self.assertEqual(response.status_code, 308)
        self.assertEqual(response.headers["Location"], "/author/test-author")

    def test_clean_route_serves_readable_object(self):
        response = self.client.get("/author/test-author")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Test Author", response.text)
        self.assertNotIn("object shell", response.text)
        response.close()

    def test_clean_work_route_preserves_rich_work_page(self):
        response = self.client.get("/work/a-test-work")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.text, "rich work page")
        response.close()

    def test_two_segment_static_asset_is_not_treated_as_object_route(self):
        response = self.client.get("/db/publications.json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json[0]["title"], "Test")
        response.close()

    def test_deployable_database_omits_local_paths_and_identifiers(self):
        self.assertNotIn("/private/", self.database_text)
        self.assertNotIn("local-secret", self.database_text)


class WorkFigureTest(unittest.TestCase):
    def test_figure_manifest_rejects_unrelated_or_unapproved_inputs(self):
        builder = load_builder()
        objects = [
            {"kind": "work", "id": "work:test"},
            {
                "kind": "publication",
                "id": "publication:test",
                "properties": {"work_id": "work:test", "doi": "10.1234/test"},
            },
        ]
        figure = {
            "label": "Figure 1",
            "caption": "Source caption.",
            "url": "/img/work-figures/test-image.jpg",
            "source_url": "https://example.org/paper#fig1",
            "publication_doi": "10.1234/test",
            "credit": "Test Author (2026)",
            "license_url": "https://creativecommons.org/licenses/by/4.0/",
            "width": 800,
            "height": 600,
        }
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            asset = root / figure["url"].lstrip("/")
            asset.parent.mkdir(parents=True)
            asset.touch()
            manifest = root / "db" / "work-figures.json"
            manifest.parent.mkdir()

            def write_figures(*records):
                manifest.write_text(json.dumps({
                    "schema_version": "work-figures-v1",
                    "works": {"work:test": records},
                }))

            for changes, problem in [
                ({"publication_doi": "10.1234/different"}, "DOI is not listed"),
                ({"source_path": "/private/author-copy.pdf"}, "Unexpected figure fields"),
                ({"source_url": "file:///private/author-copy.pdf"}, "Invalid figure source URL"),
                ({"license_url": "https://example.org/rights"}, "Unsupported figure license"),
                ({"url": "/img/work-figures/missing.jpg"}, "Missing or redirected figure asset"),
                ({"url": "/img/work-figures/source.pdf"}, "Invalid figure asset URL"),
            ]:
                with self.subTest(changes=changes):
                    write_figures({**figure, **changes})
                    with self.assertRaisesRegex(ValueError, problem):
                        builder.work_figures(root, objects)

            write_figures(figure, figure)
            with self.assertRaisesRegex(ValueError, "Duplicate figure label"):
                builder.work_figures(root, objects)

            write_figures(figure)
            asset.with_name("unreviewed.png").touch()
            with self.assertRaisesRegex(ValueError, "exactly match"):
                builder.work_figures(root, objects)


if __name__ == "__main__":
    unittest.main()
