"""KB and RAG are independently selectable sources, never two projects.

KB returns verified Fuseki/ontology QA. RAG searches the already-processed
KB Dataset with the native RAG engine; it NEVER reads the reference ZIP/PDF.
Both run concurrently when selected. Model output cannot replace facts.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable
from time import monotonic


@dataclass
class SourceResult:
    answer_text: str
    source_mode: str
    kb: Any = None
    kb_selection: Any = None
    kb_service: Any = None
    rag: Any = None
    evidence: list[dict[str, Any]] = field(default_factory=list)
    kb_error: str | None = None
    rag_error: str | None = None
    status: dict[str, Any] = field(default_factory=dict)


def _rag_evidence(result: Any) -> list[dict[str, Any]]:
    if result is None or result.status != "answered":
        return []
    from src.rag.kb_adapter import validate_rag_citations
    validate_rag_citations(result.sources)
    evidence = []
    for item in result.sources:
        if (item.get("source_type") != "kb_canonical_source_block"
                or item.get("verification_status")
                    != "kb_canonical_text_not_teacher_approved"
                or not item.get("source_block_ids")
                or not item.get("source_graph")
                or not item.get("source_sha256")
                or not item.get("document_id")):
            raise ValueError("RAG không có bằng chứng SourceBlock hợp lệ")
        evidence.append({
            "subject": item["source_graph"],
            "predicate": (
                f"RAG · Lớp {item['grade']} · Tập {item['volume']} · "
                f"Unit {item['unit_number']} · PDF p.{item['pdf_page']} "
                f"[{item['citation']}]"
            ),
            "object": item.get("excerpt", "")[:650],
            "raw": {**item, "source": "rag_kb_source"},
        })
    return evidence


def _rag_unit_vocabulary_evidence(rag: Any) -> list[dict[str, Any]]:
    """Project typed Unit word rows only from validated physical citations.

    The scoped Dataset reader selects the exact word and primary anchor.
    Multiple words can share one physical block, so keep their proofs even
    when the visible RAG citation cards are deduplicated by SourceBlock.
    """
    if (rag is None or rag.status != "answered" or rag.intent != "GET_VOCAB"
            or rag.retrieval_trace.get("route") != "scoped_learning_exact_source"):
        return []
    proofs = []
    for item in rag.sources:
        row = item.get("unit_vocab_row")
        if not isinstance(row, dict):
            continue
        block = row.get("block")
        word = row.get("word")
        if (row.get("source_type") != "exact_unit_learning_block"
                or row.get("kind") != "vocabulary"
                or not isinstance(word, str) or not word.strip()
                or row.get("display_label") != word
                or not isinstance(block, str) or not block
                or row.get("source_blocks") != [block]
                or item.get("source_block_ids") != [block]
                or row.get("graph") != item.get("source_graph")
                or row.get("unit_number") != item.get("unit_number")
                or str(row.get("grade")) != str(item.get("grade"))
                or str(row.get("volume")) != str(item.get("volume"))
                or str(row.get("page")) != str(item.get("pdf_page"))
                or str(row.get("label") or "")[:720] != item.get("excerpt")):
            # Never accept a partially inconsistent list of typed proofs.
            return []
        proofs.append({
            "subject": block, "predicate": "vocabulary",
            "object": item["excerpt"],
            "raw": {**row, "source": "rag_kb_source"},
        })
    return proofs


def _unique_source_evidence(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One citation per graph + physical SourceBlock across KB and RAG.

    Preserve KB-first order and any RAG citation containing an additional
    genuinely distinct SourceBlock. A page/title/string alone is NOT identity.
    Legacy/unknown citation shapes are passed through unchanged.
    """
    seen: set[tuple[str, str]] = set()
    unique: list[dict[str, Any]] = []
    for item in items:
        raw = item.get("raw") if isinstance(item, dict) else None
        if not isinstance(raw, dict):
            unique.append(item)
            continue
        graph = raw.get("graph") or raw.get("source_graph")
        if not isinstance(graph, str) or not graph.startswith("urn:alphamini:kb-v3:source:"):
            unique.append(item)
            continue
        block_ids = raw.get("source_block_ids")
        if (raw.get("source_type") == "verified_source_block"
                and isinstance(raw.get("block"), str)):
            block_ids = [raw["block"]]
        if (not isinstance(block_ids, (tuple, list)) or not block_ids
                or not all(isinstance(b, str) and b for b in block_ids)):
            unique.append(item)
            continue
        keys = {(graph, block) for block in block_ids}
        if keys.issubset(seen):
            continue
        unique.append(item)
        seen.update(keys)
    return unique


