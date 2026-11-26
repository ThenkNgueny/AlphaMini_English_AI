"""Native RAG adapter: canonical KB is the only factual data source.

Only the native
KB-backed implementation in src/rag/engine is imported here: query analysis,
retrieval, grounded validation, response formatting and robot speech.
The KB source adapter replaces all independent Wordlist, BookMap,
PostgreSQL, OCR and PDF ingestion from the external reference.

KB source claims are never upgraded to teacher-approved glossary, verified
lesson, printed page or IPA merely because their text was indexed.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
from typing import Any

from .kb_adapter import KBDataReader, KBSource
from .kb_service import KBBackedRagService, KBHit
from .e5_embedder import configured_embedder
from .embedding_config import active_embedder_name
from .engine.query_analyzer import analyze
from .engine.rag_pipeline import retrieve
from .engine.grounded_generation import _safe_fallback
from .engine.robot_speech import add_speech_text


@dataclass(frozen=True)
class KBRagResult:
    question: str
    status: str
    intent: str
    answer: str
    sources: list[dict[str, Any]]
    retrieved_chunks: list[dict[str, Any]]
    query_analysis: dict[str, Any]
    retrieval_trace: dict[str, Any]
    warnings: list[str]
    speech_text: str
    format_mode: str
    generation_trace: dict[str, Any]
    lexical_coverage: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class KBRagProvider:
    """Provider injecting verified KB text into the single RAG pipeline."""

    def __init__(
        self,
        *,
        reader: KBDataReader | None = None,
        rag_service: KBBackedRagService | None = None,
        selected_graph: str | None = None,
    ) -> None:
        self.reader = reader or KBDataReader()
        self.service = rag_service or KBBackedRagService(
            reader=self.reader,
            embedder=configured_embedder(active_embedder_name()),
        )
        self.selected_graph = selected_graph
        self._resolved: tuple[int, int, int, KBSource] | None = None
        self._last_error = "unresolved_kb_scope"

    def _scope(self, analysis) -> tuple[int, int, int, KBSource] | None:
        if analysis.conflicts or analysis.grade is None or analysis.unit_number is None:
            return None
        if not 1 <= int(analysis.grade) <= 12 or not 1 <= int(analysis.unit_number) <= 30:
            return None
        matched: list[tuple[int, int, int, KBSource]] = []
        for volume in ([analysis.volume] if analysis.volume is not None else [1, 2]):
            if volume not in (1, 2):
                continue
            try:
                source = self.reader.registered_source(int(analysis.grade), int(volume))
                graph = "urn:alphamini:kb-v3:source:" + source.source_sha256
                if self.selected_graph is not None and graph != self.selected_graph:
                    continue
                if (analysis.document_id is not None
                        and analysis.document_id != source.dataset_id):
                    continue
                if int(analysis.unit_number) in self.reader._unit_pages(source).values():
                    matched.append((int(analysis.grade), int(volume),
                                    int(analysis.unit_number), source))
            except (ValueError, KeyError, OSError, TypeError):
                continue
        if len(matched) != 1:
            self._last_error = "ambiguous_or_missing_kb_unit"
            return None
        self._resolved = matched[0]
        return matched[0]

    def _title(self, source: KBSource, unit: int) -> str | None:
        folder = self.reader.profiles_root / source.source_sha256
        for file in (folder / f"unit-{unit:02d}.json",
                     folder / f"unit-{unit}.json"):
            if not file.is_file():
                continue
            data = json.loads(file.read_text(encoding="utf8"))
            if (data.get("grade") == source.grade and data.get("volume") == source.volume
                    and data.get("unit") == unit and data.get("source_graph")
                    == "urn:alphamini:kb-v3:source:" + source.source_sha256):
                return str(data.get("title") or "").strip() or None
        return None

    @staticmethod
    def _source(hit: KBHit, number: int, title: str | None) -> dict[str, Any]:
        return {
            "citation": f"S{number}",
            "source_type": "kb_canonical_source_block",
            "verification_status": "kb_canonical_text_not_teacher_approved",
            "source_graph": hit.source_graph,
            "source_sha256": hit.source_sha256,
            "source_block_ids": list(hit.source_block_ids),
            "document_id": hit.dataset_id,
            "grade": hit.grade, "volume": hit.volume,
            "unit_number": hit.unit, "unit_title": title,
            "pdf_page": hit.page,
            "printed_page": None,
            "excerpt": hit.text[:720],
            "content": hit.text[:720],
            "evidence_role": "retrieved_text_not_approved_definition",
        }

    def _kb_matches(self, question: str, grade: int, volume: int, unit: int,
                    top_k: int) -> list[KBHit]:
        try:
            return self.service.search(
                question, grade=grade, volume=volume, unit=unit, top_k=top_k,
            )
        except (FileNotFoundError, ValueError):
            # search() prefers an existing all-units index; on stale manifest,
            # rebuilding a separate Unit index would never repair the retry.
            source = self.reader.registered_source(grade, volume)
            shared = self.service._index_dir(source, None)
            rebuild_unit = None if (shared / "manifest.json").is_file() else unit
            self.service.sync_from_kb(grade, volume, unit=rebuild_unit)
            return self.service.search(
                question, grade=grade, volume=volume, unit=unit, top_k=top_k,
            )

    def source_answer(self, question: str, analysis, *, top_k: int = 8) -> dict:
        """Source provider for the native KB RAG pipeline."""
        base = {
            "status": "insufficient_evidence",
            "intent": analysis.intent,
            "answer": "KB chưa xác minh được đúng nguồn sách/Unit cho câu hỏi.",
            "sources": [], "matches": [],
            "warnings": ["kb_scope_not_verified"],
            "filters": {
                "grade": analysis.grade, "volume": analysis.volume,
                "unit_number": analysis.unit_number,
                "document_id": analysis.document_id,
            },
            "answer_mode": "rag_kb_grounded",
        }
        scope = self._scope(analysis)
        if scope is None:
            return base
        grade, volume, unit, source = scope
        base["filters"] = {
            "grade": grade, "volume": volume, "unit_number": unit,
            "document_id": source.dataset_id,
        }
        title = self._title(source, unit)
        # Never reinterpret a few Unit-wide OCR blocks as a verified Lesson,
        # a Glossary-approved word sense, an audio recording or a grammar rule.
        unsupported = {
            "vocabulary", "vocabulary_reverse", "vocabulary_occurrence",
            "unit_vocabulary", "grammar", "unit_resources", "audio_playback",
            "audio_activity",
        }
        if analysis.requires_lesson_evidence:
            base["answer"] = (
                f"Đã xác định lớp {grade}, tập {volume}, Unit {unit}, "
                "nhưng chưa có SourceBlock xác minh theo Lesson/Section cụ thể."
            )
            base["warnings"] = ["lesson_evidence_missing"]
            return base
        if analysis.intent in {"vocabulary", "unit_vocabulary"}:
            # Typed Glossary rows originate in the same KB Dataset and have
            # individually image-checked meaning/IPA; there is no guessed
            # lexical sense or a second RAG corpus.
            from .kb_glossary_adapter import checked_glossary_answer
            typed = checked_glossary_answer(
                source=source, unit=unit, title=title,
                intent=analysis.intent, term=analysis.term,
                top_k=top_k, profiles_root=self.reader.profiles_root,
            )
            if typed is not None:
                return {**base, **typed}
        if analysis.intent in unsupported:
            base["answer"] = (
                "Đã xác định được sách và Unit trong KB, nhưng chưa có "
                "bằng chứng đã phê duyệt để khẳng định nghĩa từ, IPA, "
                "ngữ pháp hoặc hoạt động âm thanh được hỏi."
            )
            base["warnings"] = ["kb_approved_claim_missing"]
            return base
        if analysis.intent not in {"curriculum", "unit_overview", "page", "book"}:
            return base
        query = question + (" " + title if title else "")
        matches = self._kb_matches(query, grade, volume, unit, max(2,min(top_k,8)))
        # Hash similarity without an FTS match is not evidence.
        selected = [h for h in matches if h.lexical_match]
        if not selected:
            base["warnings"] = ["no_source_text_match"]
            base["answer"] = "Đã xác định đúng Unit nhưng chưa tìm thấy đoạn văn bản khớp câu hỏi."
            return base
        selected = selected[:3]
        sources = [self._source(h,i,title) for i,h in enumerate(selected,1)]
        lines = [
            f"Dữ liệu KB lớp {grade}, tập {volume}, Unit {unit}"
            + (f" — {title}" if title else "") + ":",
            "Các trích dẫn dưới đây là văn bản Dataset KB, "
            "không phải từ vựng/IPA đã được giáo viên duyệt.",
        ]
        for src in sources:
            excerpt = " ".join(src["excerpt"].split())[:360]
            lines.append(
                f"- Trang PDF {src['pdf_page']}: “{excerpt}” [{src['citation']}]"
            )
        base.update({
            "status": "answered",
            "answer": "\n".join(lines),
            "sources": sources,
            "warnings": ["kb_source_text_not_teacher_approved"],
        })
        return base

    def semantic_search(self, question: str, *, grade=None, volume=None,
                        unit_number=None, document_id=None,lesson_number=None,
                        section=None, term=None,include_unverified_ocr=False,
                        top_k=8) -> dict:
        """SQL/embedding hits from validated KB, never original standalone DB."""
        found = self._resolved
        results = []
        if found is not None and lesson_number is None and section is None:
            g,v,u,source = found
            if ((grade is None or int(grade)==g)
                    and (volume is None or int(volume)==v)
                    and (unit_number is None or int(unit_number)==u)
                    and (document_id is None or document_id==source.dataset_id)):
                title = self._title(source, u)
                for hit in self._kb_matches(question,g,v,u,min(max(1,top_k),12)):
                    results.append({
                        "chunk_id":hit.chunk_id,
                        "document_id":hit.dataset_id,
                        "grade":hit.grade,"volume":hit.volume,
                        "unit_number":hit.unit,
                        "lesson_number":None,"section":None,
                        "pdf_page":hit.page,"printed_page":None,
                        "source_type":"kb_canonical_source_block",
                        "verification_status":"kb_canonical_text_not_teacher_approved",
                        "english":None,"unit_title":title,
                        "content":hit.text,
                        "metadata":{
                            "source_graph":hit.source_graph,
                            "source_sha256":hit.source_sha256,
                            "source_block_ids":list(hit.source_block_ids),
                        },
                        "semantic_score":hit.dense_score,
                        "lexical_match":hit.lexical_match,
                        "rank_score":hit.score,
                    })
        return {
            "query":question,
            "model":type(self.service.embedder).__name__,
            "vector_dimension":self.service.embedder.dim,
            "storage":"kb_derived_sqlite_fts5_plus_vectors",
            "index_documents":1 if found else 0,
            "filters":{
                "grade":grade,"volume":volume,"unit_number":unit_number,
                "document_id":document_id,"lesson_number":lesson_number,
                "section":section,
            },
            "hits":results,"count":len(results),
        }


def run_rag_from_kb(
    question: str, *, grade: int | None = None, volume: int | None = None,
    unit_number: int | None = None, selected_graph: str | None = None,
    reader: KBDataReader | None = None,
    rag_service: KBBackedRagService | None = None,
    top_k: int = 5,
    generation_mode: str = "deterministic",
) -> KBRagResult:
    """Execute KB-native QueryAnalyzer → RAG → evidence formatter → speech.

    Only physical KB Dataset/Unit-profile evidence is used. No external
    source folder is imported and no secondary PDF ingestion is triggered.
    Local Qwen generation is optional and preserves RAG citation validation.
    """
    if generation_mode not in ("deterministic", "local_ollama"):
        raise ValueError("generation_mode chỉ hỗ trợ deterministic hoặc local_ollama")
    # A named headword with separate meaning/IPA + N sentence facets is a
    # grade-scoped text query, not a single-Unit retrieval. Handle it from
    # the registered KB Dataset without fabricating a Unit or WordSense.
    from src.question_answering.source_word_multifacet_v1 import parse_word_multifacet
    requested_word = parse_word_multifacet(question)
    if requested_word is not None:
        from .word_multifacet import run_dataset_word_multifacet
        return run_dataset_word_multifacet(
            question, requested_word, reader=reader,
            selected_graph=selected_graph,
        )
    provider = KBRagProvider(
        reader=reader, rag_service=rag_service, selected_graph=selected_graph,
    )
    result = retrieve(
        question,grade=grade,volume=volume,unit_number=unit_number,
        top_k=top_k,kb_provider=provider,
    )
    # The original formatter fallback is deterministic and doesn't request
    # external OpenAI APIs; preserve its answer when source proof is missing.
    formatted = _safe_fallback(result, question)
    generated_status = "not_requested"
    format_mode = "kb_rag_source_grounded"
    if generation_mode == "local_ollama":
        # No factual generation in the RAG engine. Ollama is handled by a
        # separate language-only layer at the API/presentation boundary.
        generated_status = "language_layer_only"
    result["answer"] = formatted
    result = add_speech_text(result)
    return KBRagResult(
        question=question,
        status=result.get("status","insufficient_evidence"),
        intent=result.get("intent","unsupported"),
        answer=result.get("answer",""),
        sources=result.get("sources") or [],
        retrieved_chunks=result.get("retrieved_chunks") or [],
        query_analysis=result.get("query_analysis") or {},
        retrieval_trace=result.get("retrieval_trace") or {},
        warnings=result.get("warnings") or [],
        speech_text=result.get("speech_text") or "",
        format_mode=format_mode,
        generation_trace={
            "requested_mode": generation_mode,
            "validation_status": generated_status,
            "remote_api_used": False,
        },
        lexical_coverage=result.get("coverage") or {},
    )
