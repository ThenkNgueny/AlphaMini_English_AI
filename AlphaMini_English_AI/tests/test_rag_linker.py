"""Smoke + regression tests for src/mapping/rag_linker.py.

Covers all three match strategies from the docstring:
  - exact:  chunk.section_id == KB entity_id / node_canonical_key
  - page :  chunk.page == entity.page_number
  - text :  token overlap >= threshold
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

# Make src/ importable when running from repo root without -m.
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.mapping.rag_linker import (  # noqa: E402
    RagKbLink,
    link_rag_to_kb,
    load_kb_entities,
    load_rag_chunks,
    write_links,
)


def _entity(eid: str, page: int, label: str = "", ck: str = "") -> dict:
    return {
        "entity_id": eid,
        "label_en": label,
        "page_number": page,
        "provenance": {"node_canonical_key": ck} if ck else {},
        "source_node_id": f"urn:kb:{eid}",
    }


def _chunk(cid: str, page: int, text: str = "", section_id: str = "") -> dict:
    return {
        "chunk_id": cid,
        "book_id": "book1",
        "page": page,
        "text": text,
        "section_id": section_id,
    }


class TestExactMatch(unittest.TestCase):
    def test_section_id_matches_entity_id(self) -> None:
        ents = [_entity("vocab_001", 3, "apple")]
        chks = [_chunk("c1", 3, section_id="vocab_001")]
        links = link_rag_to_kb(chks, ents)
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0].match_type, "exact")
        self.assertEqual(links[0].score, 1.0)
        self.assertEqual(links[0].resource_uri, "urn:kb:vocab_001")

    def test_section_id_matches_canonical_key(self) -> None:
        ents = [_entity("e1", 3, "apple", ck="vocab/apple")]
        chks = [_chunk("c1", 3, section_id="vocab/apple")]
        links = link_rag_to_kb(chks, ents)
        self.assertEqual(links[0].match_type, "exact")
        self.assertEqual(links[0].resource_uri, "urn:kb:e1")


class TestPageMatch(unittest.TestCase):
    def test_page_fallback_when_no_exact(self) -> None:
        ents = [_entity("e1", 7, "banana")]
        chks = [_chunk("c1", 7, text="some other text", section_id="x")]
        links = link_rag_to_kb(chks, ents)
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0].match_type, "page")
        self.assertEqual(links[0].chunk_page, 7)


class TestTextMatch(unittest.TestCase):
    def test_text_overlap_above_threshold(self) -> None:
        ents = [_entity("e1", 0, "apple banana cherry")]
        chks = [_chunk("c1", 99, text="I ate an apple and a banana today.")]
        links = link_rag_to_kb(chks, ents, text_threshold=0.5)
        self.assertEqual(links[0].match_type, "text")
        self.assertGreaterEqual(links[0].score, 0.5)

    def test_text_below_threshold_no_link(self) -> None:
        ents = [_entity("e1", 0, "apple")]
        chks = [_chunk("c1", 0, text="completely unrelated words here")]
        links = link_rag_to_kb(chks, ents, text_threshold=0.99)
        # page = 0 matches the entity, so page fallback wins.
        self.assertEqual(links[0].match_type, "page")


class TestPriority(unittest.TestCase):
    def test_exact_beats_page_and_text(self) -> None:
        # entity: page=3, label contains words from chunk text.
        # chunk: page=99, section_id matches entity id, text overlaps.
        # Expected: exact wins regardless of page or text score.
        ents = [_entity("vocab_001", 3, "apple banana")]
        chks = [
            _chunk("c1", 99, text="apple banana text", section_id="vocab_001")
        ]
        links = link_rag_to_kb(chks, ents)
        self.assertEqual(links[0].match_type, "exact")


class TestLoadersAndWriter(unittest.TestCase):
    def test_load_kb_entities_missing_dir_returns_empty(self) -> None:
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual(load_kb_entities(Path(td), "missing"), [])

    def test_load_rag_chunks_missing_dir_returns_empty(self) -> None:
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual(load_rag_chunks(Path(td), "missing"), [])

    def test_write_links_round_trip(self) -> None:
        import tempfile
        ents = [_entity("e1", 1, "apple")]
        chks = [_chunk("c1", 1, section_id="e1")]
        links = link_rag_to_kb(chks, ents)
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "links.jsonl"
            write_links(links, p)
            lines = p.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), 1)
            d = json.loads(lines[0])
            self.assertEqual(d["chunk_id"], "c1")
            self.assertEqual(d["resource_uri"], "urn:kb:e1")
            self.assertEqual(d["match_type"], "exact")


if __name__ == "__main__":
    unittest.main()
