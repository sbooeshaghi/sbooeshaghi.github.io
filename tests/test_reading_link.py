import unittest

from backend.work_discovery import reading_link


class ReadingLinkTest(unittest.TestCase):
    def test_correction_and_preprint_do_not_replace_paper(self):
        def version(venue, doi, year):
            return dict(label="Paper", venue=venue, doi=doi, version_href=None, date=year)
        versions = [version("Correction", "10.1234/correction", "2026"),
                    version("bioRxiv", "10.1234/preprint", "2024"),
                    version("Journal", "10.1234/paper", "2023")]
        self.assertEqual(reading_link(versions), {
            "href": "https://doi.org/10.1234/paper", "label": "Read the paper",
            "venue": "Journal", "year": "2023",
        })
        self.assertIsNone(reading_link(versions[:1]))

    def test_preprint_links_to_exact_revision(self):
        def version(n):
            return dict(label="Paper", venue=f"bioRxiv v{n}", date="2025-02-01",
                        doi="10.1234/test", version_href=f"https://example.org/paper/v{n}")
        result = reading_link([version(3), version(2)])
        self.assertEqual(result["href"], "https://example.org/paper/v3")
        self.assertEqual(result["label"], "Read the preprint")
