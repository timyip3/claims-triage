import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from claims_triage.tools.index_search.chunker import chunk_folder


class ChunkTests(unittest.TestCase):
    def setUp(self):
        self.chunks = chunk_folder(ROOT / "docs")
        self.by_id = {c["id"]: c for c in self.chunks}

    def test_ids_are_unique(self):
        self.assertEqual(len(self.by_id), len(self.chunks))

    def test_ids_are_stable_document_identifiers(self):
        for c in self.chunks:
            self.assertRegex(c["id"], r"^[A-Za-z0-9_\-]+$")

    def test_expected_clauses_exist(self):
        for cid in ["home_3_1", "home_4_2", "auto_5_2", "glass_2_1", "glass_4_2"]:
            self.assertIn(cid, self.by_id)

    def test_chunk_keeps_context(self):
        c = self.by_id["home_4_2"]
        self.assertIn("Sample Home Insurance Policy", c["content"])
        self.assertIn("Deductible", c["content"])
        self.assertIn("2%", c["content"])

    def test_every_chunk_has_all_fields(self):
        for c in self.chunks:
            for k in ["id", "doc_id", "policy_title", "section_title", "clause_number", "content"]:
                self.assertTrue(c[k], f"{c['id']} missing {k}")


if __name__ == "__main__":
    unittest.main()
