"""Chat NLP REST route — Phase 11.6.

POST /api/chat -> {question, session_id?} -> {
    session_id, answer_text, intent, entities, sparql_query,
    rows, error, route, evidence
}

Lưu cả user + assistant message vào chat_session/chat_message để có
lịch sử cuộc hội thoại.
"""
from __future__ import annotations

import logging
import sys
import time
import uuid
from typing import Any

# PYTHONPATH guard
from . import _path  # noqa: F401

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StrictBool
from typing import Literal

# UTF-8 stdout
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

from . import db as webdb

from src.question_answering.graph_scope import CATALOGUE_GRAPH
from src.question_answering.service import ConversationContext, QAService
from .qa_backend_v3 import create_web_qa

router = APIRouter()
log = logging.getLogger("src.web.routes_chat")


@router.get("/api/chat/coverage")
def api_chat_coverage(grade: int | None = None,
                      volume: int | None = None,
                      page: int | None = None) -> dict[str, Any]:
    """Source registration and page completeness; no Fuseki/LLM needed.

    An unregistered volume does not prove a term is absent from that book.
    """
    from src.kb.source_coverage_v1 import current_coverage, coverage_scope
    report = current_coverage()
    scope = coverage_scope(report, grade=grade, volume=volume, page=page)
    return {
        "scope": scope,
        "inventory_sha256": report["inventory_sha256"],
        "registered_sources": report["total_registered_sources"],
        "configured_slots": report["total_configured_slots"],
        "unregistered_slots": report["unregistered_slots"],
        "complete_source_datasets": report["complete_source_datasets"],
        "ingested_pages": report["total_ingested_pages"],
        "source_semantics": report["absence_policy"],
        "slots": [s for s in report["slots"] if grade is None or s["grade"] == grade],
    }


@router.get("/api/chat/understanding")
def api_chat_understanding_status() -> dict[str, Any]:
    """Report the actual NLU engine, not an assumed AI capability.

    Configuration alone does not prove the model endpoint is reachable.
    Never expose credentials or environment variables in responses.
    """
    from src.question_answering.ontology_dynamic_qa import semantic_model_enabled

    enabled = semantic_model_enabled()
    from os import getenv
    is_local = getenv("ALPHAMINI_NL2SPARQL_ENGINE", "").lower() in ("", "ollama")
    local_state = {}
    if is_local:
        from src.question_answering.local_llm_v3 import local_model_status
        local_state = local_model_status()
    ready = bool(local_state.get("model_connected"))
    configured = enabled or ready
    return {
        "engine": ("kb_hybrid_local" if ready else
                   "ontology_semantic_model" if enabled else
                   "rules_fallback"),
        "model_configured": configured,
        "analysis_modes": ["kb_only", "hybrid_auto", "qwen_always"],
        "default_analysis_mode": "hybrid_auto",
        "model_connected": local_state.get("model_connected"),
        "ollama_running": local_state.get("ollama_running", False),
        "model": local_state.get("model"),
        "provider": local_state.get("provider"),
        "uses_ontology_compiler": configured,
        "read_only": True,
        "description": (
            "Ollama sẵn sàng hỗ trợ hiểu câu hỏi (truy vấn có kiểu) và diễn đạt; tri thức vẫn do KB/RAG cung cấp."
            if ready else
            "Qwen3 chưa có trong Ollama hoặc Ollama chưa chạy. Hãy cài qwen3:0.6b; khi chưa có mô hình, Chat dùng KB dự phòng."
            if is_local else
            "Bộ lập kế hoạch ngữ nghĩa đã được cấu hình; chưa xác minh kết nối mô hình."
        ),
    }
# TongHop graph luon co mat trong multi-graph query (default KB).
_TONGHOP_GRAPH = CATALOGUE_GRAPH  # urn:alphamini:tonghop:global-success

#: The conversation context of every session.  A follow-up question
#: Chat context is reconstructed per request from the SAME session's
#: persisted assistant metadata. No process-global dictionary that loses
#: referents on restart or leaks them across sessions.


# --- schemas ---

