"""Check the links as a reader without JavaScript would encounter them."""

from collections import defaultdict
from html.parser import HTMLParser
from pathlib import Path
import unittest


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

    def test_format_paper_and_validator_revision_are_distinct_citation_paths(self):
        format_doi = "https://doi.org/10.1093/bioinformatics/btae168"
        self.assertIn(format_doi, self.guide.links["seqspec"])
        self.assertNotIn(format_doi, self.guide.links["seqcheck"])
        repo = "https://github.com/sbooeshaghi/seqcheck"
        self.assertIn(repo, self.guide.links["seqcheck"])
        self.assertTrue(any(link.startswith(f"{repo}/commit/") for link in self.guide.links["seqcheck"]))
