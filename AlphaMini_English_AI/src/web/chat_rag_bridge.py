"""Conservative KB + RAG evidence fusion for the existing AlphaMini Chat.

The KB QA service always answers first. RAG is *additional source evidence*,
not a replacement for Fuseki/SPARQL, meaning/IPA validation or LLM safeguards.
Only explicit single-grade/single-Unit questions qualify; the actual book
volume is cross-checked against the immutable registered KB Unit profiles.
No PDF/OCR ingestion. A missing/outdated index may be regenerated from the
already-present KB JSON; failures leave the verified KB answer intact.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from src.rag.embedding_config import active_embedder_name
import json
from typing import Any

from src.question_answering.entity_linker import link_entities
from src.rag.e5_embedder import configured_embedder
from src.rag.kb_adapter import KBDataReader
from src.rag.kb_service import KBBackedRagService, KBHit


@dataclass
class ChatRagFusion:
    answer_text: str
    evidence: list[dict[str, Any]]
    telemetry: dict[str, Any]


def resolve_verified_unit(
    question: str, *, selected_graph: str | None = None,
    reader: KBDataReader | None = None,
) -> tuple[int, int, int] | None:
    """Resolve only uniquely identified, registered and profiled KB Units.

    The user must explicitly mention a single grade and Unit. A missing
    volume can be resolved only if precisely ONE registered KB book profile
    contains that Unit (never guess the volume from grade/Unit numbering).
    """
    entities = link_entities(question)
    if len(entities.grades) != 1 or len(entities.units) != 1:
        return None
    if len(entities.volumes) > 1:
        return None
    grade, unit = int(entities.grades[0]), int(entities.units[0])
    reader = reader or KBDataReader()
    volumes = entities.volumes or [1, 2]
    found: list[tuple[int, int, int]] = []
    for volume in volumes:
        try:
            source = reader.registered_source(grade, int(volume))
            expected_graph = "urn:alphamini:kb-v3:source:" + source.source_sha256
            if selected_graph is not None and selected_graph != expected_graph:
                continue
            if unit in reader._unit_pages(source).values():
                found.append((grade, int(volume), unit))
        except (ValueError, OSError, KeyError, TypeError):
            continue
    return found[0] if len(found) == 1 else None


def _verified_unit_title(reader: KBDataReader, grade: int, volume: int, unit: int) -> str | None:
    """Use only the official KB Unit profile title for conservative expansion.

    No LLM translation or invented topic keywords. If the profile has no
    validated title, no expansion occurs and RAG returns no evidence.
    """
    source = reader.registered_source(grade, volume)
    folder = reader.profiles_root / source.source_sha256
    for name in (f"unit-{unit}.json", f"unit-{unit:02d}.json"):
        path = folder / name
        if not path.is_file():
            continue
        profile = json.loads(path.read_text(encoding="utf8"))
        if (profile.get("grade") != grade or profile.get("volume") != volume
                or profile.get("unit") != unit
                or profile.get("source_graph") != "urn:alphamini:kb-v3:source:" + source.source_sha256):
            continue
        title = str(profile.get("title") or "").strip()
        return " ".join(title.split())[:110] if len(title) >= 3 else None
    return None


# Factual answers such as phonetics, meanings, word-senses, totals and
# cross-grade comparisons must not acquire new claims from approximate ranks.
_PASSAGE_INTENTS = frozenset({
    "GET_UNIT_INFO", "GET_TOPIC", "GET_UNIT_CONTENT", "GET_CONTENT",
    "GET_LESSON_INFO", "GET_LESSON_CONTENT",
})


def _eligible(hits: list[KBHit], model_name: str) -> list[KBHit]:
    """RRF is rank-fusion, NOT factual confidence.

    Hash baseline: require lexical matching with source text. Offline E5:
    permit an independently strong normalized dense signal, retaining
    evidence quotations only (not invented explanations/translations).
    """
    return [
        h for h in hits
        if h.lexical_match or (
            model_name == "E5SmallEmbedder"
            and h.dense_score is not None
            and h.dense_score >= 0.82
        )
    ][:2]


def fuse_chat_rag(
    question: str, *,
    kb_answer: str,
    kb_error: str | None,
    kb_intent: str,
    analysis_mode: str,
    selected_graph: str | None,
    mode: str = "auto",
    generation_mode: str = "deterministic",
    reader: KBDataReader | None = None,
    rag_service: KBBackedRagService | None = None,
) -> ChatRagFusion:
    status: dict[str, Any] = {
        "status": "skipped", "retrieval": "fts5_bm25_cosine_rrf",
        "source": "physical_kb_dataset", "hits": 0,
        "added_to_answer": False,
    }
    def finish(answer: str, evidence: list[dict[str, Any]]) -> ChatRagFusion:
        return ChatRagFusion(answer_text=answer, evidence=evidence, telemetry=status)

    if mode == "off" or analysis_mode == "kb_only":
        status["status"] = "disabled"
        return finish(kb_answer, [])
    if kb_error:
        status["status"] = "kb_error"
        return finish(kb_answer, [])

    try:
        reader = reader or KBDataReader()
        if mode == "upstream":
            # Execute the native QueryAnalyzer/RAG pipeline and its
            # original source formatter/speech, with KB as the sole provider.
            from src.rag.pipeline_adapter import run_rag_from_kb
            service = rag_service or KBBackedRagService(
                reader=reader,
                embedder=configured_embedder(active_embedder_name()),
            )
            result = run_rag_from_kb(
                question,selected_graph=selected_graph,
                reader=reader,rag_service=service,top_k=5,
                generation_mode=generation_mode,
            )
            status["pipeline"] = "rag_kb_native"
            status["retrieval_trace"] = result.retrieval_trace
            status["generation"] = result.generation_trace
            status["rag_intent"] = result.intent
            if result.status != "answered" or not result.sources:
                status["status"] = "insufficient_evidence"
                status["warnings"] = result.warnings
                return finish(kb_answer, [])
            evidence = []
            for source in result.sources:
                if (source.get("source_type") != "kb_canonical_source_block"
                        or not source.get("source_block_ids")
                        or not source.get("source_graph")):
                    raise ValueError("RAG source provenance invalid")
                evidence.append({
                    "subject": source["source_graph"],
                    "predicate": (
                        f"RAG gốc · Lớp {source['grade']} · Tập {source['volume']} · "
                        f"Unit {source['unit_number']} · PDF p.{source['pdf_page']} "
                        f"[{source['citation']}]"
                    ),
                    "object": source.get("excerpt", "")[:650],
                    "raw": {**source, "source": "rag_kb_source"},
                })
            status["status"] = "retrieved"
            status["hits"] = len(evidence)
            status["model"] = result.retrieval_trace.get("embedding_model")
            if (kb_intent in {"GET_UNIT_INFO","GET_TOPIC","GET_UNIT_CONTENT","GET_CONTENT"}
                    and result.intent in ("curriculum", "unit_overview")):
                if ("chưa có dữ liệu" in kb_answer.casefold()
                        or "không tìm thấy dữ liệu" in kb_answer.casefold()):
                    kb_answer = (
                        "**KB Ontology:** Bản ghi Unit chưa được truy vấn xác minh; "
                        "phần dưới đây sử dụng SourceBlock từ Dataset KB."
                    )
                    status["kb_ontology_gap"] = True
                status["added_to_answer"] = True
                return finish(
                    kb_answer + "\n\n**RAG — ngữ cảnh mở rộng có nguồn:**\n"
                    + result.answer, evidence,
                )
            return finish(kb_answer,evidence)
        scope = resolve_verified_unit(
            question, selected_graph=selected_graph, reader=reader,
        )
        if scope is None:
            status["status"] = "unresolved_kb_scope"
            return finish(kb_answer, [])
        grade, volume, unit = scope
        status["scope"] = {"grade": grade, "volume": volume, "unit": unit}
        service = rag_service or KBBackedRagService(
            reader=reader, embedder=configured_embedder(active_embedder_name()),
        )
        try:
            matches = service.search(
                question, grade=grade, volume=volume, unit=unit, top_k=8,
            )
        except (FileNotFoundError, ValueError):
            # The complete KB physical dataset exists, so re-index *only*
            # these already-extracted SourceBlocks. No PDF/OCR/Fuseki write.
            status["index_updated"] = True
            service.sync_from_kb(grade, volume, unit=unit)
            matches = service.search(
                question, grade=grade, volume=volume, unit=unit, top_k=8,
            )
        accepted = _eligible(matches, type(service.embedder).__name__)
        if not accepted and kb_intent in _PASSAGE_INTENTS:
            # Vietnamese textbook questions often mention only the Unit
            # number. The validated KB English title helps FTS5 retrieval
            # without pretending hash embeddings understand Vietnamese.
            title = _verified_unit_title(reader, grade, volume, unit)
            if title:
                expanded = service.search(
                    question + " " + title,
                    grade=grade, volume=volume, unit=unit, top_k=8,
                )
                accepted = _eligible(expanded, type(service.embedder).__name__)
                if accepted:
                    status["expanded_with_kb_title"] = True
        if not accepted:
            status["status"] = "no_matching_passage"
            return finish(kb_answer, [])
        status["status"] = "retrieved"
        status["hits"] = len(accepted)
        status["model"] = type(service.embedder).__name__
        evidence: list[dict[str, Any]] = []
        for hit in accepted:
            raw = asdict(hit)
            raw["source"] = "rag_kb_verified_scope"
            evidence.append({
                "subject": hit.source_graph,
                "predicate": f"RAG · Lớp {hit.grade} · Tập {hit.volume} · "+(f"Unit {hit.unit}" if hit.unit else "Chưa gán Unit")+f" · PDF p.{hit.page}",
                "object": hit.text[:650],
                "raw": raw,
            })

        # Only text/activity/explanation intents receive an additional
        # verbatim cited excerpt in the main answer. Other intent outputs
        # keep exactly the KB text, but can show inspectable RAG evidence.
        if kb_intent in _PASSAGE_INTENTS:
            excerpt = " ".join(accepted[0].text.split())[:240]
            # A missing ontology result does not imply that the physical KB
            # Dataset is empty. RAG supplies source text only; do not leave a
            # misleading definitive "no data" statement above the quote.
            if ("chưa có dữ liệu" in kb_answer.casefold()
                    or "không tìm thấy dữ liệu" in kb_answer.casefold()):
                title = _verified_unit_title(reader, grade, volume, unit)
                label = f", nhan đề “{title}”" if title else ""
                kb_answer = (
                    f"**Đã tìm thấy văn bản nguồn KB:** Lớp {grade}, "
                    f"tập {volume}, Unit {unit}{label}. "
                    "Truy vấn ontology/Fuseki hiện chưa xác nhận bản ghi "
                    "Unit tương ứng; các đoạn dưới đây là trích dẫn từ "
                    "Dataset sách, không phải nghĩa/IPA đã được phê duyệt."
                )
                status["kb_ontology_gap"] = True
            footer = (
                "\n\n**Đoạn sách liên quan (RAG, trích từ dữ liệu KB):** "
                f"Lớp {grade}, tập {volume}, Unit {unit}, "
                f"trang PDF {accepted[0].page}: “{excerpt}”"
            )
            status["added_to_answer"] = True
            return finish(kb_answer + footer, evidence)
        return finish(kb_answer, evidence)
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        # The KB answer is the authority; failure in an auxiliary vector
        # index must never turn an otherwise valid KB answer into an error.
        status["status"] = "unavailable"
        status["error_type"] = type(exc).__name__
        return finish(kb_answer, [])