class ChatIn(BaseModel):
    question: str = Field(..., min_length=1)
    session_id: str | None = None
    # Optional explicit local Fuseki source; no arbitrary URL/endpoint.
    dataset: str | None = None
    graph: str | None = None
    # Per-request override. Defaults ON for existing API clients, preserving
    # the previous hybrid behavior. OFF must never invoke an LLM.
    use_qwen3: StrictBool = True  # Backward-compatible legacy toggle.
    analysis_mode: Literal["kb_only", "hybrid_auto", "qwen_always"] | None = None
    # Only source-backed RAG; "auto" is active with hybrid modes and
    # an unambiguous KB-verified grade/Unit scope. No second PDF ingestion.
    rag_mode: Literal["auto", "off", "upstream"] = "auto"
    rag_generation_mode: Literal["deterministic", "local_ollama"] = "deterministic"
    # Native, independent source switches. None means a legacy API client;
    # the Web UI always supplies both bools, bypassing legacy RAG variants.
    kb_enabled: StrictBool | None = None
    rag_enabled: StrictBool | None = None
    ollama_enabled: StrictBool = False  # optional LANGUAGE style; not facts


class ChatOut(BaseModel):
    session_id: str
    answer_text: str
    intent: str
    entities: dict[str, Any]
    sparql_query: str | None
    # RDF-backed answers include numeric grade/page and boolean quality flags.
    # Preserve their real types instead of forcing the old string-only schema.
    rows: list[dict[str, Any]]
    evidence: list[dict[str, Any]]
    error: str | None = None
    route: str
    duration_ms: int
    graphs: list[str] = Field(default_factory=list)  # multi-graph query (Phase 12)
    qa_backend: str = "unspecified"
    dataset: str = "AlphaminiEnglishAi"
    graph: str | None = None
    qwen3_enabled: bool = True
    qwen3_called: bool = False
    qwen3_used: bool = False
    analysis_mode: str = "hybrid_auto"
    router_telemetry: dict[str, Any] = Field(default_factory=dict)
    rag_telemetry: dict[str, Any] = Field(default_factory=dict)
    kb_telemetry: dict[str, Any] = Field(default_factory=dict)
    coverage: dict[str, Any] = Field(default_factory=dict)
    source_mode: str = "legacy"
    kb_enabled: bool = True
    rag_enabled: bool = False
    ollama_enabled: bool = False
    ollama_telemetry: dict[str, Any] = Field(default_factory=dict)


# --- helpers ---

def _intent_to_str(intent: Any) -> str:
    if intent is None:
        return "unknown"
    return getattr(intent, "intent", None) or getattr(intent, "name", None) or str(intent)


def _entities_to_dict(entities: Any) -> dict[str, Any]:
    if entities is None:
        return {}
    out: dict[str, Any] = {}
    for attr in (
        "grades",
        "volumes",
        "units",
        "lessons",
        "pages",
        "topics",
        "content_types",
        "scope",
        "book_mentions",
    ):
        v = getattr(entities, attr, None)
        if not v:
            continue
        if isinstance(v, (list, tuple)):
            out[attr] = [str(x) for x in v]
        else:
            out[attr] = str(v)
    return out


