"""Regression for the hybrid QA service (KB + RAG + cross-validation bonus).

The cross-validation bonus is the piece of Spec §19 that had no
regression test: a RAG chunk that the RAG↔KB linker matched gets
``+0.2 × link_score`` added to its score, so a *linked* chunk outranks
an otherwise identical unlinked one.

These tests use fake KB / RAG services, so they need neither Fuseki nor
a built RAG index.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.question_answering.hybrid_service import (
    HybridEvidence,
    HybridQAService,
)
from src.question_answering.intent_classifier import classify_intent
from src.question_answering.service import QAResult
from src.question_answering.entity_linker import EntityLinkingResult
from src.rag.store import Hit


class _FakeQAService:
    """A KB path that always returns one row."""

    def __init__(self, rows: list[dict[str, str]] | None = None) -> None:
        self.rows = rows if rows is not None else [{"unit": "u1", "label": "Unit 1"}]
        self.asked: list[str] = []

    def ask(self, question: str) -> QAResult:
        self.asked.append(question)
        return QAResult(
            question=question,
            intent=classify_intent(question),
            entities=EntityLinkingResult(),
            planned=None,
            sparql_query=None,
            rows=list(self.rows),
            answer_text="Unit 1",
            error=None,
        )


class _FakeRagService:
    """A RAG path that returns fixed hits."""

    def __init__(self, hits: list[Hit]) -> None:
        self.hits = hits

    def load(self, book_id: str) -> bool:
        return True

    def query(self, book_id: str, question: str, top_k: int = 5) -> list[Hit]:
        return self.hits[:top_k]


def _hit(chunk_id: str, score: float, book_id: str = "book1") -> Hit:
    return Hit(
        id=chunk_id,
        book_id=book_id,
        page=1,
        section_id=chunk_id,
        text="some chunk text",
        score=score,
    )


class HybridBonusTest(unittest.TestCase):
    """The RAG↔KB cross-validation bonus."""

    def test_a_linked_chunk_receives_the_bonus(self):
        with tempfile.TemporaryDirectory() as tmp:
            links_dir = Path(tmp)
            book_dir = links_dir / "book1"
            book_dir.mkdir(parents=True)
            (book_dir / "rag_kb_links.jsonl").write_text(
                json.dumps({"chunk_id": "c1", "score": 1.0}) + "\n",
                encoding="utf-8",
            )
            svc = HybridQAService(
                qa=_FakeQAService(),
                rag=_FakeRagService([_hit("c1", 0.5)]),
                rag_links_dir=links_dir,
            )
            result = svc.ask("unit 1", book_id="book1")

        rag_ev = [e for e in result.evidence if e.source == "rag"]
        self.assertEqual(len(rag_ev), 1)
        self.assertEqual(rag_ev[0].bonus, 0.2)
        self.assertAlmostEqual(rag_ev[0].final_score, 0.7)

    def test_an_unlinked_chunk_gets_no_bonus(self):
        with tempfile.TemporaryDirectory() as tmp:
            links_dir = Path(tmp)
            book_dir = links_dir / "book1"
            book_dir.mkdir(parents=True)
            (book_dir / "rag_kb_links.jsonl").write_text(
                json.dumps({"chunk_id": "other", "score": 1.0}) + "\n",
                encoding="utf-8",
            )
            svc = HybridQAService(
                qa=_FakeQAService(),
                rag=_FakeRagService([_hit("c1", 0.5)]),
                rag_links_dir=links_dir,
            )
            result = svc.ask("unit 1", book_id="book1")

        rag_ev = [e for e in result.evidence if e.source == "rag"]
        self.assertEqual(rag_ev[0].bonus, 0.0)
        self.assertAlmostEqual(rag_ev[0].final_score, 0.5)

    def test_the_bonus_scales_with_the_link_score(self):
        with tempfile.TemporaryDirectory() as tmp:
            links_dir = Path(tmp)
            book_dir = links_dir / "book1"
            book_dir.mkdir(parents=True)
            (book_dir / "rag_kb_links.jsonl").write_text(
                json.dumps({"chunk_id": "c1", "score": 0.5}) + "\n",
                encoding="utf-8",
            )
            svc = HybridQAService(
                qa=_FakeQAService(),
                rag=_FakeRagService([_hit("c1", 0.5)]),
                rag_links_dir=links_dir,
            )
            result = svc.ask("unit 1", book_id="book1")

        rag_ev = [e for e in result.evidence if e.source == "rag"]
        self.assertAlmostEqual(rag_ev[0].bonus, 0.1)
        self.assertAlmostEqual(rag_ev[0].final_score, 0.6)

    def test_a_linked_chunk_outranks_an_unlinked_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            links_dir = Path(tmp)
            book_dir = links_dir / "book1"
            book_dir.mkdir(parents=True)
            (book_dir / "rag_kb_links.jsonl").write_text(
                json.dumps({"chunk_id": "c1", "score": 1.0}) + "\n",
                encoding="utf-8",
            )
            svc = HybridQAService(
                qa=_FakeQAService(),
                rag=_FakeRagService([_hit("c1", 0.5), _hit("c2", 0.5)]),
                rag_links_dir=links_dir,
            )
            result = svc.ask("unit 1", book_id="book1")

        rag_ev = [e for e in result.evidence if e.source == "rag"]
        self.assertEqual(rag_ev[0].uri_or_id, "c1")
        self.assertGreater(rag_ev[0].final_score, rag_ev[1].final_score)

    def test_no_links_file_means_no_bonus(self):
        with tempfile.TemporaryDirectory() as tmp:
            svc = HybridQAService(
                qa=_FakeQAService(),
                rag=_FakeRagService([_hit("c1", 0.5)]),
                rag_links_dir=Path(tmp),
            )
            result = svc.ask("unit 1", book_id="book1")
        rag_ev = [e for e in result.evidence if e.source == "rag"]
        self.assertEqual(rag_ev[0].bonus, 0.0)

    def test_a_low_scoring_rag_hit_is_dropped(self):
        """A hit below 0.3 is noise and must not reach the evidence."""
        svc = HybridQAService(
            qa=_FakeQAService(),
            rag=_FakeRagService([_hit("c1", 0.2)]),
        )
        result = svc.ask("unit 1", book_id="book1")
        self.assertEqual(
            [e for e in result.evidence if e.source == "rag"], []
        )

    def test_without_a_book_id_the_rag_path_is_skipped(self):
        svc = HybridQAService(
            qa=_FakeQAService(),
            rag=_FakeRagService([_hit("c1", 0.9)]),
        )
        result = svc.ask("unit 1")
        self.assertEqual(
            [e for e in result.evidence if e.source == "rag"], []
        )

    def test_the_answer_text_reports_both_sources(self):
        svc = HybridQAService(
            qa=_FakeQAService(),
            rag=_FakeRagService([_hit("c1", 0.9)]),
        )
        result = svc.ask("unit 1", book_id="book1")
        self.assertIn("KB=1", result.answer_text)
        self.assertIn("RAG=1", result.answer_text)


class HybridEvidenceTest(unittest.TestCase):
    """The evidence dataclass itself."""

    def test_the_final_score_is_score_plus_bonus(self):
        ev = HybridEvidence(
            source="rag",
            uri_or_id="c1",
            label="chunk",
            page=1,
            score=0.5,
            bonus=0.2,
        )
        self.assertAlmostEqual(ev.final_score, 0.7)

    def test_the_bonus_defaults_to_zero(self):
        ev = HybridEvidence(
            source="kb", uri_or_id="u1", label="Unit 1", page=0, score=1.0
        )
        self.assertEqual(ev.bonus, 0.0)
        self.assertAlmostEqual(ev.final_score, 1.0)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