def run_sources(
    question: str, *,
    kb_enabled: bool,
    rag_enabled: bool,
    kb_fetch: Callable[[], tuple[Any, Any, Any]],
    rag_fetch: Callable[[], Any],
    kb_evidence_builder: Callable[[Any], list[dict[str, Any]]],
) -> SourceResult:
    """Run only selected sources; compare their answers without source leakage.

    Both sources are independent execution paths, but RAG provenance remains
    rooted in the physical KB Dataset. Neither selected -> no service called.
    """
    mode = ("kb_rag" if kb_enabled and rag_enabled else
            "kb_only" if kb_enabled else
            "rag_only" if rag_enabled else "off")
    result = SourceResult(answer_text="", source_mode=mode)
    result.status = {
        "kb": {"enabled": kb_enabled, "called": False, "status": "disabled"},
        "rag": {"enabled": rag_enabled, "called": False, "status": "disabled"},
        "ollama_role": "language_only",
    }
    if mode == "off":
        result.answer_text = (
            "Bạn đang tắt cả KB và RAG. Hãy bật ít nhất một nguồn "
            "để AlphaMini trả lời có căn cứ."
        )
        return result

    def fetch_kb():
        start = monotonic()
        try:
            return kb_fetch()
        finally:
            result.status["kb"]["duration_ms"] = int((monotonic() - start) * 1000)

    def fetch_rag():
        start = monotonic()
        try:
            return rag_fetch()
        finally:
            result.status["rag"]["duration_ms"] = int((monotonic() - start) * 1000)

    outcomes: dict[str, Any] = {}
    errors: dict[str, Exception] = {}
    if kb_enabled and rag_enabled:
        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="alphamini-qa") as pool:
            pending = {"kb": pool.submit(fetch_kb), "rag": pool.submit(fetch_rag)}
            for key, future in pending.items():
                try:
                    outcomes[key] = future.result()
                except Exception as exc:
                    errors[key] = exc
    else:
        key = "kb" if kb_enabled else "rag"
        try:
            outcomes[key] = fetch_kb() if kb_enabled else fetch_rag()
        except Exception as exc:
            errors[key] = exc

    from .grounded_composer import compose_answer, compose_rag_only

    paragraphs: list[str] = []
    if kb_enabled:
        result.status["kb"]["called"] = True
        if "kb" in errors:
            result.kb_error = type(errors["kb"]).__name__
            result.status["kb"]["status"] = "unavailable"
        else:
            kb, selection, service = outcomes["kb"]
            result.kb = kb
            result.kb_selection = selection
            result.kb_service = service
            result.status["kb"]["status"] = "error" if kb.error else "answered"
            result.status["kb"]["backend"] = "fuseki_read_only"
            # Only actual executed facet queries are surfaced, not a guessed
            # query inferred from the answer. A partial answer is not complete.
            result.status["kb"]["source_queries"] = list(
                getattr(kb, "source_queries", []) or []
            )
            result.status["kb"]["source_coverage"] = dict(
                getattr(kb, "source_coverage", {}) or {}
            )
            result.status["kb"]["query_count"] = len(
                result.status["kb"]["source_queries"]
            )
            result.kb_error = kb.error
            result.evidence.extend(kb_evidence_builder(kb))
            if kb.answer_text:
                paragraphs.append(kb.answer_text)
    if rag_enabled:
        result.status["rag"]["called"] = True
        if "rag" in errors:
            result.rag_error = type(errors["rag"]).__name__
            result.status["rag"]["status"] = "unavailable"
        else:
            rag = outcomes["rag"]
            # Validate before composition. A malformed RAG response must not
            # crash a healthy KB branch or expose unverified RAG excerpts.
            rag_evidence = []
            try:
                rag_evidence = _rag_evidence(rag)
            except (ValueError, KeyError, TypeError, OSError) as exc:
                result.rag_error = "citation_validation_failed"
                result.status["rag"].update({
                    "status":"evidence_rejected", "reason":str(exc)[:160],
                    "validation":"failed_closed",
                })
                rag = None
            result.rag = rag
            if rag is None:
                if not kb_enabled:
                    paragraphs.append("RAG chưa xác minh được trích dẫn nguồn. Không sử dụng nội dung chưa kiểm chứng.")
            else:
                result.status["rag"].update({
                    "status": rag.status,
                    "intent": rag.intent,
                    "retrieval": "kb_dataset_index",
                    "hits": len(rag.sources),
                    "model": rag.retrieval_trace.get("embedding_model"),
                    "route": rag.retrieval_trace.get("route"),
                    "validation": "physical_source_anchors_valid" if rag_evidence else "no_evidence",
                    "lexical_coverage": getattr(rag, "lexical_coverage", {}),
                })
                if rag.status == "answered" and rag.sources:
                    result.evidence.extend(rag_evidence)
                    if not kb_enabled:
                        paragraphs.append(compose_rag_only(rag))
                elif not kb_enabled:
                    paragraphs.append(compose_rag_only(rag))

    if not paragraphs:
        reason = "Cả hai nguồn hiện không truy xuất được." if kb_enabled and rag_enabled else (
            "KB hiện không truy xuất được." if kb_enabled else
            "RAG hiện không truy xuất được."
        )
        paragraphs.append(reason + " Vui lòng kiểm tra trạng thái nguồn dữ liệu.")
    if kb_enabled and rag_enabled:
        if (result.rag is not None
                and result.rag.status == "answered"
                and result.rag.intent == "CURATED_TENSE_FORMULAS"
                and result.rag.retrieval_trace.get("route")
                    == "fuseki_curated_grammar_tenses_v1"
                and result.rag.generation_trace.get("textbook_evidence") is False
                and not result.rag.sources):
            # This is already a successful Fuseki query to our separate
            # editor-reviewed tense graph, not an unverified Dataset/PDF
            # fallback. The response itself labels the provenance clearly.
            paragraphs = [compose_rag_only(result.rag)]
            result.status["composition"] = {
                "status": "curated_fuseki_grammar_reference",
                "source": "fuseki_curated_grammar_tenses_v1",
                "textbook_verified": False,
            }
        elif result.kb is not None and not result.kb_error:
            combined_answer, composition = compose_answer(
                question=question, kb=result.kb, rag=result.rag,
                kb_evidence=[e for e in result.evidence
                             if e.get("raw", {}).get("source") != "rag_kb_source"],
            )
            result.status["composition"] = composition
            if combined_answer:
                paragraphs = [combined_answer]
        elif result.rag is not None and result.rag.status == "answered":
            # The RAG branch is still scoped to a canonical KB Dataset, but
            # should never be presented as a verified KB answer when Fuseki
            # is unavailable.
            paragraphs = [
                "KB chưa xác minh được câu trả lời trong lượt này. "
                "Đây chỉ là nội dung đối chiếu từ Dataset sách:\n\n"
                + compose_rag_only(result.rag)
            ]
            result.status["composition"] = {"status": "kb_unavailable"}
        else:
            result.status["composition"] = {"status": "sources_unavailable"}
    result.answer_text = "\n\n".join(paragraphs)
    result.evidence = _unique_source_evidence(result.evidence)
    # Use RAG's exact word proofs only when RAG supplied the visible list.
    # A healthy KB list already has its own ordered evidence, never double it.
    if result.kb is None or result.kb_error:
        result.evidence.extend(_rag_unit_vocabulary_evidence(result.rag))
    return result