def _build_evidence(intent_str: str, rows: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Tóm tắt rows thành evidence cards cho UI.

    Mỗi row từ QAResult là {var_name: value}. Ta giữ nguyên và thêm
    guessed kind (Book/Unit/Lesson/Page) dựa trên intent + variable name.
    """
    evidence: list[dict[str, Any]] = []
    for row in rows[:50]:
        # Heuristic: lấy biến subject/object nếu có
        # v3 rows may be source-block evidence, not only old subject/predicate/object.
        # Surface exact book/graph, source block and quoted textbook text.
        s = (row.get("subject") or row.get("source_block_id") or row.get("block")
             or row.get("book") or row.get("s") or row.get("graph") or row.get("g") or "")
        p = row.get("predicate") or row.get("p") or row.get("kind") or row.get("sourceContentType") or ""
        o = (row.get("object") or row.get("name") or row.get("o")
             or row.get("title") or row.get("label") or row.get("text") or "")
        if intent_str == "SAMPLE_EXERCISES" and isinstance(row.get("content"), list):
            # The raw OCR lines remain inspectable in the evidence panel,
            # while the main answer shows readable exercises, not graph IDs.
            o = str(row.get("label") or "") + "\n" + "\n".join(
                str(x) for x in row["content"][:12]
            )
        evidence.append({
            "subject": s,
            "predicate": p,
            "object": o,
            "raw": row,
        })
    return evidence


def _route_label(intent_str: str, sparql: str | None) -> str:
    if not sparql:
        return "no_sparql"
    if intent_str in ("list_grades", "list_units", "list_lessons", "list_books"):
        return "fuseki_list"
    if intent_str in ("count_grades", "count_units", "count_lessons"):
        return "fuseki_count"
    if intent_str == "definition":
        return "fuseki_definition"
    if intent_str == "vocabulary":
        return "fuseki_vocab"
    return "fuseki_query"


def _api_chat_source_modes(
    body: ChatIn, *, sid: str, context: ConversationContext,
    dataset_name: str, chosen_graph: str | None, started: float,
) -> ChatOut:
    """Independent KB/RAG retrieval. Ollama cannot supply source facts."""
    from .chat_source_modes import run_sources
    from .chat_language import language_assist
    from .chat_context_v3 import context_to_metadata
    from .chat_dataset_router import choose_web_qa
    from src.rag.pipeline_adapter import run_rag_from_kb
    from src.question_answering.entity_linker import link_entities

    kb_on = body.kb_enabled is not False
    rag_on = body.rag_enabled is not False

    def kb_fetch():
        graphs = [_TONGHOP_GRAPH, *webdb.list_upload_graph_uris()]
        selection = (
            choose_web_qa(context, dataset=dataset_name, graph=chosen_graph)
            if body.dataset is not None or chosen_graph
            else create_web_qa(context, legacy_graphs=graphs)
        )
        qa = selection.service
        # Exact KB facts and source-backed translations must not be rewritten
        # by Qwen. The optional Ollama language assistant runs *after* both
        # sources have finished, and may change whitespace only.
        qa.analysis_mode = "kb_only"
        qa.qwen3_enabled = False
        # The user's independent Ollama switch controls ONLY optional
        # Vietnamese vocabulary/sentence annotations on verified Unit
        # SourceBlocks. It cannot select sources or change KB assertions.
        qa.unit_language_enabled = bool(body.ollama_enabled)
        return qa.ask(body.question), selection, qa

    def rag_fetch():
        # The ONLY RAG implementation in source reads KB Dataset JSON.
        return run_rag_from_kb(
            body.question, selected_graph=chosen_graph, top_k=5,
            generation_mode="deterministic",
        )

    outcome = run_sources(
        body.question, kb_enabled=kb_on, rag_enabled=rag_on,
        kb_fetch=kb_fetch, rag_fetch=rag_fetch,
        kb_evidence_builder=lambda kb: _build_evidence(
            _intent_to_str(kb.intent), kb.rows
        ),
    )
    answer, lang = language_assist(
        outcome.answer_text, question=body.question,
        source_mode=outcome.source_mode, enabled=body.ollama_enabled,
        has_evidence=bool(outcome.evidence),
    )
    kb = outcome.kb
    rag = outcome.rag
    qwen_called = bool(lang["called"] or getattr(outcome.kb_service, "qwen3_called", False))
    qwen_used = bool(lang["used"] or getattr(outcome.kb_service, "qwen3_used", False))
    intent = (_intent_to_str(kb.intent) if kb is not None else
              rag.intent if rag is not None else "SOURCE_DISABLED")
    entities = (_entities_to_dict(kb.entities) if kb is not None else
                _entities_to_dict(link_entities(body.question))
                if kb_on or rag_on else {})
    rows = kb.rows if kb is not None else []
    # Scope facts are computed from the registered physical source inventory,
    # never from answer text or retrieval scores. Empty queries do not prove
    # absence from books which were never registered.
    from src.kb.source_coverage_v1 import current_coverage, coverage_scope
    def _single_number(values):
        if not isinstance(values, (list, tuple)) or len(values) != 1:
            return None
        try:
            return int(values[0])
        except (ValueError, TypeError):
            return None
    scope_grade = _single_number(entities.get("grades"))
    scope_volume = _single_number(entities.get("volumes")) if scope_grade else None
    source_scope = coverage_scope(
        current_coverage(), grade=scope_grade, volume=scope_volume,
    )
    # Official project curriculum convention: Global Success Grades 7-12
    # are each a SINGLE textbook. Their Volume 2 is not a missing upload.
    # Prevent any fallback/router from fabricating pages or implying a
    # non-existent book is merely unregistered.
    unsupported_single_volume = (
        source_scope.get("status") == "OUTSIDE_CONFIGURED_VOLUMES"
        and scope_grade in range(7, 13) and scope_volume == 2
    )
    if unsupported_single_volume:
        answer = (
            f"Global Success lớp {scope_grade} chỉ có một cuốn, không có tập 2. "
            f"Bạn có thể hỏi theo lớp {scope_grade} hoặc cuốn duy nhất của lớp này."
        )
        rows = []
    outcome.status["kb"]["source_scope"] = source_scope
    from src.kb.source_assertion_contract_v1 import verify_assertion_rows
    outcome.status["kb"]["assertion_evidence"] = (
        verify_assertion_rows(rows, coverage=current_coverage())
        if kb is not None else {"status": "KB_NOT_CALLED"}
    )
    facets = outcome.status["kb"].get("source_coverage") or {}
    incomplete_examples = (
        isinstance(facets.get("examples_requested"), int)
        and int(facets.get("examples_found") or 0) < facets["examples_requested"]
    )
    if (kb is not None and not source_scope.get("complete")
            and (not rows or incomplete_examples)):
        missing = source_scope.get("unregistered_volumes") or []
        if missing:
            labels = ", ".join(
                f"lớp {s['grade']} tập {s['volume']}" for s in missing
            )
            answer = answer.rstrip() + "\n" + (
                "Lưu ý độ bao phủ KB: chưa đăng ký nguồn " + labels + ". "
                "Kết quả không tìm thấy chỉ áp dụng cho các PDF đã nạp; "
                "không kết luận nội dung không có trong sách chưa đăng ký."
            )
    query = kb.sparql_query if kb is not None else None
    graphs = list(kb.graphs) if kb is not None else []
    error = (None if unsupported_single_volume else
             kb.error if kb is not None else None)
    route = outcome.source_mode
    duration = int((time.monotonic() - started) * 1000)
    qa_backend = (outcome.kb_selection.backend
                  if outcome.kb_selection is not None else "not_called")
    router_telemetry = (getattr(outcome.kb_service, "hybrid_router", {})
                        if outcome.kb_service is not None else {})
    rag_state = {
        **outcome.status["rag"],
        "composition": outcome.status.get("composition", {}),
        "pipeline": "rag_kb_native" if rag_on else "disabled",
        "source": "physical_kb_dataset" if rag_on else "disabled",
    }
    meta = {
        "intent": intent, "qa_backend": qa_backend,
        "dataset": dataset_name, "graph": chosen_graph,
        "graphs": graphs, "evidence": outcome.evidence,
        "entities": entities, "sparql_query": query,
        "row_count": len(rows), "evidence_count": len(outcome.evidence),
        "route": route, "duration_ms": duration, "error": error,
        "qwen3_enabled": body.ollama_enabled,
        "qwen3_called": qwen_called, "qwen3_used": qwen_used,
        "analysis_mode": "source_controlled",
        "source_mode": outcome.source_mode,
        "kb_enabled": kb_on, "rag_enabled": rag_on,
        "ollama_enabled": body.ollama_enabled,
        "ollama_telemetry": lang,
        "kb_telemetry": outcome.status["kb"],
        "coverage": source_scope,
        "router_telemetry": router_telemetry,
        "rag_telemetry": rag_state,
        "qa_context_v3": context_to_metadata(context),
    }
    webdb.append_chat_message(sid, role="assistant", content=answer, meta=meta)
    return ChatOut(
        session_id=sid, answer_text=answer,
        intent=intent, entities=entities, sparql_query=query,
        rows=rows, evidence=outcome.evidence, error=error,
        route=route, duration_ms=duration, graphs=graphs,
        qa_backend=qa_backend, dataset=dataset_name, graph=chosen_graph,
        qwen3_enabled=body.ollama_enabled,
        qwen3_called=qwen_called, qwen3_used=qwen_used,
        analysis_mode="source_controlled",
        router_telemetry=router_telemetry, rag_telemetry=rag_state,
        kb_telemetry=outcome.status["kb"], coverage=source_scope,
        source_mode=outcome.source_mode,
        kb_enabled=kb_on, rag_enabled=rag_on,
        ollama_enabled=body.ollama_enabled, ollama_telemetry=lang,
    )


# --- POST /api/chat ---

@router.post("/api/chat", response_model=ChatOut)
def api_chat(body: ChatIn) -> ChatOut:
    """Hỏi QAService. Trả câu trả lời + route + evidence."""
    from src.question_answering.service import QAService

    from src.kb.publication_guard import PRODUCTION_DATASET
    from .chat_dataset_router import choose_web_qa
    from .fuseki_selection import DatasetSelectionError, resolve_selection

    # Reject an invalid selection BEFORE persisting a chat message. Invalid
    # graph/dataset must not silently run on another source.
    native_mode = body.kb_enabled is not None or body.rag_enabled is not None
    # A RAG-only request must not require a live Fuseki server. The RAG
    # evidence is checked against registered KB dataset SHA + SourceBlocks.
    if native_mode and body.kb_enabled is False:
        from re import fullmatch
        if body.dataset not in (None, PRODUCTION_DATASET):
            raise HTTPException(status_code=400, detail="RAG chỉ truy xuất Dataset KB đã đăng ký.")
        if body.graph and not fullmatch(
            r"urn:alphamini:kb-v3:source:[0-9a-f]{64}", body.graph
        ):
            raise HTTPException(status_code=400, detail="RAG cần Source Graph KB hợp lệ.")
    elif body.dataset is not None or body.graph is not None:
        try:
            resolve_selection(body.dataset, body.graph)
        except DatasetSelectionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=503, detail="Không đọc được danh sách Dataset Fuseki.") from exc
    dataset_name = body.dataset or PRODUCTION_DATASET
    chosen_graph = body.graph or None
    sid = body.session_id or uuid.uuid4().hex
    webdb.ensure_chat_session(sid)

    # Recover verified lexical referent and book context BEFORE saving
    # the current user utterance. No cross-session or assistant-prose guesses.
    from .chat_context_v3 import restore_chat_context, context_to_metadata
    earlier = webdb.list_recent_chat_messages(sid)
    latest_answer = next((m for m in reversed(earlier) if m.get("role") == "assistant"), None)
    latest_meta = (latest_answer or {}).get("meta") or {}
    source_mode_for_turn = (
        "kb_rag" if body.kb_enabled is not False and body.rag_enabled is not False else
        "kb_only" if body.kb_enabled is not False else
        "rag_only" if body.rag_enabled is not False else "off"
    ) if native_mode else "legacy"
    if (latest_meta.get("dataset") or PRODUCTION_DATASET) != dataset_name or (latest_meta.get("graph") or None) != chosen_graph or (
        native_mode and latest_meta and latest_meta.get("source_mode", "legacy") != source_mode_for_turn
    ):
        context = ConversationContext()  # no cross-Dataset referent leakage
    else:
        context = restore_chat_context(earlier)
        # Recover verified SourceBlock text from the most recent successful
        # assistant evidence, never from free-form AI-generated prose. Keep
        # it isolated to the same Dataset AND Named Graph selection.
        from src.question_answering.source_reverse_provenance_v3 import referents_from_evidence
        for previous in reversed(earlier):
            if previous.get("role") != "assistant":
                continue
            previous_meta = previous.get("meta") or {}
            if ((previous_meta.get("dataset") or PRODUCTION_DATASET) != dataset_name
                    or (previous_meta.get("graph") or None) != chosen_graph):
                break
            if previous_meta.get("error") or previous_meta.get("intent") in (
                "CLARIFICATION_NEEDED", "error", "UNKNOWN", "unknown"
            ):
                continue
            context.source_referents = referents_from_evidence(
                previous_meta.get("evidence") or []
            )
            break
    # Persisted single-word context cannot represent a previous multiword
    # GET_VOCAB list from older Chat versions. Recover its source-backed rows
    # across clarification failures, but never across Dataset/Graph boundaries.
    if not context.lexical_batch:
        from src.question_answering.vocabulary_sequence_v3 import recovered_vocab_referents
        for previous in reversed(earlier):
            if previous.get("role") != "assistant":
                continue
            prior_meta = previous.get("meta") or {}
            if ((prior_meta.get("dataset") or PRODUCTION_DATASET) != dataset_name
                    or (prior_meta.get("graph") or None) != chosen_graph):
                break
            if prior_meta.get("error") or prior_meta.get("intent") in (
                    "CLARIFICATION_NEEDED", "UNKNOWN", "unknown", "error"):
                continue
            if prior_meta.get("intent") in (
                    "GET_VOCAB", "GET_VOCAB_MEANING", "GET_VOCAB_PRONUNCIATION"):
                context.lexical_batch = recovered_vocab_referents(
                    prior_meta.get("evidence") or []
                )
                context.lexical_seen = [r["word"] for r in context.lexical_batch]
            break
    webdb.append_chat_message(sid, role="user", content=body.question)

    t0 = time.monotonic()
    if native_mode:
        return _api_chat_source_modes(
            body, sid=sid, context=context, dataset_name=dataset_name,
            chosen_graph=chosen_graph, started=t0,
        )
    try:
        # Multi-graph: TongHop (default KB) + cac graph upload thanh cong.
        # The Dataset graphs that hold the page content are resolved
        # from the question itself (src/question_answering/graph_scope.py).
        graphs = [_TONGHOP_GRAPH, *webdb.list_upload_graph_uris()]
        selection = (choose_web_qa(context, dataset=dataset_name, graph=chosen_graph)
                     if body.dataset is not None or chosen_graph else
                     create_web_qa(context, legacy_graphs=graphs))
        qa = selection.service
        # This belongs to THIS request's QA instance, not os.environ or a
        # shared mutable global. Concurrent users may choose opposite modes.
        effective_mode = body.analysis_mode or (
            "hybrid_auto" if body.use_qwen3 else "kb_only"
        )
        qa.analysis_mode = effective_mode
        qa.qwen3_enabled = effective_mode != "kb_only"
        result = qa.ask(body.question)
    except Exception as exc:  # noqa: BLE001
        duration_ms = int((time.monotonic() - t0) * 1000)
        err = f"{type(exc).__name__}: {exc}"
        webdb.append_chat_message(
            sid, role="assistant", content="Lỗi: " + err, meta={"error": err}
        )
        return ChatOut(
            session_id=sid,
            answer_text="Xin lỗi, có lỗi xảy ra: " + err,
            intent="error",
            entities={},
            sparql_query=None,
            rows=[],
            evidence=[],
            error=err,
            route="error",
            duration_ms=duration_ms, dataset=dataset_name, graph=chosen_graph,
            qwen3_enabled=body.use_qwen3,
            analysis_mode=body.analysis_mode or (
                "hybrid_auto" if body.use_qwen3 else "kb_only"
            ),
        )

    intent_str = _intent_to_str(result.intent)
    entities_d = _entities_to_dict(result.entities)
    evidence = _build_evidence(intent_str, result.rows)
    route = _route_label(intent_str, result.sparql_query)

    # The KB/Fuseki answer is authoritative; add only individually source-
    # scoped, traceable RAG excerpts, never inferred meanings or raw scores.
    from .chat_rag_bridge import fuse_chat_rag
    rag_fusion = fuse_chat_rag(
        body.question,
        kb_answer=result.answer_text,
        kb_error=result.error,
        kb_intent=intent_str,
        analysis_mode=effective_mode,
        selected_graph=chosen_graph,
        mode=body.rag_mode,
        generation_mode=body.rag_generation_mode,
    )
    answer_text = rag_fusion.answer_text
    evidence.extend(rag_fusion.evidence)
    duration_ms = int((time.monotonic() - t0) * 1000)

    # Lưu assistant message với meta
    webdb.append_chat_message(
        sid,
        role="assistant",
        content=answer_text,
        meta={
            "intent": intent_str,
            "qa_backend": selection.backend,
            "dataset": selection.dataset,
            "graph": chosen_graph,
            "graphs": list(result.graphs),
            "evidence": evidence,
            "entities": entities_d,
            "sparql_query": result.sparql_query,
            "row_count": len(result.rows),
            "evidence_count": len(evidence),
            "route": route,
            "duration_ms": duration_ms,
            "error": result.error,
            "qwen3_enabled": effective_mode != "kb_only",
            "analysis_mode": effective_mode,
            "router_telemetry": getattr(qa, "hybrid_router", {}),
            "rag_telemetry": rag_fusion.telemetry,
            "qwen3_called": bool(getattr(qa, "qwen3_called", False)),
            "qwen3_used": bool(getattr(qa, "qwen3_used", False)),
            "qa_context_v3": context_to_metadata(context),
        },
    )

    return ChatOut(
        session_id=sid,
        answer_text=answer_text,
        intent=intent_str,
        entities=entities_d,
        sparql_query=result.sparql_query,
        rows=result.rows,
        evidence=evidence,
        error=result.error,
        route=route,
        duration_ms=duration_ms,
        graphs=list(result.graphs),
        qa_backend=selection.backend,
        dataset=selection.dataset,
        graph=chosen_graph,
        qwen3_enabled=effective_mode != "kb_only",
        analysis_mode=effective_mode,
        router_telemetry=getattr(qa, "hybrid_router", {}),
        rag_telemetry=rag_fusion.telemetry,
        qwen3_called=bool(getattr(qa, "qwen3_called", False)),
        qwen3_used=bool(getattr(qa, "qwen3_used", False)),
    )


# Per-session, source-backed comparison metrics; no new storage or RDF writes.
# This is operational telemetry, NOT a claim of intent accuracy without gold labels.
@router.get("/api/chat/analysis/metrics")
def api_chat_analysis_metrics(session_id: str, limit: int = 200) -> dict[str, Any]:
    import statistics
    import re
    if not re.fullmatch(r"[A-Za-z0-9-]{12,70}", session_id):
        raise HTTPException(status_code=422, detail="Invalid chat session ID")
    history = webdb.list_recent_chat_messages(
        session_id, limit=max(1, min(limit, 200)),
    )
    buckets: dict[str, list[dict[str, Any]]] = {
        "kb_only": [], "hybrid_auto": [], "qwen_always": [],
    }
    for entry in history:
        if entry.get("role") != "assistant":
            continue
        m = entry.get("meta") or {}
        if not isinstance(m, dict):
            continue
        mode = m.get("analysis_mode")
        if mode in buckets:
            buckets[mode].append(m)

    def percentile(items: list[int], value: float) -> int | None:
        if not items:
            return None
        ordered = sorted(items)
        return ordered[min(len(ordered) - 1, int((len(ordered) - 1) * value))]

    measured = {}
    for mode, records in buckets.items():
        durations = [
            int(m["duration_ms"]) for m in records
            if isinstance(m.get("duration_ms"), (int, float))
            and 0 <= m["duration_ms"] <= 3600000
        ]
        model_lat = [
            int((m.get("router_telemetry") or {}).get("model_ms", 0))
            for m in records
            if (m.get("router_telemetry") or {}).get("model_called")
        ]
        measured[mode] = {
            "turns": len(records),
            "model_calls": sum(bool(m.get("qwen3_called")) for m in records),
            "typed_model_validated": sum(
                bool((m.get("router_telemetry") or {}).get("model_valid"))
                for m in records
            ),
            "model_grounded_recoveries": sum(
                bool((m.get("router_telemetry") or {}).get("model_applied"))
                for m in records
            ),
            "successful_turns": sum(m.get("error") is None for m in records),
            "source_backed_turns": sum(
                m.get("error") is None and
                int(m.get("evidence_count", 0) or 0) > 0
                for m in records
            ),
            "median_duration_ms": (
                int(statistics.median(durations)) if durations else None
            ),
            "p95_duration_ms": percentile(durations, 0.95),
            "median_model_ms": (
                int(statistics.median(model_lat)) if model_lat else None
            ),
            "intent_accuracy": None,
        }
    return {
        "session_id": session_id,
        "modes": measured,
        "note": (
            "Intent accuracy requires a labeled gold benchmark; counts and "
            "latency here are observed Chat metrics, not accuracy labels."
        ),
    }


# --- GET /api/chat/history ---

@router.get("/api/chat/history")
def api_chat_history(session_id: str, limit: int = 200) -> dict[str, Any]:
    """Lấy lịch sử cuộc hội thoại (recover khi reload page)."""
    if not session_id:
        raise HTTPException(400, "session_id required")
    msgs = webdb.list_chat_messages(session_id, limit=limit)
    return {"session_id": session_id, "messages": msgs}


@router.get("/api/chat/datasets")
def api_chat_datasets(refresh: bool = False) -> dict[str, Any]:
    """Read-only Fuseki :3030 Dataset picker; names come from the live server."""
    from .fuseki_selection import (
        DEFAULT_DATASET, FUSEKI_URL, list_dataset_descriptions,
    )
    try:
        datasets = list_dataset_descriptions(refresh=refresh)
    except Exception as exc:
        raise HTTPException(503, "Không truy cập được danh sách Dataset của Fuseki :3030.") from exc
    return {
        "endpoint": FUSEKI_URL, "default_dataset": DEFAULT_DATASET,
        "read_only": True, "datasets": datasets,
    }


@router.get("/api/chat/source")
def api_chat_source(dataset: str | None = None,
                    graph: str | None = None) -> dict[str, Any]:
    """Live status of the EXACT user-selected Dataset; never silently switch."""
    from src.ingestion.grade_collections import build_collections
    from src.question_answering.grade_collection_scope import build_v3_graph_index
    from src.kb.publication_guard import PRODUCTION_DATASET
    from .fuseki_selection import (
        DatasetSelectionError, DEFAULT_DATASET, resolve_selection, cached_triple_count,
    )

    # Status polling is a read-only inventory request. Creating the complete QA
    # service rebuilt the multi-book catalogue *twice* per request, which took
    # seconds and could trigger intermittent 503 during concurrent Fuseki work.
    # Validate the exact Dataset and graph once, then derive source readiness
    # directly from the live named-graph set and one local catalogue snapshot.
    try:
        info, selected_graph = resolve_selection(dataset or DEFAULT_DATASET, graph)
    except DatasetSelectionError as exc:
        raise HTTPException(400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(503, detail="Không truy vấn được nguồn Fuseki đã chọn.") from exc

    catalogue = build_collections()
    source_count = 0
    grades = []
    books = []
    backend = "rdf-read-only" if info.ready else "empty-read-only"
    if info.name == PRODUCTION_DATASET:
        local_index = build_v3_graph_index(catalogue)
        live_graphs = set(info.graph_uris)
        available = [g for g in local_index.dataset_graphs if g in live_graphs]
        if selected_graph is None or selected_graph in available:
            if selected_graph:
                available = [selected_graph]
            books = [book for g in available for book in local_index.dataset_books[g]]
            grades = sorted({book.grade for book in books})
            source_count = len(available)
            backend = "v3-read-only" if available else "empty-read-only"
    extension_collections = {
        c["grade"]: c for c in catalogue["collections"]
        if 6 <= c["grade"] <= 12
    }
    grade6 = extension_collections.get(6)
    grade6_state = grade6["status"] if grade6 else "NOT_INGESTED"
    grade_extension_status = {
        str(grade): {
            "status": extension_collections[grade]["status"] if grade in extension_collections
                      else "NOT_INGESTED",
            "uploaded_volumes": [
                child["volume"] for child in extension_collections[grade]["children"]
            ] if grade in extension_collections else [],
            "ready_volumes": sorted({
                book.volume for book in books if book.grade == grade
            }) if backend == "v3-read-only" else [],
        }
        for grade in range(6, 13)
    }
    return {
        "backend": backend,
        "dataset": info.name,
        "graph": selected_graph,
        "series": "GlobalSuccess" if backend == "v3-read-only" else "RDF",
        "available_grades": grades,
        "source_graphs": source_count,
        "graph_count": len(info.graph_uris) if info else source_count,
        "triples": cached_triple_count(info.name),
        "connected": True,
        "read_only": True,
        "ready": bool(info.ready) if info else True,
        "grade_extension_status": grade_extension_status,
        "grade6_source_status": grade6_state,
        "grade6_uploaded_volumes": ([c["volume"] for c in grade6["children"]]
                                   if grade6 else []),
        "grade6_ready_volumes": (
            sorted({b.volume for b in books if b.grade == 6})
            if backend == "v3-read-only" else []
        ),
        "production_modified": False,
    }


class ResetChatSessionIn(BaseModel):
    old_session_id: str = Field(min_length=12, max_length=70, pattern=r"^[A-Za-z0-9-]+$")


@router.post("/api/chat/session/reset")
def api_chat_reset_session(body: ResetChatSessionIn) -> dict[str, Any]:
    """Remove the active session and its saved conversational context.

    Never clear unrelated sessions, uploaded PDFs or RDF/Fuseki datasets.
    """
    sid = uuid.uuid4().hex
    webdb.reset_chat_session(body.old_session_id, sid)
    return {"session_id": sid, "reset": True, "previous_session_deleted": True}


# --- POST /api/chat/session (create new session) ---

@router.post("/api/chat/session")
def api_chat_new_session() -> dict[str, str]:
    sid = uuid.uuid4().hex
    webdb.ensure_chat_session(sid)
    return {"session_id": sid}
