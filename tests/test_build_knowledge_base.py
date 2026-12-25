"""Tests for the knowledge-base builder's chunking and file handling (no network)."""
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("build_kb", ROOT / "2_build_knowledge_base.py")
kb = importlib.util.module_from_spec(spec)
sys.modules["build_kb"] = kb
spec.loader.exec_module(kb)


class SplitTextTests(unittest.TestCase):
    def test_short_text_is_one_chunk(self):
        self.assertEqual(kb.split_text("Metformin can cause nausea.", 100, 10), ["Metformin can cause nausea."])

    def test_chunks_respect_size_and_cover_all_words(self):
        text = "\n\n".join(f"Paragraph {i}. " + "Metformin may cause stomach upset. " * 12 for i in range(20))
        chunks = kb.split_text(text, 500, 80)
        self.assertGreater(len(chunks), 5)
        self.assertTrue(all(len(c) <= 500 for c in chunks))
        joined = " ".join(chunks)
        for i in range(20):
            self.assertIn(f"Paragraph {i}.", joined)

    def test_neighbouring_chunks_overlap(self):
        text = " ".join(f"word{i}" for i in range(400))
        chunks = kb.split_text(text, 300, 60)
        self.assertGreater(len(chunks), 2)
        for a, b in zip(chunks, chunks[1:]):
            # the next chunk starts with words repeated from the end of this one
            self.assertIn(b.split()[0], a.split()[-15:])

    def test_overlap_must_be_smaller_than_size(self):
        with self.assertRaises(ValueError):
            kb.split_text("x", 100, 100)

    def test_clean_rejoins_hyphenated_words(self):
        self.assertEqual(kb.clean("hypo-\nglycemia  risk\n\n\n\nnext"), "hypoglycemia risk\n\nnext")


class CollectTests(unittest.TestCase):
    def test_duplicates_keep_original_name_and_records_match_index_format(self):
        with tempfile.TemporaryDirectory() as d:
            body = "Glipizide can cause low blood sugar, especially in older adults. " * 30
            Path(d, "label (1).txt").write_text(body, encoding="utf-8")
            Path(d, "label.txt").write_text(body, encoding="utf-8")
            Path(d, "empty.txt").write_text("  ", encoding="utf-8")
            Path(d, "notes.md").write_text(body, encoding="utf-8")
            docs, skipped = kb.collect(Path(d), 500, 50)
        self.assertEqual([n for n, _ in docs], ["label.txt"])
        self.assertTrue(any("label (1).txt" in s and "same content" in s for s in skipped))
        self.assertTrue(any("empty.txt" in s for s in skipped))
        recs = kb.records_for(*docs[0])
        self.assertEqual(recs[0]["_id"], "label.txt_0")
        self.assertEqual({"_id", "text", "source", "chunk_index", "total_chunks"}, set(recs[0]))
        self.assertEqual(recs[-1]["total_chunks"], len(recs))


if __name__ == "__main__":
    unittest.main()
