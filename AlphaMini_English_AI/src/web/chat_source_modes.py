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
            result.rag = rag
            result.status["rag"].update({
                "status": rag.status,
                "intent": rag.intent,
                "retrieval": "kb_dataset_index",
                "hits": len(rag.sources),
                "model": rag.retrieval_trace.get("embedding_model"),
                "lexical_coverage": getattr(rag, "lexical_coverage", {}),
            })
            if rag.status == "answered" and rag.sources:
                result.evidence.extend(_rag_evidence(rag))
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
        if result.kb is not None and not result.kb_error:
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
    return result
