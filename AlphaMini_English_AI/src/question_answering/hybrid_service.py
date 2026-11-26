"""Hybrid QA service (Phase 8, Spec §18+§19).

Combine:
  - KB evidence  : tu Phase 5 QAService (SPARQL results).
  - RAG evidence  : tu Phase 6 RagService (top-k chunks).
  - RAG↔KB links : tu Phase 7 RagKbLink.

Rerank:
  - KB hit co rag_link: +0.2 (cross-validation bonus)
  - RAG hit cosin 0.5-1.0: binh thuong
  - RAG hit < 0.3: loai

Layer: src/question_answering/hybrid_service.py
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.rag import RagService, InMemoryStore

from .service import QAResult, QAService

log = logging.getLogger(__name__)


@dataclass
class HybridEvidence:
    source: str          # "kb" | "rag"
    uri_or_id: str
    label: str
    page: int
    score: float
    bonus: float = 0.0
    text: str = ""

    @property
    def final_score(self) -> float:
        return self.score + self.bonus


@dataclass
class HybridResult:
    question: str
    intent: str
    entities: dict[str, list[str]]
    sparql: str | None
    sparql_rows: int
    rag_hits: int
    evidence: list[HybridEvidence]
    answer_text: str
    error: str | None = None


class HybridQAService:
    """Hybrid QA: KB (SPARQL) + RAG (semantic top-k) + RAG↔KB links."""

    def __init__(
        self,
        qa: QAService | None = None,
        rag: RagService | None = None,
        rag_links_dir: Path | None = None,
    ) -> None:
        self.qa = qa or QAService()
        self.rag = rag
        self.rag_links_dir = rag_links_dir

    def ask(
        self,
        question: str,
        *,
        book_id: str | None = None,
        top_k: int = 5,
    ) -> HybridResult:
        # 1) KB path
        kb_result: QAResult = self.qa.ask(question)
        kb_evidence = self._kb_to_evidence(kb_result)

        # 2) RAG path
        rag_evidence: list[HybridEvidence] = []
        if self.rag is not None and book_id:
            loaded = self.rag.load(book_id)
            if loaded:
                hits = self.rag.query(book_id, question, top_k=top_k)
                rag_evidence = [
                    HybridEvidence(
                        source="rag",
                        uri_or_id=h.id,
                        label=h.section_id or f"p{h.page}",
                        page=h.page,
                        score=round(h.score, 4),
                        text=h.text,
                    )
                    for h in hits if h.score >= 0.3
                ]

        # 3) Apply RAG↔KB links (bonus for cross-validation)
        if self.rag_links_dir and book_id:
            links_path = self.rag_links_dir / book_id / "rag_kb_links.jsonl"
            if links_path.exists():
                by_chunk: dict[str, float] = {}
                with links_path.open("r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        ln = json.loads(line)
                        by_chunk[ln["chunk_id"]] = ln.get("score", 1.0)
                for ev in rag_evidence:
                    bonus = by_chunk.get(ev.uri_or_id, 0.0) * 0.2
                    ev.bonus = round(bonus, 4)

        # 4) Merge & rerank
        all_ev = kb_evidence + rag_evidence
        all_ev.sort(key=lambda e: e.final_score, reverse=True)
        top = all_ev[: max(top_k, len(kb_evidence))]

        # 5) Build answer text
        answer = self._format_answer(question, kb_result, top)

        return HybridResult(
            question=question,
            intent=kb_result.intent.intent,
            entities={
                "grades": kb_result.entities.grades,
                "units": kb_result.entities.units,
                "topics": kb_result.entities.topics,
            },
            sparql=kb_result.sparql_query,
            sparql_rows=len(kb_result.rows),
            rag_hits=len(rag_evidence),
            evidence=top,
            answer_text=answer,
            error=kb_result.error,
        )

    # ----- helpers -----

    @staticmethod
    def _kb_to_evidence(kb: QAResult) -> list[HybridEvidence]:
        out: list[HybridEvidence] = []
        if not kb.rows:
            return out
        for i, row in enumerate(kb.rows):
            label = row.get("label") or row.get("unit") or row.get("g") or f"row{i}"
            uri = row.get("g") or row.get("unit") or row.get("subject") or label
            out.append(
                HybridEvidence(
                    source="kb",
                    uri_or_id=uri,
                    label=label,
                    page=0,
                    score=1.0 - i * 0.05,  # top row cao hon
                    text=", ".join(f"{k}={v[:40]}" for k, v in row.items()),
                )
            )
        return out

    @staticmethod
    def _format_answer(
        question: str,
        kb: QAResult,
        evidence: list[HybridEvidence],
    ) -> str:
        if not evidence:
            return kb.answer_text
        kb_n = sum(1 for e in evidence if e.source == "kb")
        rag_n = sum(1 for e in evidence if e.source == "rag")
        head = (
            f"Cau hoi: {question}\n"
            f"Intent:  {kb.intent.intent}\n"
            f"Evidence (reranked): {len(evidence)} (KB={kb_n}, RAG={rag_n})"
        )
        lines = [head, "", "Top evidence:"]
        for i, e in enumerate(evidence[:5], 1):
            src = "[KB]" if e.source == "kb" else "[RAG]"
            text = e.text[:80] if e.text else ""
            lines.append(
                f"  {i}. {src} {e.label} (score={e.final_score:.3f}) {text}"
            )
        lines.append("")
        lines.append(f"Tra loi: {kb.answer_text}")
        return "\n".join(lines)


__all__ = ["HybridEvidence", "HybridResult", "HybridQAService"]
