"""Tests for the knowledge-base builder's chunking and file handling (no network)."""
import importlib.util
import sys
import tempfile
import types
import unittest
from unittest import mock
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
            # same words, different spacing/case: still the same document
            Path(d, "label copy.txt").write_text(body.upper().replace(" ", "  "), encoding="utf-8")
            Path(d, "empty.txt").write_text("  ", encoding="utf-8")
            Path(d, "notes.md").write_text(body, encoding="utf-8")
            docs, skipped = kb.collect(Path(d), 500, 50)
        self.assertEqual([doc.name for doc in docs], ["label.txt"])
        self.assertTrue(any("label (1).txt" in s and "same content" in s for s in skipped))
        self.assertTrue(any("label copy.txt" in s and "same content" in s for s in skipped))
        self.assertTrue(any("empty.txt" in s for s in skipped))
        recs = kb.records_for(docs[0])
        self.assertEqual(recs[0]["_id"], "label.txt_0")
        self.assertEqual({"_id", "text", "source", "chunk_index", "total_chunks", "doc_hash"}, set(recs[0]))
        self.assertEqual(recs[-1]["total_chunks"], len(recs))
        self.assertEqual({r["doc_hash"] for r in recs}, {docs[0].doc_hash})


class FakeIndex:
    """Just enough of a Pinecone index: records by id, metadata filter on doc_hash."""

    def __init__(self):
        self.records = {}

    def query(self, vector, top_k, namespace, include_metadata, filter):
        h = filter["doc_hash"]["$eq"]
        hits = [types.SimpleNamespace(id=i, metadata=r) for i, r in self.records.items() if r.get("doc_hash") == h]
        return types.SimpleNamespace(matches=hits[:top_k])

    def list(self, prefix, namespace):
        yield [i for i in self.records if i.startswith(prefix)]

    def delete(self, ids, namespace):
        for i in ids:
            self.records.pop(i, None)

    def upsert_records(self, namespace, recs):
        for r in recs:
            self.records[r["_id"]] = {k: v for k, v in r.items() if k != "_id"}


class UploadTests(unittest.TestCase):
    def setUp(self):
        self.index = FakeIndex()
        patcher = mock.patch.object(kb, "open_index", lambda: (self.index, 4))
        patcher.start()
        self.addCleanup(patcher.stop)

    def doc(self, name, text):
        return kb.Doc(name, kb.split_text(text, 200, 20), kb.text_hash(text))

    def upload(self, *docs):
        with mock.patch("builtins.print"):
            kb.upload(list(docs), "ns")

    def test_copy_under_another_name_is_never_uploaded(self):
        text = "Metformin label. Lactic acidosis is rare but serious. " * 10
        self.upload(self.doc("metformin.pdf", text))
        before = dict(self.index.records)
        self.upload(self.doc("metformin (1).pdf", text), self.doc("renamed download.pdf", text))
        self.assertEqual(self.index.records, before)

    def test_unchanged_document_is_not_rewritten(self):
        text = "Insulin glargine label. Hypoglycemia is the most common reaction. " * 10
        self.upload(self.doc("glargine.pdf", text))
        with mock.patch.object(self.index, "upsert_records") as up:
            self.upload(self.doc("glargine.pdf", text))
        up.assert_not_called()

    def test_changed_document_replaces_its_old_chunks(self):
        self.upload(self.doc("label.pdf", "Old wording about dizziness. " * 40))
        self.upload(self.doc("label.pdf", "New wording. " * 5))
        sources = {r["source"] for r in self.index.records.values()}
        self.assertEqual(sources, {"label.pdf"})
        self.assertEqual({r["doc_hash"] for r in self.index.records.values()}, {kb.text_hash("New wording. " * 5)})
        self.assertEqual(len(self.index.records), len(kb.split_text("New wording. " * 5, 200, 20)))


if __name__ == "__main__":
    unittest.main()
