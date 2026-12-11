"""Human-readable impact cards are discoverable without running JavaScript."""

import importlib.util
import json
import sqlite3
import unittest
from pathlib import Path

from flask import Flask

from backend.impact_discovery import render_impact_page


ROOT = Path(__file__).resolve().parents[1]


class ImpactDiscoveryTest(unittest.TestCase):
    def test_every_published_headline_links_to_the_permalink_and_keeps_its_fragment(self):
        spec = importlib.util.spec_from_file_location(
            "impact_builder", ROOT / "scripts" / "build-site-db.py"
        )
        assert spec and spec.loader
        builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(builder)
        parser = builder.ImpactCardParser()
        parser.feed((ROOT / "impact.html").read_text(encoding="utf-8"))
        parser.close()
        self.assertTrue(parser.cards)
        seen = set()
        for card in parser.cards:
            slug = card.get("id")
            with self.subTest(slug=slug):
                self.assertTrue(slug)
                self.assertNotIn(slug, seen)
                seen.add(slug)
                heading = card.find("header/h2")
                link = heading.find("a")
                self.assertIsNotNone(link)
                self.assertEqual(link.get("href"), f"/impact/{slug}")
                self.assertEqual(builder.element_text(link), builder.element_text(heading))
                self.assertTrue(builder.element_text(link))

    def test_detail_renders_verified_links_and_only_public_fields(self):
        metadata = {
            "date": "2024-02",  # Do not invent a day when only the month is known.
            "sources": [{"title": "Downstream study", "url": "https://example.org/study", "note": "Found A & B."}],
            "related_works": [{
                "id": "work:underlying", "label": "Underlying method", "citation": "The preprint",
                "citation_url": "https://example.org/paper/v1",
            }],
            "figures": [{
                "url": "/img/impact/published.png", "alt": "A & B",
                "caption": "Two chambers. Figure 1 · CC BY 4.0",
                "source_url": "https://example.org/study#fig1",
                "caption_links": [
                    {"title": "Figure 1", "url": "https://example.org/study#fig1"},
                    {"title": "CC BY 4.0", "url": "https://creativecommons.org/licenses/by/4.0/"},
                ],
            }],
            "private_note": "/private/notes.txt",
        }
        selected = {
            "id": "impact:chambers", "path": "/impact/chambers", "label": "A downstream use",
            "description": "The result was <verified>.", "properties": json.dumps(metadata),
        }
        database = sqlite3.connect(":memory:")
        self.addCleanup(database.close)
        database.execute("CREATE TABLE routes (object_id, route_kind, path)")
        database.execute("INSERT INTO routes VALUES ('work:underlying','work','/work/the-method')")
        app = Flask(__name__, template_folder=str(ROOT / "backend" / "templates"))
        with app.app_context():
            page = render_impact_page(database, selected, "https://sina.bio")
        self.assertIn("<h1>A downstream use</h1>", page)
        self.assertIn('rel="canonical" href="https://sina.bio/impact/chambers"', page)
        self.assertIn('text/markdown" href="https://sina.bio/api/fetch?id=impact%3Achambers&amp;format=markdown"', page)
        self.assertIn('datetime="2024-02">February 2024</time>', page)
        self.assertNotIn("2024-02-01", page)
        self.assertIn("The result was &lt;verified&gt;.", page)
        self.assertIn('href="https://example.org/study">Downstream study</a> — Found A &amp; B.', page)
        self.assertIn('href="/work/the-method">Underlying method</a>', page)
        self.assertIn('href="https://example.org/paper/v1">The preprint</a>', page)
        self.assertIn('src="/img/impact/published.png" alt="A &amp; B"', page)
        self.assertIn('Two chambers. <a href="https://example.org/study#fig1">Figure 1</a>', page)
        self.assertIn('href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>', page)
        self.assertNotIn("/private/", page)
