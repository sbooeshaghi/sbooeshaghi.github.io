"""Check the links as a reader without JavaScript would encounter them."""

from collections import defaultdict
from html.parser import HTMLParser
import json
from pathlib import Path
import unittest

from backend.site_navigation import site_header
from backend.research_links import link_tools, tool_paths


ROOT = Path(__file__).resolve().parents[1]


class GuideLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.section = None
        self.anchors = []
        self.links = defaultdict(list)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.anchors.append(attrs["id"])
        if tag == "section":
            self.section = attrs.get("id")
        if tag == "a" and "href" in attrs:
            self.links[self.section].append(attrs["href"])

    def handle_endtag(self, tag):
        if tag == "section":
            self.section = None


class ToolsGuideTest(unittest.TestCase):
    def setUp(self):
        self.guide = GuideLinks()
        self.guide.feed((ROOT / "tools.html").read_text(encoding="utf-8"))
        self.guide.close()

    def test_task_links_reach_unique_anchors_and_existing_work_pages(self):
        anchors = self.guide.anchors
        self.assertEqual(len(anchors), len(set(anchors)))
        for section, links in self.guide.links.items():
            if section:
                self.assertIn(f"#{section}", self.guide.links[None])
            for href in links:
                if href.startswith("#"):
                    self.assertIn(href[1:], anchors)
                if href.startswith("works/"):
                    self.assertTrue((ROOT / href).is_file(), href)

    def test_guide_matches_the_software_records(self):
        catalog = json.loads((ROOT / "db/tool-guides.json").read_text())
        self.assertEqual(set(self.guide.links) - {None}, set(catalog))
        for slug, tool in catalog.items():
            with self.subTest(slug=slug):
                self.assertEqual(self.guide.links[slug], [
                    f"/software/{slug}", tool.get("implementation", tool["repository"]),
                    tool["documentation"], tool["citation"][1],
                ])

    def test_main_navigation_groups_software_under_tools(self):
        for path, current in (("/tools.html", "page"), ("/software", "location"),
                              ("/software/seqspec", "location")):
            header = site_header(ROOT, path)
            self.assertIn(f'href="/tools.html" aria-current="{current}"', header)
            self.assertEqual(header.count("aria-current="), 1)

    def test_pflog_links_both_languages_to_the_same_method(self):
        self.assertIn("pflog", self.guide.anchors)
        self.assertEqual(self.guide.links["scclr"][1:3], [
            "https://github.com/cleartools/scclr", "https://github.com/cleartools/scclrR",
        ])
        names = "PFlog, scclr and scclrR"
        self.assertEqual(tool_paths(names), ["/software/scclr"])
        self.assertEqual(link_tools(names).count('href="/software/scclr"'), 1)

    def test_quantification_programs_have_distinct_links(self):
        self.assertEqual(tool_paths("kallisto, bustools and kb-python"), [
            "/software/kallisto", "/software/bustools", "/software/kb-python",
        ])
        self.assertFalse(tool_paths("lr-kallisto or kallisto-bustools"))

    def test_format_paper_and_validator_revision_are_distinct_citation_paths(self):
        format_doi = "https://doi.org/10.1093/bioinformatics/btae168"
        self.assertIn(format_doi, self.guide.links["seqspec"])
        self.assertNotIn(format_doi, self.guide.links["seqcheck"])
        repo = "https://github.com/sbooeshaghi/seqcheck"
        self.assertIn(repo, self.guide.links["seqcheck"])
        self.assertTrue(any(link.startswith(f"{repo}/commit/") for link in self.guide.links["seqcheck"]))
