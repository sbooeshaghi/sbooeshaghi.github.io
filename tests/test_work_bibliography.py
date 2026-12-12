"""The reviewed catalog adds versions and creators, not extra papers or new evidence."""
import json
from copy import deepcopy
from pathlib import Path
import unittest

from scripts.work_bibliography import apply_bibliography, doi, slug
from scripts.public_records import KB_ID, KITE_ID, KITE_DESCRIPTION, project_records

ROOT = Path(__file__).resolve().parents[1]


class BibliographyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = json.loads((ROOT / "db/resource-index.json").read_text())
        cls.original_evidence = {e["id"]: e["evidence"] for e in cls.graph["connections"] if e["evidence"]}
        cls.aliases = apply_bibliography(cls.graph, ROOT)
        cls.objects = {o["id"]: o for o in cls.graph["objects"]}
        cls.catalog = json.loads((ROOT / "db/publications.json").read_text())

    def test_every_reviewed_version_has_one_parent_and_its_own_byline(self):
        for work in self.catalog:
            wid = "work:" + slug(work["title"])
            for version in work["links"]:
                if "resource_type" not in version:
                    continue
                with self.subTest(work=wid, version=version["title"]):
                    versions = self.objects[wid]["properties"]["version_ids"]
                    publications = [self.objects[key] for key in versions]
                    pub, = [v for v in publications if v["properties"]["url"] ==
                            (version.get("url") or version["doi"])]
                    p = pub["properties"]
                    self.assertEqual((p["work_id"], p["date"], p["doi"], p["resource_type"]),
                                     (wid, version["date"], doi(version.get("doi")), version["resource_type"]))
                    self.assertTrue(p["authors"])
                    parents = [e["target"] for e in self.graph["connections"] if e["source"] == pub["id"]
                               and self.objects[e["target"]]["kind"] == "work" and e["target"] == wid]
                    self.assertEqual(parents, [wid])

    def test_thesis_promotion_preserves_citations_and_original_evidence(self):
        key = "2022-b-foundations-and-applications-of-single-cell-rna-sequencing"
        wid = "work:foundations-and-applications-of-single-cell-rna-sequencing"
        self.assertEqual(self.aliases["work:citing:" + key], wid)
        self.assertEqual(self.objects[wid]["properties"]["version_ids"], ["version:citing:" + key])
        self.assertTrue(any(e["source"] == "version:citing:" + key and e["target"] ==
                            "work:modular-efficient-and-constant-memory-single-cell-rna-seq-preprocessing"
                            for e in self.graph["connections"]))
        self.assertEqual(self.original_evidence,
                         {e["id"]: e["evidence"] for e in self.graph["connections"] if e["evidence"]})

    def test_dataset_is_a_single_authored_work_related_to_both_papers(self):
        wid = "work:commons-cell-atlas-data-raw-count-matrices"
        self.assertEqual(self.objects[wid]["properties"]["resource_type"], "dataset")
        versions = self.objects[wid]["properties"]["version_ids"]
        self.assertEqual(len(versions), 1)
        self.assertEqual(self.objects[versions[0]]["properties"]["doi"], "10.22002/vbbgs-2pk87")
        self.assertEqual({e["target"] for e in self.graph["connections"] if e["source"] == wid},
                         {"work:algorithms-for-a-commons-cell-atlas",
                          "work:a-human-commons-cell-atlas-reveals-cell-type-specificity-for-oas1-isoforms"})

    def test_projection_is_narrow_and_preserves_tool_evidence(self):
        note = {"id": "note", "kind": "claim", "label": "All rights reserved."}
        claim = {**note, "id": "claim", "description": "A longer statement. All rights reserved."}
        edges = [e for e in self.graph["connections"] if e["target"] == KITE_ID]
        graph = {"objects": [deepcopy(self.objects[KITE_ID]), note, claim],
                 "connections": deepcopy(edges) + [{"source": "note", "target": "claim"}]}
        project_records(graph)
        objects = {o["id"]: o for o in graph["objects"]}
        self.assertEqual(set(objects), {KB_ID, KITE_ID, "claim"})
        self.assertEqual(objects[KITE_ID]["description"], KITE_DESCRIPTION)
        self.assertEqual({e["target"] for e in graph["connections"]}, {KB_ID, KITE_ID})
        self.assertEqual(len(graph["connections"]), len(edges))
        for original, record in zip(edges, graph["connections"]):
            expected = KB_ID if "kb-python" in record["statement"] else KITE_ID
            self.assertEqual(record, {**original, "target": expected})
