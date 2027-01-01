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
import re
import uuid
from typing import Any

# PYTHONPATH guard
from . import _path  # noqa: F401

from fastapi import APIRouter, HTTPException, Request, Response, Query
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
    from src.llm import cloud_provider
    cloud=cloud_provider.status()
    if cloud["active"]:
        ready=bool(cloud["key_configured"])
        return {"engine":"kb_hybrid_cloud","model_configured":ready,
                "analysis_modes":["kb_only","hybrid_auto","qwen_always"],
                "default_analysis_mode":"hybrid_auto",
                "native_analysis_mode":"shared_hybrid_auto",
                "shared_model_tasks":["meaning","examples","unit","ipa"],
                "native_source_queries":"validated_shared_plan",
                "model_connected":ready,"ollama_running":False,
                "model":cloud["model"],"provider":cloud["provider"],
                "uses_ontology_compiler":ready,"read_only":True,
                "description":("Cloud AI key is configured; live availability is checked when called. "
                               "KB/RAG remains the sole authority for textbook facts.")}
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
        "native_analysis_mode": "shared_hybrid_auto",
        "shared_model_tasks": ["meaning","examples","unit","ipa"],
        "native_source_queries": "validated_shared_plan",
        "model_connected": local_state.get("model_connected"),
        "ollama_running": local_state.get("ollama_running", False),
        "model": local_state.get("model"),
        "provider": local_state.get("provider"),
        "inference_node": local_state.get("inference_node"),
        "uses_ontology_compiler": configured,
        "read_only": True,
        "description": (
            "Ollama sẵn sàng hỗ trợ hiểu câu hỏi (truy vấn có kiểu) và diễn đạt; tri thức vẫn do KB/RAG cung cấp."
            if ready else
            "Mô hình chưa có trong Ollama hoặc Ollama chưa chạy. Hãy chọn model đã cài tại Quản lý AI / LLM; khi chưa có mô hình, Chat dùng KB dự phòng."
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
    original_question: str | None = Field(default=None, min_length=1, max_length=4000)
    session_id: str | None = None
    session_surface: Literal["web","robot"] | None = None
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
    ollama_enabled: StrictBool = False  # optional textbook style/practice generation
    tutor_chat_enabled: StrictBool | None = None  # loopback-only conversational model
    tutor_only: StrictBool = False  # no textbook lookup when a lesson is not selected
    grade_scope: int | None = Field(default=None, ge=1, le=12, strict=True)
    unit_scope: int | None = Field(default=None, ge=1, le=30, strict=True)
    library_source: str | None = Field(default=None,pattern=r"^[a-f0-9]{64}$")


class ChatOut(BaseModel):
    message_id: int | None = None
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
    grade_scope: int | None = None
    unit_scope: int | None = None
    source_mode: str = "legacy"
    kb_enabled: bool = True
    rag_enabled: bool = False
    ollama_enabled: bool = False
    ollama_telemetry: dict[str, Any] = Field(default_factory=dict)
    audio_playback: dict[str, Any] | None = None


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
    from src.kb.publication_guard import PRODUCTION_DATASET
    from .chat_language import language_assist
    from .chat_context_v3 import context_to_metadata
    from .chat_dataset_router import choose_web_qa
    from src.rag.pipeline_adapter import run_rag_from_kb
    from src.question_answering.entity_linker import link_entities

    kb_on = body.kb_enabled is not False
    rag_on = body.rag_enabled is not False
    # Capture the study context before retrieval mutates it.
    if body.unit_scope is not None:
        context.unit = body.unit_scope
    study_grade, study_volume = getattr(context,"grade",None), getattr(context,"volume",None)
    study_unit = getattr(context,"unit",None)
    from src.question_answering.shared_turn_plan_v1 import plan_turn, TurnPlan
    from src.question_answering.source_scoped_learning_v1 import parse_learning, answer_kb, answer_rag, remember
    from src.rag.kb_adapter import KBDataReader
    from .chat_grade_scope import grade_graphs, scoped_question
    allowed = grade_graphs(body.grade_scope, chosen_graph) if body.grade_scope is not None else None
    original_scoped = scoped_question(body.question,body.grade_scope) if body.grade_scope is not None else body.question
    # A user can mention an exact source-verified Unit heading instead of
    # numeric Unit/grade: e.g. a title followed by a natural teaching question.
    # Resolve the title from physical PDF headings, not any hardcoded list or
    # an LLM guess. The canonical Unit scope serves KB AND RAG consistently.
    from src.question_answering.source_named_unit_study_v1 import resolve_named_unit_study
    named_unit = resolve_named_unit_study(
        body.question, grade_scope=body.grade_scope,
        context_grade=context.grade, selected_graph=chosen_graph,
    )
    if named_unit is not None:
        original_scoped = named_unit.canonical_question
    from src.question_answering.curriculum_sections_v1 import parse_section
    from src.question_answering.source_unit_study_summary_v2 import parse_study_intent
    from src.question_answering.source_grade_study_summary_v1 import parse_grade_study_intent
    full_study_question=(
        parse_study_intent(original_scoped) is not None
        or parse_grade_study_intent(original_scoped) is not None
    )
    # A multi-facet lesson overview is NOT a request for just its last
    # mentioned "Project", "Grammar", or "Culture" section. Preserve
    # the ENTIRE question for both KB and RAG.
    from src.question_answering.source_unit_full_dossier_v1 import is_full_dossier
    full_dossier=is_full_dossier(original_scoped)
    curriculum = None if full_study_question else parse_section(original_scoped)
    from src.question_answering.coursework_rag_v1 import coursework_request
    coursework_intent=None if full_study_question or curriculum is not None else coursework_request(original_scoped)
    learning = None if full_study_question or curriculum is not None else parse_learning(original_scoped, context)
    from src.question_answering.lexical_intent_v3 import (
        parse_lexical_question, parse_reverse_lexical_question,
    )
    lexical_intents = {"GET_WORD_ENTRY", "GET_WORD_MEANING", "GET_WORD_PRONUNCIATION"}
    explicit_word = (None if parse_reverse_lexical_question(original_scoped) is not None
                     else parse_lexical_question(original_scoped))
    if named_unit is not None:
        # The title already resolved to this exact registered Unit. Prevent a
        # second optional LLM paraphrase from dropping or changing its scope.
        retrieval_question = named_unit.canonical_question
        turn = TurnPlan(retrieval_question, "source_verified_unit_title",
                        reason="exact_pdf_heading", grade=named_unit.grade,
                        volume=named_unit.volume, unit=named_unit.unit)
    elif full_study_question:
        retrieval_question=original_scoped
        turn=TurnPlan(retrieval_question,"typed_full_study",reason="whole_source_scope")
    elif curriculum is not None:
        retrieval_question = original_scoped
        scope = link_entities(original_scoped)
        turn = TurnPlan(retrieval_question,"typed_curriculum_section",reason="source_heading_regions",
                        grade=scope.grades[0] if len(scope.grades)==1 else None,
                        volume=scope.volumes[0] if len(scope.volumes)==1 else None,
                        unit=scope.units[0] if len(scope.units)==1 else None,quantity=scope.requested_count)
    elif coursework_intent is not None:
        retrieval_question=original_scoped
        turn=TurnPlan(retrieval_question,"typed_coursework",reason="physical_exercise_scope")
    elif learning is not None:
        retrieval_question = original_scoped
        turn = TurnPlan(retrieval_question,"typed_scoped_learning",reason=learning.kind,
                        grade=learning.grade,volume=learning.volume,unit=learning.unit,quantity=learning.count)
    elif explicit_word is not None and explicit_word.intent in lexical_intents:
        # A current headword is authoritative over both an old context and
        # model paraphrases. Keep untouched wording for all source guards.
        retrieval_question = original_scoped
        turn = TurnPlan(retrieval_question, "typed_lexical_target",
                        reason="explicit_headword_in_current_question")
    else:
        turn = plan_turn(body.question, context,
                         enabled=bool(body.ollama_enabled and (kb_on or rag_on)))
        retrieval_question = turn.query
        if allowed is not None:
            try:
                retrieval_question = scoped_question(retrieval_question, body.grade_scope)
            except ValueError:
                retrieval_question = original_scoped

    named_lexical = (None if full_study_question or parse_reverse_lexical_question(retrieval_question) is not None
                     else parse_lexical_question(retrieval_question))
    locked_word = None
    if named_lexical is not None and named_lexical.intent in lexical_intents:
        from src.question_answering.source_scoped_learning_v1 import LearningRequest
        word_entities = link_entities(retrieval_question)
        word_grade=body.grade_scope if body.grade_scope is not None else (
            word_entities.grades[0] if len(word_entities.grades)==1 else None)
        word_unit=body.unit_scope if body.unit_scope is not None else (
            word_entities.units[0] if len(word_entities.units)==1 else None)
        # An explicitly named Grade/Unit is just as binding for the current
        # lexical request as a UI-locked Unit, without changing the learner's
        # selected scope. Do not inherit the previous volume for a new Unit.
        if (word_grade is not None and word_unit is not None
                and len(word_entities.volumes) <= 1
                and set(word_entities.units) <= {word_unit}
                and set(word_entities.grades) <= {word_grade}):
            volume=word_entities.volumes[0] if word_entities.volumes else (
                study_volume if body.unit_scope is not None else None)
            locked_word = LearningRequest(
                "vocab", word_grade, volume, word_unit,
                meaning=True, ipa=True, term=named_lexical.term,
            )

    # Canonicalize only the lookup sent to the already source-pinned lexical
    # adapter. Vietnamese phrasing variants must not change which verified
    # textbook meaning/IPA fields can be recovered. Preserve the original
    # user question, intent, session and provenance elsewhere.
    lexical_lookup_question = (
        f"Từ {named_lexical.term} có nghĩa là gì và phát âm thế nào?"
        if locked_word is not None and named_lexical is not None
        else retrieval_question
    )
    def lexical_wordlist_text(word, rendered):
        # Keep all source/caution text from the Wordlist renderer and expose
        # the existing lexical headword heading used by Robot speech preview.
        _, _, details = rendered.partition("\n")
        return f"**Từ “{word}”**\n\n{details.lstrip()}"

    kb_assertion_report = None

    def kb_fetch():
        nonlocal kb_assertion_report
        graphs = [_TONGHOP_GRAPH, *webdb.list_upload_graph_uris()]
        selection = (
            choose_web_qa(context, dataset=dataset_name, graph=chosen_graph)
            if body.dataset is not None or chosen_graph
            else create_web_qa(context, legacy_graphs=graphs)
        )
        qa = selection.service
        # The shared pre-retrieval plan already used the optional model.
        # Do not run a second, independent ontology planner in this branch.
        # Existing deterministic typed SPARQL and source evidence gates remain.
        qa.analysis_mode = "kb_only"
        qa.qwen3_enabled = False
        # The user's independent Ollama switch controls ONLY optional
        # Vietnamese vocabulary/sentence annotations on verified Unit
        # SourceBlocks. It cannot select sources or change KB assertions.
        qa.unit_language_enabled = bool(body.ollama_enabled)
        if allowed is not None:
            from .chat_grade_scope import restrict_kb
            restrict_kb(qa, allowed)
        from copy import deepcopy
        before_context = deepcopy(context)
        # The curated 12-tense reference is stored in Fuseki, independently
        # of the RAG retriever. KB-only must be able to read it without
        # silently enabling the RAG switch or citing a textbook SourceBlock.
        from src.question_answering.tense_formula_qa_v1 import (
            requested_tense_slugs, render_curated_tense_answer,
        )
        from src.question_answering.service import QAResult
        curated_slugs = requested_tense_slugs(
            retrieval_question, grade=body.grade_scope,
            unit_number=body.unit_scope, selected_graph=chosen_graph,
        ) if learning is None and curriculum is None and not full_study_question else None
        curated_answer = (
            render_curated_tense_answer(retrieval_question, client=qa.fuseki)
            if curated_slugs is not None else None
        )
        if curated_answer is not None:
            result = QAResult(
                question=retrieval_question, intent="CURATED_TENSE_FORMULAS",
                entities=link_entities(retrieval_question), planned=None,
                sparql_query=None, rows=[], answer_text=curated_answer,
                error=None, graphs=[], context=context,
                source_coverage={
                    "source": "fuseki_curated_grammar_tenses_v1",
                    "textbook_verified": False,
                    "curated_tense_count": len(curated_slugs),
                },
            )
        else:
            exact = None
            if locked_word is not None:
                from dataclasses import replace
                from src.question_answering.intent_classifier import IntentDecision

                # Verify the same PDF anchors through RDF with the existing
                # typed Wordlist path. Only a single proven book/word can
                # displace the general lexical lookup; no cross-Unit overlay.
                previous = deepcopy(context)
                candidate = answer_kb(qa, lexical_lookup_question, locked_word, KBDataReader())
                context.__dict__.update(previous.__dict__)
                if (not candidate.error and len(candidate.rows) == 1
                        and (candidate.rows[0].get("meaning")
                             or candidate.rows[0].get("pronunciation"))):
                    row = candidate.rows[0]
                    context.lexical_term = row["word"]
                    context.lexical_grade = int(row["grade"])
                    context.lexical_volume = int(row["volume"])
                    context.lexical_pending_spelling = []
                    exact = replace(
                        candidate,
                        intent=IntentDecision(named_lexical.intent, .99, "exact scoped lexical Wordlist"),
                        answer_text=lexical_wordlist_text(row["word"], candidate.answer_text),
                    )
                elif body.unit_scope is None:
                    # The user explicitly named a Unit. Never fall through to
                    # a generic word/block inference that may cite the wrong
                    # lesson or a physical membership block as the gloss.
                    exact=replace(candidate, rows=[], graphs=[],
                        intent=IntentDecision(named_lexical.intent,.99,"exact scoped lexical Wordlist"),
                        answer_text=candidate.answer_text if candidate.error else
                            "Chưa xác minh được một mục từ duy nhất trong Unit đã yêu cầu.",
                        error=candidate.error or "scoped_learning_no_evidence")
            result = exact if exact is not None else (
                answer_kb(qa, retrieval_question, learning, KBDataReader())
                if learning is not None else qa.ask(retrieval_question)
            )
        if allowed is not None:
            from .chat_grade_scope import verified_result
            safe_empty = (not result.rows and result.error=="scoped_learning_no_evidence"
                          and all(g in allowed for g in result.graphs))
            if not safe_empty and not verified_result(result.rows, result.graphs, body.grade_scope, allowed):
                from dataclasses import replace
                # Do not persist referents from an unverified answer.
                context.__dict__.update(before_context.__dict__)
                no_examples = (result.error=="usage_examples_not_found" and not result.rows
                               and all(g in allowed for g in result.graphs))
                result = replace(result, rows=[], graphs=[], sparql_query=None,
                    raw_bindings=None, source_queries=[], source_coverage={},
                    answer_text=f"Chưa xác minh được nội dung trong lớp {body.grade_scope} đang chọn.",
                    error="usage_examples_not_found" if no_examples else "grade_scope_no_verified_result")
        # Check the physical source identity BEFORE composition, citation
        # building, and any persistent conversation anchors. Do not just
        # report an invalid citation as telemetry after presenting the claim.
        if dataset_name == PRODUCTION_DATASET:
            from .chat_verified_data_v1 import guard_kb_result
            result, kb_assertion_report = guard_kb_result(
                result, context=context, previous_context=before_context,
            )
        return result, selection, qa

    from src.question_answering.multigrade_vocab_bundle_v1 import (
        parse_multigrade_vocab_request, answer_compact_grade_examples_rag,
    )
    compact_vocab = parse_multigrade_vocab_request(retrieval_question) if (
        learning is None and curriculum is None and not full_study_question and body.unit_scope is None and locked_word is None
    ) else None
    if compact_vocab is not None and (not compact_vocab.compact_examples
            or (body.grade_scope is not None and compact_vocab.grades!=(body.grade_scope,))):
        compact_vocab=None

    def rag_fetch():
        # The ONLY RAG implementation in source reads KB Dataset JSON.
        reader = None
        if allowed is not None:
            from .chat_grade_scope import grade_reader
            reader = grade_reader(body.grade_scope, allowed)
        # An exact word in a named Unit must get the identical source-bound
        # meaning/IPA in KB-only, RAG-only and mixed modes. A generic lesson
        # renderer must not shadow the lexical route or insert raw OCR IPA.
        lexical_rag=None
        if locked_word is not None:
            from dataclasses import replace
            exact = answer_rag(lexical_lookup_question, locked_word,
                               reader or KBDataReader(), chosen_graph,
                               primary_wordlist_only=body.unit_scope is not None)
            word_rows = [s["unit_vocab_row"] for s in exact.sources
                         if isinstance(s.get("unit_vocab_row"), dict)]
            lexical_rag = replace(exact, intent=named_lexical.intent)
            if exact.status == "answered" and len(word_rows) == 1:
                lexical_rag = replace(lexical_rag, answer=lexical_wordlist_text(
                    word_rows[0]["word"], exact.answer,
                ))
        elif (body.unit_scope is None and named_lexical is not None
              and named_lexical.intent in lexical_intents):
            ent=link_entities(retrieval_question)
            if len(ent.units)==1 and (len(ent.grades)==1 or body.grade_scope):
                from src.rag.exact_unit_word import exact_unit_word_rag
                lexical_rag=exact_unit_word_rag(
                    retrieval_question,named_lexical.term,named_lexical.intent,
                    grade=ent.grades[0] if len(ent.grades)==1 else body.grade_scope,
                    volume=ent.volumes[0] if len(ent.volumes)==1 else None,
                    unit=ent.units[0],reader=reader or KBDataReader(),
                    selected_graph=chosen_graph)
        if full_dossier:
            from src.question_answering.source_unit_full_dossier_v1 import answer_full_dossier_rag
            result=answer_full_dossier_rag(retrieval_question,reader or KBDataReader(),chosen_graph,study_grade=study_grade,study_volume=study_volume,study_unit=study_unit)
        elif (body.unit_scope is not None and learning is not None
                and learning.kind == "vocab" and learning.unit == body.unit_scope):
            # The typed Wordlist reader already binds the requested Unit and
            # physical citations. Do not fall back to the older raw glossary
            # adapter, whose lexical metadata is not a physical citation.
            result = answer_rag(
                retrieval_question,learning,reader or KBDataReader(),chosen_graph,
                primary_wordlist_only=True,
            )
        elif lexical_rag is not None:
            result = lexical_rag
        elif compact_vocab is not None:
            result = answer_compact_grade_examples_rag(
                retrieval_question, compact_vocab, reader or KBDataReader(), context, chosen_graph,
            )
        elif curriculum is not None:
            from src.question_answering.curriculum_answer_v1 import answer_section_rag
            result = answer_section_rag(retrieval_question,curriculum,reader or KBDataReader(),chosen_graph,
                study_grade=study_grade,study_volume=study_volume,study_unit=study_unit)
        elif coursework_intent is not None:
            from src.question_answering.coursework_rag_v1 import answer_coursework_rag
            result=answer_coursework_rag(retrieval_question,reader or KBDataReader(),chosen_graph,study_grade=study_grade,study_volume=study_volume,study_unit=study_unit)
        elif body.unit_scope is not None:
            from .chat_locked_sentence_patterns import locked_sentence_patterns
            pattern_entities = link_entities(retrieval_question)
            result = locked_sentence_patterns(
                retrieval_question, reader=reader or KBDataReader(),
                grade=body.grade_scope, unit=body.unit_scope,
                volume=pattern_entities.volumes[0] if len(pattern_entities.volumes) == 1 else None,
                graph=chosen_graph,
            )
            if result is None:
                # Other Unit-scoped requests keep the actual scoped RAG filter.
                result = run_rag_from_kb(
                    retrieval_question, selected_graph=chosen_graph, top_k=5,
                    grade=body.grade_scope, unit_number=body.unit_scope,
                    reader=reader, generation_mode="deterministic",
                )
        else:
            result = (answer_rag(retrieval_question,learning,reader or KBDataReader(),chosen_graph)
                  if learning is not None else run_rag_from_kb(
            retrieval_question, selected_graph=chosen_graph, top_k=5,
            grade=body.grade_scope, reader=reader, generation_mode="deterministic",
        ))
        if result is not None and result.status=="answered" and not full_dossier:
            from src.rag.full_unit_wordlist import augment_full_unit_wordlist
            scopes=link_entities(retrieval_question)
            level=(scopes.grades[0] if len(scopes.grades)==1 else body.grade_scope)
            vol=scopes.volumes[0] if len(scopes.volumes)==1 else None
            result=augment_full_unit_wordlist(
                retrieval_question,result,reader=reader or KBDataReader(),
                grade=level,volume=vol)
        if body.unit_scope is not None:
            from .chat_unit_scope import guard_rag_result
            result = guard_rag_result(result, grade=body.grade_scope,
                                      unit=body.unit_scope)
        if allowed is not None:
            from .chat_grade_scope import verified_result
            safe_empty = (learning is not None and not result.sources and result.status=="insufficient_evidence")
            if not safe_empty and not verified_result(result.sources, [], body.grade_scope, allowed):
                from dataclasses import replace
                result = replace(result, sources=[], retrieved_chunks=[], answer=f"Chưa tìm thấy bằng chứng trong lớp {body.grade_scope}.",
                    speech_text="", status="insufficient_evidence",
                    retrieval_trace={"route":"grade_scope_guard"}, lexical_coverage={})
        return result

    outcome = run_sources(
        retrieval_question, kb_enabled=kb_on, rag_enabled=rag_on,
        kb_fetch=kb_fetch, rag_fetch=rag_fetch,
        kb_evidence_builder=lambda kb: _build_evidence(
            _intent_to_str(kb.intent), kb.rows
        ),
    )
    if body.unit_scope is not None:
        from .chat_unit_scope import valid_composed_evidence
        if not valid_composed_evidence(
            outcome.evidence, outcome.answer_text,
            grade=body.grade_scope, unit=body.unit_scope,
        ):
            notice = (
                f"Chưa tìm được bằng chứng đủ tin cậy trong lớp {body.grade_scope}, "
                f"Unit {body.unit_scope}. Em hãy hỏi nội dung khác trong bài "
                "hoặc nhờ giáo viên kiểm tra nguồn tài liệu."
            )
            meta = {
                "intent": "UNIT_SCOPE_NO_VERIFIED_RESULT",
                "error": "unit_scope_no_verified_result",
                "grade_scope": body.grade_scope,
                "unit_scope": body.unit_scope,
                "source_mode": outcome.source_mode,
                "kb_enabled": kb_on, "rag_enabled": rag_on,
                "evidence": [],
                "rag_telemetry": {"status": outcome.status["rag"].get("status"),
                                   "scope_validation": "fail_closed"},
                "kb_telemetry": {"status": outcome.status["kb"].get("status")},
            }
            message_id = webdb.append_chat_message(
                sid, role="assistant", content=notice, meta=meta,
            )
            return ChatOut(
                message_id=message_id, session_id=sid,
                answer_text=notice, intent=meta["intent"],
                entities={}, sparql_query=None, rows=[], evidence=[],
                error=meta["error"], route="unit_source_guard",
                duration_ms=int((time.monotonic()-started)*1000),
                qa_backend="unit_source_guard", dataset=dataset_name,
                graph=chosen_graph, grade_scope=body.grade_scope,
                unit_scope=body.unit_scope, source_mode=outcome.source_mode,
                kb_enabled=kb_on, rag_enabled=rag_on, ollama_enabled=False,
                rag_telemetry=meta["rag_telemetry"],
                kb_telemetry=meta["kb_telemetry"],
            )
    if named_unit is not None and outcome.evidence:
        context.grade = named_unit.grade
        context.volume = named_unit.volume
        context.unit = named_unit.unit
    elif named_unit is None and parse_grade_study_intent(original_scoped) is not None:
        confirmed = parse_grade_study_intent(original_scoped)
        if outcome.evidence and (
            (outcome.kb is not None and not outcome.kb.error)
            or (outcome.rag is not None and outcome.rag.status == "answered")
        ):
            context.grade = confirmed.grade
            context.volume = confirmed.volume
            context.unit = None
    if learning is not None and learning.kind=="vocab" and (outcome.kb is None or outcome.kb_error):
        recovered = [
            e["raw"] for e in outcome.evidence
            if e.get("predicate") == "vocabulary"
            and e.get("raw", {}).get("source") == "rag_kb_source"
        ] or [
            e["raw"]["unit_vocab_row"] for e in outcome.evidence
            if isinstance(e.get("raw", {}).get("unit_vocab_row"), dict)
        ]
        if recovered:remember(context,recovered,learning)
    from .chat_language import practice_request, complete_sentence_practice
    from src.question_answering.source_sentence_batch_v3 import explicitly_creative
    practice = (practice_request(retrieval_question, context)
                if learning is None and explicitly_creative(body.question) else None)
    if practice is not None:
        from src.question_answering.entity_linker import link_entities
        requested_grades = link_entities(retrieval_question).grades
        level = requested_grades[0] if len(requested_grades)==1 else study_grade
        requested_volumes = link_entities(retrieval_question).volumes
        volume_hint = requested_volumes[0] if len(requested_volumes)==1 else study_volume if level==study_grade else None
        answer, lang = complete_sentence_practice(outcome, practice,
            enabled=body.ollama_enabled, grade=level, volume=volume_hint,
            unit=study_unit if level==study_grade and volume_hint==study_volume else None,
            selected_graph=chosen_graph)
    else:
        answer, lang = language_assist(
            outcome.answer_text, question=body.question,
            source_mode=outcome.source_mode, enabled=body.ollama_enabled,
            has_evidence=bool(outcome.evidence),
        )
    kb = outcome.kb
    rag = outcome.rag
    qwen_called = bool(turn.called or lang["called"] or getattr(outcome.kb_service, "qwen3_called", False))
    qwen_used = bool((turn.called and turn.used) or lang["used"] or getattr(outcome.kb_service, "qwen3_used", False))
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
    scope_grade = body.grade_scope or _single_number(entities.get("grades"))
    scope_was_inferred_from_source = False
    # A user can name the EXACT printed Unit but omit the grade number
    # ("Unit 3 – Music lớp dạy học..."). The source answer has already
    # resolved a single trusted book. Do not claim "all grades" when the
    # returned verified SourceBlock evidence belongs to only that book.
    # Inference is deliberately disabled for comparisons and other
    # questions without a single Unit-study scope.
    if scope_grade is None and parse_study_intent(original_scoped) is not None:
        if kb is not None and not kb.error and rows:
            source_rows = rows
        elif (rag is not None and rag.status=="answered"
              and outcome.evidence):
            source_rows = [
                e.get("raw") or {} for e in outcome.evidence
                if (e.get("raw") or {}).get("source")=="rag_kb_source"
            ]
        else:
            source_rows = []
        verified_grades = {
            int(row["grade"]) for row in source_rows
            if str(row.get("grade") or "").isdigit()
            and (row.get("graph") or row.get("source_graph"))
        }
        if (len(verified_grades)==1
                and len(verified_grades)==len({
                    int(row["grade"]) for row in source_rows
                    if str(row.get("grade") or "").isdigit()
                })):
            scope_grade=next(iter(verified_grades))
            scope_was_inferred_from_source=True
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
        kb_assertion_report if kb_assertion_report is not None else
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
    # An explicitly creative practice response is not a factual KB success.
    # Keep original retrieval status in kb_telemetry; clear only the UI error
    # when a complete practice response was actually produced.
    if (lang.get("role")=="sentence_practice" and lang.get("generated_count",0)>0
            and lang.get("source_count",0)+lang.get("generated_count",0)==lang.get("requested")):
        if error in (None,"usage_examples_not_found"):
            error=None
    # The published answer may come from a verified, typed curated grammar
    # source rather than the KB branch whose classifier failed. Only promote
    # that tightly scoped source contract, never generic RAG prose.
    published_source = None
    if not unsupported_single_volume:
        from .chat_published_contract_v1 import published_qa_contract
        intent, error, published_source = published_qa_contract(
            outcome, kb_intent=intent, kb_error=error,
        )
    route = outcome.source_mode
    duration = int((time.monotonic() - started) * 1000)
    qa_backend = (outcome.kb_selection.backend
                  if outcome.kb_selection is not None else "not_called")
    router_telemetry = dict(getattr(outcome.kb_service, "hybrid_router", {}) or {}
                            if outcome.kb_service is not None else {})
    router_telemetry["shared_turn_plan"] = turn.trace()
    router_telemetry["kb_query"] = retrieval_question if kb_on else None
    router_telemetry["rag_query"] = retrieval_question if rag_on else None
    # RAG-only can also retain a single verified named example referent.
    # Never persist generated sentences or model-proposed terms without evidence.
    from src.question_answering.source_sentence_batch_v3 import parse_sentence_request
    named = parse_sentence_request(retrieval_question, context)
    if named is not None and named.mode=="named":
        grounded=[e.get("raw") or {} for e in outcome.evidence
                  if (e.get("raw") or {}).get("word")==named.target_word
                  and ((e.get("raw") or {}).get("evidence_role")=="exact_named_sentence"
                       or ((e.get("raw") or {}).get("kind")=="usage_example"
                           and (e.get("raw") or {}).get("graph") and (e.get("raw") or {}).get("block")))]
        if grounded:
            context.lexical_term=named.target_word
            context.lexical_grade=turn.grade
            context.lexical_volume=turn.volume
            context.lexical_batch=[]
    if not kb_on and not error and named_lexical is not None and named_lexical.intent in lexical_intents:
        from .chat_dialogue_followups_v1 import verified_rag_word
        checked=[verified_rag_word(item.get("raw"),selected_graph=chosen_graph,
                                   grade_scope=body.grade_scope,unit_scope=body.unit_scope)
                 for item in outcome.evidence]
        refs={(r["word"],int(r["grade"]),int(r["volume"]),int(r["unit_number"]))
              for r in checked if r and r.get("unit_number") and
              r["word"].casefold()==named_lexical.term.casefold()}
        if len(refs)==1:
            term,g,v,u=next(iter(refs))
            context.lexical_term,context.lexical_grade,context.lexical_volume=term,g,v
            context.grade,context.volume,context.unit=g,v,u
            context.lexical_batch=[]
    rag_state = {
        **outcome.status["rag"],
        "composition": outcome.status.get("composition", {}),
        "pipeline": "rag_kb_native" if rag_on else "disabled",
        "source": "physical_kb_dataset" if rag_on else "disabled",
    }
    meta = {
        "intent": intent, "qa_backend": qa_backend,
        "dataset": dataset_name, "graph": chosen_graph, "grade_scope": body.grade_scope,
        "unit_scope": body.unit_scope,
        "graphs": graphs, "evidence": outcome.evidence,
        "entities": entities, "sparql_query": query,
        "row_count": len(rows), "evidence_count": len(outcome.evidence),
        "route": route, "duration_ms": duration, "error": error,
        "qwen3_enabled": body.ollama_enabled,
        "qwen3_called": qwen_called, "qwen3_used": qwen_used,
        "analysis_mode": "shared_hybrid_auto" if body.ollama_enabled else "source_controlled",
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
    # The source selection may be 'all grades', while the user's actual
    # question restricts evidence to ONE grade. Display the effective
    # resolved scope, not only the optional UI filter.
    scope_label = (f"Lớp {body.grade_scope}" if body.grade_scope is not None
                   else f"Lớp {scope_grade} (đối chiếu tên Unit trong sách)"
                   if scope_was_inferred_from_source
                   else f"Lớp {scope_grade} (theo câu hỏi)" if scope_grade
                   else "Tất cả các lớp (1–12)")
    answer = f"**Phạm vi tra cứu:** {scope_label}\n\n{answer}"
    message_id=webdb.append_chat_message(sid, role="assistant", content=answer, meta=meta)
    return ChatOut(
        message_id=message_id,
        session_id=sid, answer_text=answer,
        intent=intent, entities=entities, sparql_query=query,
        rows=rows, evidence=outcome.evidence, error=error,
        route=route, duration_ms=duration, graphs=graphs,
        qa_backend=qa_backend, dataset=dataset_name, graph=chosen_graph,
        qwen3_enabled=body.ollama_enabled,
        qwen3_called=qwen_called, qwen3_used=qwen_used,
        analysis_mode="shared_hybrid_auto" if body.ollama_enabled else "source_controlled",
        router_telemetry=router_telemetry, rag_telemetry=rag_state,
        kb_telemetry=outcome.status["kb"], coverage=source_scope,
        source_mode=outcome.source_mode, grade_scope=body.grade_scope,
        unit_scope=body.unit_scope,
        kb_enabled=kb_on, rag_enabled=rag_on,
        ollama_enabled=body.ollama_enabled, ollama_telemetry=lang,
    )



def _replay_library_answer(body: ChatIn, *, sid: str, source: str,
                           kb: bool, rag: bool, mode: str, release_id: str) -> ChatOut:
    """Replay the last answer only in the same active Library release and mode."""
    previous = next(
        (msg for msg in reversed(webdb.list_recent_chat_messages(sid, limit=16))
         if msg.get("role") == "assistant"),
        {},
    )
    meta = previous.get("meta") or {}
    coverage = meta.get("coverage") or {}
    evidence = meta.get("evidence")
    content = previous.get("content")
    grounded = (
        meta.get("dataset") == source
        and meta.get("source_mode") == mode
        and coverage.get("source_sha256") == body.library_source
        and coverage.get("release_id") == release_id
        and not meta.get("error")
        and isinstance(evidence, list) and bool(evidence)
        and isinstance(content, str) and 0 < len(content) <= 60000
        and all(isinstance(item, dict)
                and isinstance(item.get("raw"), dict)
                and item["raw"].get("source_sha256") == body.library_source
                and item["raw"].get("release_id") == release_id
                for item in evidence)
    )
    response = ChatOut(
        session_id=sid,
        answer_text=(content if grounded else
                     "Chưa có câu trả lời có nguồn để nhắc lại trong phiên, sách và chế độ đang chọn."),
        intent="LIBRARY_RETRIEVAL" if grounded else "CLARIFICATION_NEEDED",
        entities={}, sparql_query=None, rows=[], evidence=evidence if grounded else [],
        route="isolated_library_replay" if grounded else "replay_without_verified_answer",
        duration_ms=0, qa_backend="local_rdf_library",
        dataset=source, graph=None, source_mode=mode,
        kb_enabled=kb, rag_enabled=rag, qwen3_enabled=False, ollama_enabled=False,
        coverage=coverage if grounded else {},
    )
    webdb.ensure_chat_session(sid)
    webdb.append_chat_message(sid, role="user", content=body.original_question if body.original_question is not None else body.question)
    replay_meta = response.model_dump(exclude={"answer_text", "rows", "session_id"})
    replay_meta["row_count"] = meta.get("row_count", 0) if grounded else 0
    replay_meta["replay_of_message_id"] = previous.get("id") if grounded else None
    response.message_id = webdb.append_chat_message(
        sid, role="assistant", content=response.answer_text, meta=replay_meta,
    )
    return response


def _api_library_chat(body: ChatIn) -> ChatOut:
    from src.ontology.learning_library_v1 import active_release_id, ask
    from .chat_dialogue_followups_v1 import is_replay_request
    if body.grade_scope is not None or body.graph is not None:
        raise HTTPException(400,"Kho sách mở rộng có phạm vi riêng; không dùng lớp hoặc graph Global Success.")
    kb=body.kb_enabled is not False
    rag=body.rag_enabled is not False
    started=time.monotonic()
    sid=body.session_id or uuid.uuid4().hex
    source="library:"+body.library_source
    mode="kb_rag" if kb and rag else "kb_only" if kb else "rag_only"
    try:
        if not kb and not rag:
            raise ValueError("Bật ít nhất KB hoặc RAG.")
        if is_replay_request(body.question):
            release_id = active_release_id(body.library_source)
            return _replay_library_answer(
                body, sid=sid, source=source, kb=kb, rag=rag, mode=mode,
                release_id=release_id,
            )
        result=ask(body.library_source,body.question,kb=kb,rag=rag)
    except (OSError,ValueError,KeyError,TypeError,RuntimeError) as exc:
        raise HTTPException(409,str(exc)[:500]) from exc
    rows=result["rows"]
    # Escape Markdown from source; this route returns extracts, not generated answers.
    def literal(s):
        return str(s).replace("&","&amp;").replace("<","&lt;").replace(">","&gt;").replace("!","\\!").replace("[","\\[").replace("]","\\]").replace("*","\\*").replace(chr(96),"\\"+chr(96))
    lines=["**Phạm vi tra cứu:** "+literal(result["domain_name"])+" — "+literal(result["filename"]),
           f"Trang đã nạp: {len(result['processed_pages'])}/{result['total_pages']}.",
           "Trích đoạn phù hợp từ sách (chưa khẳng định là đáp án suy luận đầy đủ):" if rows else "Chưa tìm được trích đoạn đủ phù hợp trong sách đã chọn."]
    evidence=[]
    for i,r in enumerate(rows,1):
        lines.append(f"{i}. {literal(r['text'])}\n   Nguồn: trang PDF {r['page']}; block {r['block']}."+(" OCR cần kiểm tra." if r["needs_review"] else ""))
        evidence.append({"subject":r["block"],"predicate":"sourceText","object":r["text"],"source":"KB + RAG" if r["kb_match"] and r["rag_match"] else "KB" if r["kb_match"] else "RAG","raw":r})
    ans=ChatOut(session_id=sid,answer_text="\n\n".join(lines),intent="LIBRARY_RETRIEVAL",
                entities={},sparql_query=result["sparql_query"],rows=rows,evidence=evidence,
                error=None if rows else "insufficient_evidence",route="isolated_library",
                duration_ms=int((time.monotonic()-started)*1000),qa_backend="local_rdf_library",
                dataset=source,graph=None,source_mode=mode,kb_enabled=kb,rag_enabled=rag,
                qwen3_enabled=False,ollama_enabled=False,
                kb_telemetry={"status":"answered" if kb and result["kb_count"] else "insufficient_evidence" if kb else "disabled","matched":result["kb_count"]},
                rag_telemetry={"status":"answered" if rag and result["rag_count"] else "insufficient_evidence" if rag else "disabled","matched":result["rag_count"]},
                coverage={"source_sha256":body.library_source,"release_id":result["release_id"],"processed_pages":result["processed_pages"],"total_pages":result["total_pages"]})
    webdb.ensure_chat_session(sid)
    webdb.append_chat_message(sid,role="user",content=body.original_question if body.original_question is not None else body.question)
    meta=ans.model_dump(exclude={"answer_text","rows","session_id"})
    meta["row_count"]=len(rows)
    ans.message_id=webdb.append_chat_message(sid,role="assistant",content=ans.answer_text,meta=meta)
    return ans


def _try_tutor_chat(body: ChatIn) -> ChatOut | None:
    """Keep conversational tutoring out of Fuseki, RAG and source citations."""
    from src.kb.publication_guard import PRODUCTION_DATASET
    from . import chat_tutor_conversation_v1 as tutor
    from . import chat_practice_state_v1 as drill
    from .chat_context_v3 import restore_chat_context, context_to_metadata, scoped_chat_history
    if body.library_source is not None or body.dataset not in (None, PRODUCTION_DATASET):
        return None
    # A composed source explanation with a final cloze must reach the
    # verified grammar route, not be consumed as a standalone practice turn.
    from src.question_answering.source_grammar_focus_v1 import concept, requested_facets
    if requested_facets(body.question)["cloze"] and concept(body.question):
        return None
    sid = body.session_id or uuid.uuid4().hex
    native = (body.grade_scope is not None or body.unit_scope is not None
              or body.kb_enabled is not None or body.rag_enabled is not None)
    kb, rag = body.kb_enabled is not False, body.rag_enabled is not False
    mode = ("kb_rag" if kb and rag else "kb_only" if kb else "rag_only" if rag else "off") if native else "legacy"
    earlier = scoped_chat_history(
        webdb.list_recent_chat_messages(sid, limit=128), dataset=PRODUCTION_DATASET, graph=body.graph,
        source_mode=mode, default_dataset=PRODUCTION_DATASET,
        grade_scope=body.grade_scope, unit_scope=body.unit_scope,
    ) if body.session_id else []
    pending=drill._last_state(earlier)
    # A verified source-derived exercise is deterministic and already saved;
    # answering it must not depend on the optional Ollama/tutor switch.
    verified_practice=bool(pending and pending.get("kind")=="grammar_cloze"
                           and pending.get("status") in {"awaiting","answered"})
    if not (verified_practice or tutor.intent(body.question, practice_active=True)
            or tutor.open_dialogue_candidate(body.question, contextual=True)
            or tutor.activity_request(body.question) or drill.practice_request(body.question)
            or (body.session_id and len(body.question) <= 1200
                and (body.tutor_chat_enabled if body.tutor_chat_enabled is not None else body.ollama_enabled))):
        return None
    practice, prior_tutor = tutor.memory(earlier)
    kind = tutor.intent(body.question, practice_active=practice)
    # For explicit personal recall only, restore the latest learner-authored
    # facts across intervening source turns in this same scoped session.
    if body.session_id and tutor.recall_requested(body.question):
        personal_earlier=scoped_chat_history(
            webdb.list_personal_recall_messages(sid), dataset=PRODUCTION_DATASET, graph=body.graph,
            source_mode=mode,default_dataset=PRODUCTION_DATASET,
            grade_scope=body.grade_scope,unit_scope=body.unit_scope,
        )
    else:
        personal_earlier=earlier
    personal=tutor.personal_recall_history(personal_earlier)
    recall=tutor.recall_response(body.question,personal)
    if recall is not None:
        kind="social"
        prior_tutor=personal
        practice=False
    enabled = body.ollama_enabled if body.tutor_chat_enabled is None else body.tutor_chat_enabled
    started = time.monotonic()
    activity = tutor.activity_request(body.question, prior_tutor) if enabled and kind != "close" else None
    # A new explicit conversational activity is not an answer to an older
    # cloze. Explicit source-derived quiz requests still use the drill route.
    explicit_activity = tutor.activity_request(body.question) if activity else None
    supersedes_drill = bool(explicit_activity and not drill.practice_request(body.question))
    drill_turn = drill.transition(body.question, earlier, grade=body.grade_scope, unit=body.unit_scope, graph=body.graph, enabled=enabled or verified_practice) if recall is None and not supersedes_drill else None
    drill_state = None
    if recall is not None:
        text, telemetry = recall
        kind = "social"
    elif drill_turn is not None:
        text, telemetry, drill_state = drill_turn
        kind = "close" if drill_state.get("status") == "stopped" else "social"
    elif activity:
        text, telemetry = tutor.reply_activity(activity, body.question, prior_tutor, enabled=enabled)
        kind = "close" if activity == "close" else "social"
    elif ((kind is None or tutor.open_dialogue_preferred(body.question))
            and tutor.open_dialogue_candidate(body.question, contextual=bool(prior_tutor))):
        opened = tutor.reply_open(body.question, prior_tutor, practice_active=practice, enabled=enabled)
        if opened is not None:
            text, telemetry = opened
            # Social metadata keeps an explicitly active drill alive, but speaking
            # uses the full natural-language reply rather than question-only text.
            kind = "social"
        elif kind is not None:
            text, telemetry = tutor.reply(kind, body.question, prior_tutor, enabled=enabled)
        else:
            return None
    elif kind is not None:
        text, telemetry = tutor.reply(kind, body.question, prior_tutor, enabled=enabled)
    else:
        return None
    response = ChatOut(
        session_id=sid, answer_text=text, intent="TUTOR_CONVERSATION", entities={},
        sparql_query=None, rows=[], evidence=[], error=None,
        route="local_tutor_conversation", duration_ms=int((time.monotonic()-started)*1000),
        dataset=PRODUCTION_DATASET, graph=body.graph, grade_scope=body.grade_scope,
        unit_scope=body.unit_scope, source_mode=mode, kb_enabled=kb, rag_enabled=rag,
        qa_backend="local_tutor_conversation", qwen3_enabled=enabled,
        qwen3_called=telemetry["called"], qwen3_used=telemetry["used"],
        ollama_enabled=enabled, ollama_telemetry=telemetry,
        coverage={"tutor_mode": kind, "textbook_evidence": False,
                  "tutor_language": telemetry.get("language", "en" if kind == "practice" else "vi")},
        kb_telemetry={"status": "not_applicable"}, rag_telemetry={"status": "not_applicable"},
    )
    webdb.ensure_chat_session(sid)
    webdb.append_chat_message(sid, role="user", content=body.original_question or body.question)
    meta = response.model_dump(exclude={"session_id", "answer_text", "rows"})
    # Social turns don't erase a verified referent and can never establish one.
    meta["qa_context_v3"] = context_to_metadata(restore_chat_context(earlier))
    if drill_state is not None:
        meta[drill._STATE_KEY] = drill_state
    response.message_id = webdb.append_chat_message(sid, role="assistant", content=text, meta=meta)
    return response


def _carry_learning_scope(body: ChatIn) -> ChatIn:
    """Preserve the session filter for API clients that omit source controls.

    Explicit nulls from source selectors always win. A new dataset, graph or
    library does not inherit a previous book scope.
    """
    if (not body.session_id or body.library_source is not None
            or "grade_scope" in body.model_fields_set or "unit_scope" in body.model_fields_set):
        return body
    from src.kb.publication_guard import PRODUCTION_DATASET
    previous = next(
        (m for m in reversed(webdb.list_recent_chat_messages(body.session_id, limit=12))
         if m.get("role") == "assistant"),
        None,
    )
    meta = (previous or {}).get("meta") or {}
    grade, unit = meta.get("grade_scope"), meta.get("unit_scope")
    if (meta.get("dataset") != (body.dataset or PRODUCTION_DATASET)
            or meta.get("graph") != body.graph or type(grade) is not int
            or not 1 <= grade <= 12 or (unit is not None and (type(unit) is not int or not 1 <= unit <= 30))):
        return body
    return body.model_copy(update={"grade_scope": grade, "unit_scope": unit})


def _try_learning_selection(body: ChatIn) -> ChatOut | None:
    from src.kb.publication_guard import PRODUCTION_DATASET
    from src.question_answering.learning_selection_v1 import parse_selection
    from src.robot.learning_scope import registered_units
    from .chat_context_v3 import context_to_metadata, restore_chat_context, scoped_chat_history
    if body.library_source is not None or body.dataset not in (None, PRODUCTION_DATASET):
        return None
    choice = parse_selection(body.question)
    if choice is None:
        return None
    # Explicit "all 12 grades" is a scope change, never an ordinary Grade 12
    # question. Keep a visible confirmation turn without textbook citations.
    # Do not silently change a separately pinned Source Graph.
    if choice.all_grades:
        if body.graph:
            return _save_scope_notice(
                body,
                "Đang khóa một nguồn sách riêng. Hãy chọn kho Global Success trước khi chuyển sang tất cả lớp 1–12.",
                "learning_scope_conflict",
            )
        sid = body.session_id or uuid.uuid4().hex
        kb, rag = body.kb_enabled is not False, body.rag_enabled is not False
        mode = "kb_rag" if kb and rag else "kb_only" if kb else "rag_only" if rag else "off"
        answer = (
            "Đã chuyển sang phạm vi tất cả các lớp 1–12 trong kho Global Success. "
            "Mình sẽ tra cứu sách đã đăng ký của các lớp 1–12; khi em hỏi về "
            "một lớp hay Unit cụ thể, mình sẽ chỉ dùng dữ liệu đúng phạm vi "
            "đó. Em muốn học lớp nào hoặc bắt đầu từ chủ đề gì?"
        )
        response = ChatOut(
            session_id=sid, answer_text=answer, intent="LEARNING_SCOPE_SELECTED",
            entities={}, sparql_query=None, rows=[], evidence=[], error=None,
            route="learning_scope_selected", duration_ms=0,
            dataset=PRODUCTION_DATASET, graph=None,
            grade_scope=None, unit_scope=None,
            qa_backend="registered_learning_scope",
            source_mode=mode, kb_enabled=kb, rag_enabled=rag,
            ollama_enabled=body.ollama_enabled,
            coverage={"scope_applied": True, "all_grades": True},
        )
        webdb.ensure_chat_session(sid)
        prior = scoped_chat_history(
            webdb.list_recent_chat_messages(sid),
            dataset=PRODUCTION_DATASET, graph=None,
            source_mode=mode, default_dataset=PRODUCTION_DATASET,
            grade_scope=None, unit_scope=None,
        )
        meta = response.model_dump(exclude={"session_id", "answer_text", "rows"})
        meta["all_grades"] = True
        meta["qa_context_v3"] = context_to_metadata(restore_chat_context(prior))
        response.message_id = webdb.append_chat_turn(
            sid, body.original_question or body.question, answer, meta,
        )
        return response

    grade, unit = body.grade_scope, body.unit_scope
    wanted = choice.grade if choice.grade is not None else grade
    catalogue = registered_units(wanted) if type(wanted) is int and 1 <= wanted <= 12 else []
    accepted = False
    selected = None
    if wanted is None:
        answer = "Em muốn học lớp mấy? Ví dụ, nhắn «Mình muốn học lớp 2»."
    elif not catalogue:
        answer = f"Mình chưa tìm được danh mục bài đã đăng ký cho lớp {wanted}. Mình chưa đổi phạm vi."
    elif body.graph:
        from src.rag.kb_adapter import KBDataReader
        reader = KBDataReader()
        matching_volumes = set()
        for volume in {row["volume"] for row in catalogue}:
            try:
                source = reader.registered_source(wanted, volume)
            except (OSError, ValueError):
                continue
            if body.graph == "urn:alphamini:kb-v3:source:" + source.source_sha256:
                matching_volumes.add(volume)
        catalogue = [row for row in catalogue if row["volume"] in matching_volumes]
        if not catalogue:
            answer = "Nguồn đang chọn không thuộc lớp em muốn học. Hãy chọn kho Global Success trước khi đổi lớp."
    if catalogue:
        if choice.unit is not None:
            matches = [x for x in catalogue if x["unit"] == choice.unit]
            selected = matches[0] if len(matches) == 1 else None
            if selected:
                grade, unit, accepted = wanted, choice.unit, True
                title = f' «{selected["title"]}»' if selected.get("title") else ""
                answer = (
                    f"Mình đã chọn lớp {grade}, Unit {unit}{title} (Tập {selected['volume']}). "
                    "Từ giờ mình chỉ lấy dữ liệu của bài này. Em muốn học từ vựng, mẫu câu hay ngữ pháp trước?"
                )
            else:
                answer = f"Mình không tìm được một Unit {choice.unit} duy nhất trong lớp {wanted}. Phạm vi chưa đổi."
        else:
            if not choice.prompt and choice.grade is not None:
                grade, unit, accepted = wanted, None, True
            sample = ", ".join(f"Unit {entry['unit']}" for entry in catalogue[:4])
            label = f"Mình đã chọn lớp {grade}, chỉ lấy dữ liệu lớp này. " if accepted else f"Em đang chọn lớp {wanted}. "
            answer = label + f"Em muốn học Unit nào? Có thể bắt đầu với {sample}."
    sid = body.session_id or uuid.uuid4().hex
    kb, rag = body.kb_enabled is not False, body.rag_enabled is not False
    mode = "kb_rag" if kb and rag else "kb_only" if kb else "rag_only" if rag else "off"
    response = ChatOut(
        session_id=sid, answer_text=answer, intent="LEARNING_SCOPE_SELECTED" if accepted else "CLARIFICATION_NEEDED",
        entities={}, sparql_query=None, rows=[], evidence=[], error=None,
        route="learning_scope_selected" if accepted else "learning_scope_prompt", duration_ms=0,
        dataset=PRODUCTION_DATASET, graph=body.graph, grade_scope=grade, unit_scope=unit,
        qa_backend="registered_learning_scope", source_mode=mode, kb_enabled=kb, rag_enabled=rag,
        ollama_enabled=body.ollama_enabled,
        coverage={"scope_applied": accepted},
    )
    before = scoped_chat_history(
        webdb.list_recent_chat_messages(sid), dataset=PRODUCTION_DATASET, graph=body.graph,
        source_mode=mode, default_dataset=PRODUCTION_DATASET, grade_scope=grade, unit_scope=unit,
    )
    webdb.ensure_chat_session(sid)
    webdb.append_chat_message(sid, role="user", content=body.original_question or body.question)
    meta = response.model_dump(exclude={"session_id", "answer_text", "rows"})
    meta["qa_context_v3"] = context_to_metadata(restore_chat_context(before))
    response.message_id = webdb.append_chat_message(sid, role="assistant", content=answer, meta=meta)
    return response


def _save_scope_notice(body: ChatIn, answer: str, route: str, *,
                       error: str | None = None, requested_grade: int | None = None,
                       intent: str = "CLARIFICATION_NEEDED") -> ChatOut:
    """A correction is a visible chat turn, never an evidence or scope change."""
    from src.kb.publication_guard import PRODUCTION_DATASET
    from .chat_context_v3 import context_to_metadata, restore_chat_context, scoped_chat_history

    sid = body.session_id or uuid.uuid4().hex
    dataset = body.dataset or PRODUCTION_DATASET
    kb, rag = body.kb_enabled is not False, body.rag_enabled is not False
    native = (body.grade_scope is not None or body.unit_scope is not None
              or body.kb_enabled is not None or body.rag_enabled is not None)
    mode = ("kb_rag" if kb and rag else "kb_only" if kb else "rag_only" if rag else "off") if native else "legacy"
    response = ChatOut(
        session_id=sid, answer_text=answer, intent=intent,
        entities={}, sparql_query=None, rows=[], evidence=[], error=error, route=route, duration_ms=0,
        dataset=dataset, graph=body.graph, grade_scope=body.grade_scope, unit_scope=body.unit_scope,
        qa_backend="registered_learning_scope", source_mode=mode, kb_enabled=kb, rag_enabled=rag,
        ollama_enabled=body.ollama_enabled,
        coverage={"scope_applied": False, "requested_grade": requested_grade},
    )
    before = scoped_chat_history(
        webdb.list_recent_chat_messages(sid), dataset=dataset, graph=body.graph,
        source_mode=mode, default_dataset=PRODUCTION_DATASET,
        grade_scope=body.grade_scope, unit_scope=body.unit_scope,
    )
    meta = response.model_dump(exclude={"session_id", "answer_text", "rows"})
    meta["qa_context_v3"] = context_to_metadata(restore_chat_context(before))
    response.message_id = webdb.append_chat_turn(sid, body.original_question or body.question, answer, meta)
    return response


def _locked_grade_notice(body: ChatIn) -> ChatOut | None:
    if body.grade_scope is None or body.library_source is not None:
        return None
    from .chat_grade_scope import grade_request

    grades, multiple = grade_request(body.question)
    other = grades - {body.grade_scope}
    if not other and not multiple:
        return None
    current = f"lớp {body.grade_scope}" + (f", Unit {body.unit_scope}" if body.unit_scope is not None else "")
    if not multiple and len(grades) == 1 and len(other) == 1:
        wanted = next(iter(other))
        if not 1 <= wanted <= 12:
            from src.question_answering.grade_guard_v1 import grade_scope_message
            return _save_scope_notice(body, grade_scope_message(wanted) + f" Phiên này vẫn giữ {current}.",
                                      "explicit_grade_guard", error="grade_out_of_scope")
        answer = (f"Mình đang giới hạn ở {current}, còn câu hỏi này thuộc lớp {wanted}. "
                  f"Em muốn chuyển sang lớp {wanted} hay học tiếp {current}? "
                  f"Nếu muốn đổi, nhắn «Chuyển sang lớp {wanted}». Mình chưa đổi lớp nhé.")
        return _save_scope_notice(body, answer, "learning_grade_conflict", requested_grade=wanted)
    answer = (f"Mình đang giới hạn ở {current}, còn câu hỏi này liên quan đến nhiều lớp. "
              f"Em muốn hỏi riêng về {current} hay đổi bộ lọc sang «Tất cả các lớp» để so sánh? "
              "Mình chưa đổi phạm vi.")
    return _save_scope_notice(body, answer, "learning_grade_conflict")


def _pending_grade_confirmation(body: ChatIn) -> ChatOut | None:
    """Only an explicit switch with a target may leave the current scope."""
    from src.kb.publication_guard import PRODUCTION_DATASET
    from src.question_answering.learning_selection_v1 import grade_reply
    from .chat_context_v3 import scoped_chat_history
    if body.grade_scope is None or body.library_source is not None:
        return None
    current=body.grade_scope
    explicit=grade_reply(body.question,current)
    if explicit is None or (not body.session_id and explicit!="retain"):
        return None
    kb,rag=body.kb_enabled is not False,body.rag_enabled is not False
    mode="kb_rag" if kb and rag else "kb_only" if kb else "rag_only" if rag else "off"
    dataset=body.dataset or PRODUCTION_DATASET
    prior=scoped_chat_history(
        webdb.list_recent_chat_messages(body.session_id) if body.session_id else [],dataset=dataset,graph=body.graph,
        source_mode=mode,default_dataset=PRODUCTION_DATASET,
        grade_scope=current,unit_scope=body.unit_scope,
    )
    meta=next((m.get("meta") or {} for m in reversed(prior) if m.get("role")=="assistant"),{})
    route=meta.get("route")
    wanted=(meta.get("coverage") or {}).get("requested_grade") if route=="learning_grade_conflict" else None
    if type(wanted) is not int or not 1<=wanted<=12 or wanted==current:
        wanted=None
    choice=grade_reply(body.question,current,wanted) if wanted is not None else explicit
    if choice=="retain" or (choice=="ambiguous" and route=="learning_grade_retained"):
        where=f"lớp {current}"+(f", Unit {body.unit_scope}" if body.unit_scope else "")
        next_step=("Em muốn học từ vựng, mẫu câu hay ngữ pháp trong Unit này?"
                   if body.unit_scope else "Em muốn học Unit nào trong lớp này?")
        return _save_scope_notice(body,f"Mình tiếp tục học {where}. {next_step}",
                                  "learning_grade_retained",intent="LEARNING_SCOPE_RETAINED")
    if choice!="ambiguous" or wanted is None:
        return None
    answer=(f"Mình chưa đổi lớp. Em muốn ở lại lớp {current} hay chuyển sang lớp {wanted}? "
            f"Nếu muốn đổi, nhắn «Chuyển sang lớp {wanted}».")
    return _save_scope_notice(body,answer,"learning_grade_conflict",requested_grade=wanted)


# --- POST /api/chat ---

@router.post("/api/chat", response_model=ChatOut)
def api_chat(body: ChatIn) -> ChatOut:
    """Hỏi QAService. Trả câu trả lời + route + evidence."""
    from .chat_input_normalization_v1 import normalize_question_presentation
    normalized = normalize_question_presentation(body.question)
    if normalized != body.question:
        body = body.model_copy(update={"question": normalized,
            "original_question": body.original_question or body.question})
    # Persist the caller's surface and scope separately from messages, even
    # when the next turn is a clarification or the service is restarted.
    if body.session_id and body.session_surface:
        webdb.remember_chat_session(body.session_id, dataset=body.dataset,
            graph=body.graph, library_source=body.library_source,
            grade_scope=body.grade_scope,unit_scope=body.unit_scope,
            surface=body.session_surface)
    from .chat_listening_tools import try_listening_playback_chat
    from src.audio_transcripts.listening_tools import is_play_request
    if is_play_request(body.question):
        playback = try_listening_playback_chat(_carry_learning_scope(body), ChatOut)
        if playback is not None:
            return playback
    # Explicit recovery path only while the canonical dataset is absent.
    from pathlib import Path as _Path
    from src.data_source import datasets_root as _datasets_root
    if body.library_source is None and not _datasets_root().is_dir() and not _Path("data/datasets").is_dir():
        # Free dialogue uses the configured model, not textbook assets. A
        # missing physical Dataset must not turn tutor-only chat into HTTP 503.
        from . import chat_tutor_conversation_v1 as tutor
        from . import chat_practice_state_v1 as drill
        tutor_enabled = body.ollama_enabled if body.tutor_chat_enabled is None else body.tutor_chat_enabled
        clear_dialogue = (tutor.intent(body.question, practice_active=False) is not None
                          or tutor.open_dialogue_candidate(body.question, contextual=bool(body.session_id))
                          or tutor.activity_request(body.question) is not None)
        if ((body.tutor_only or (tutor_enabled and clear_dialogue))
                and not drill.practice_request(body.question)):
            turn = _try_tutor_chat(body)
            if turn is not None:
                return turn
        if body.tutor_only:
            return _save_scope_notice(body,
                "Em hãy chọn lớp hoặc bài học để tra cứu kho tri thức. Nếu muốn trò chuyện, em có thể bắt đầu bằng một câu tiếng Anh.",
                "learning_scope_prompt")
        # Exact locally restored audio TXT is independent of the missing PDF
        # Dataset. Resolve explicit listening references before RDF recovery.
        import re as _audio_re
        from src.question_answering.semantic_facets_v3 import fold as _audio_fold
        if _audio_re.search(r"\b(?:track\s*\d+|cac track|transcript|txt|bai nghe|doan nghe)\b", _audio_fold(body.question)):
            from .chat_audio_transcripts_v1 import try_audio_transcript_chat
            audio_turn = try_audio_transcript_chat(_carry_learning_scope(body), ChatOut)
            if audio_turn is not None:
                return audio_turn
        from .recovery_qa import run
        sid = body.session_id or uuid.uuid4().hex
        earlier = webdb.list_recent_chat_messages(sid, limit=12) if body.session_id else []
        result = run(body, earlier)
        response = ChatOut(session_id=sid, **result)
        meta = response.model_dump(exclude={"session_id", "answer_text", "rows"})
        response.message_id = webdb.append_chat_turn(sid, body.original_question or body.question, response.answer_text, meta)
        return response
    body = _carry_learning_scope(body)
    # Validate the explicit class before library/audio/RAG/legacy fast paths.
    # Otherwise "lớp 13" is ignored by NER and becomes an all-grades sample.
    from src.question_answering.grade_guard_v1 import (
        unsupported_explicit_grade, grade_scope_message,
    )
    unsupported_grade = unsupported_explicit_grade(body.question)
    if unsupported_grade is not None:
        answer = grade_scope_message(unsupported_grade)
        if body.grade_scope is not None:
            answer += f" Phiên này vẫn giữ lớp {body.grade_scope}."
            return _save_scope_notice(body, answer, "explicit_grade_guard", error="grade_out_of_scope")
        return ChatOut(
            session_id=body.session_id or uuid.uuid4().hex, answer_text=answer,
            intent="CLARIFICATION_NEEDED", entities={}, sparql_query=None, rows=[], evidence=[],
            error="grade_out_of_scope", route="explicit_grade_guard", duration_ms=0,
        )
    pending_confirmation = _pending_grade_confirmation(body)
    if pending_confirmation is not None:
        return pending_confirmation
    selection = _try_learning_selection(body)
    if selection is not None:
        return selection
    conflict = _locked_grade_notice(body)
    if conflict is not None:
        return conflict
    if body.grade_scope is not None:
        import re
        from src.question_answering.semantic_facets_v3 import fold
        scope_query=fold(body.question)
        if re.fullmatch(r"(?:which|what) grade (?:is (?:this|the|my) (?:lesson|unit) (?:from|in)|(?:am i|are we) (?:studying|learning|in))|(?:minh|em|toi|tui) dang hoc lop (?:may|nao)|(?:bai nay|unit nay) thuoc lop (?:may|nao)",scope_query):
            where=f"Lớp {body.grade_scope}"+(f", Unit {body.unit_scope}" if body.unit_scope is not None else "")
            return _save_scope_notice(body,f"Em đang học {where}.","learning_scope_status",intent="LEARNING_SCOPE_STATUS")
    if body.unit_scope is None or body.grade_scope is not None:
        tutor_turn = _try_tutor_chat(body)
        if tutor_turn is not None:
            return tutor_turn
    if body.tutor_only:
        return _save_scope_notice(
            body,
            "Em muốn học lớp mấy? Nhắn «Học lớp 3» hoặc chọn lớp trong phần Cài đặt, "
            "rồi hỏi lại câu vừa gửi nhé. Muốn tra nhiều lớp thì chọn «Tất cả các lớp».",
            "learning_scope_prompt",
        )
    if body.library_source is not None:
        return _api_library_chat(body)
    from src.question_answering.learning_selection_v1 import lesson_followup
    expansion = lesson_followup(body.question, body.grade_scope, body.unit_scope)
    if expansion is not None:
        body = body.model_copy(update={"question": expansion, "original_question": body.original_question or body.question})
    # Read committed Global Success audio TXT only for explicit listening
    # Track requests. This index is separate from PDF KB, and never
    # fabricates a source-book citation or a missing MP3 file.
    from .chat_audio_transcripts_v1 import try_audio_transcript_chat
    audio_turn = try_audio_transcript_chat(body, ChatOut)
    if audio_turn is not None:
        return audio_turn
    from src.question_answering.service import QAService

    from src.kb.publication_guard import PRODUCTION_DATASET
    from .chat_dataset_router import choose_web_qa
    from .fuseki_selection import DatasetSelectionError, resolve_selection

    # Reject an invalid selection BEFORE persisting a chat message. Invalid
    # graph/dataset must not silently run on another source.
    native_mode = (body.grade_scope is not None or body.unit_scope is not None
                   or body.kb_enabled is not None or body.rag_enabled is not None)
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
    if body.unit_scope is not None:
        if body.grade_scope is None or body.library_source is not None:
            raise HTTPException(400, "Giới hạn Unit yêu cầu chọn một lớp Global Success hợp lệ.")
        from src.robot.learning_scope import registered_units, explicitly_other_unit
        if body.unit_scope not in {u["unit"] for u in registered_units(body.grade_scope)}:
            raise HTTPException(400, "Unit chưa có trong sách của lớp đã chọn.")
        if explicitly_other_unit(body.question,body.unit_scope):
            raise HTTPException(400, "Câu hỏi nằm ngoài Unit đang khóa.")
    if body.grade_scope is not None:
        from .chat_grade_scope import grade_graphs, scoped_question
        try:
            if dataset_name != PRODUCTION_DATASET:
                raise ValueError("Chọn lớp chỉ áp dụng cho kho Global Success chính thức.")
            grade_graphs(body.grade_scope, chosen_graph)
            scoped_question(body.question, body.grade_scope)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"{exc} Đang chọn lớp {body.grade_scope}; đổi sang Tất cả các lớp nếu cần tra cứu ngoài phạm vi.") from exc
    sid = body.session_id or uuid.uuid4().hex
    webdb.ensure_chat_session(sid)

    # Recover verified lexical referent and book context BEFORE saving
    # the current user utterance. No cross-session or assistant-prose guesses.
    from .chat_context_v3 import (
        restore_chat_context, context_to_metadata, scoped_chat_history,
    )
    earlier = webdb.list_recent_chat_messages(sid)
    source_mode_for_turn = (
        "kb_rag" if body.kb_enabled is not False and body.rag_enabled is not False else
        "kb_only" if body.kb_enabled is not False else
        "rag_only" if body.rag_enabled is not False else "off"
    ) if native_mode else "legacy"
    earlier = scoped_chat_history(
        earlier, dataset=dataset_name, graph=chosen_graph,
        source_mode=source_mode_for_turn, default_dataset=PRODUCTION_DATASET,
        grade_scope=body.grade_scope, unit_scope=body.unit_scope,
    )
    context = restore_chat_context(earlier)
    if body.grade_scope is not None:
        context.grade = body.grade_scope
        if body.unit_scope is not None:
            context.unit=body.unit_scope
    elif context.grade is None:
        for message in reversed(earlier):
            if message.get("role") != "assistant":
                continue
            meta = message.get("meta") or {}
            if meta.get("error") or meta.get("intent") not in (
                "GET_GRADE_STUDY", "GRADE_STUDY_OVERVIEW"
            ):
                break
            grades = {
                int(raw["grade"]) for e in meta.get("evidence") or []
                if isinstance(e, dict)
                for raw in [e.get("raw") or {}]
                if isinstance(raw, dict)
                and raw.get("source_type") in (
                    "verified_source_block", "kb_canonical_source_block")
                and (raw.get("graph") or raw.get("source_graph"))
                and str(raw.get("grade") or "").isdigit()
            }
            if len(grades) == 1:
                context.grade = next(iter(grades))
            break
    # Recover source-backed referents only inside the same contiguous scope.
    from src.question_answering.source_reverse_provenance_v3 import referents_from_evidence
    for previous in reversed(earlier):
        if previous.get("role") != "assistant":
            continue
        previous_meta = previous.get("meta") or {}
        if previous_meta.get("error") or previous_meta.get("intent") in (
            "CLARIFICATION_NEEDED", "error", "UNKNOWN", "unknown", "TUTOR_CONVERSATION"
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
                    "CLARIFICATION_NEEDED", "UNKNOWN", "unknown", "error", "TUTOR_CONVERSATION"):
                continue
            if prior_meta.get("intent") in (
                    "GET_VOCAB", "GET_VOCAB_MEANING", "GET_VOCAB_PRONUNCIATION"):
                context.lexical_batch = recovered_vocab_referents(
                    prior_meta.get("evidence") or []
                )
                context.lexical_seen = [r["word"] for r in context.lexical_batch]
            break
    # Elliptical same-session references are resolved ONLY against recent,
    # physically validated evidence. Record the literal user utterance first;
    # any rewritten question exists only inside this QA request.
    # Explicit "repeat the previous answer" uses the same, source-scoped
    # SQLite assistant turn, never another LLM call or an invented answer.
    from .chat_dialogue_followups_v1 import is_replay_request
    if is_replay_request(body.question):
        previous = next(
            (msg for msg in reversed(earlier) if msg.get("role") == "assistant"),
            None,
        )
        prior_meta = (previous or {}).get("meta") or {}
        grounded = (
            isinstance(prior_meta, dict)
            and not prior_meta.get("error")
            and prior_meta.get("evidence")
            and isinstance((previous or {}).get("content"), str)
            and len(previous["content"]) <= 60000
        )
        webdb.append_chat_message(sid, role="user", content=body.original_question if body.original_question is not None else body.question)
        if grounded:
            answer = previous["content"]
            replay_intent = str(prior_meta.get("intent") or "REPLAY_PREVIOUS_ANSWER")
            replay_evidence = prior_meta["evidence"]
            replay_route = "source_verified_replay"
        else:
            answer = "Chưa có câu trả lời có nguồn xác minh để nhắc lại trong phạm vi cuộc trò chuyện này."
            replay_intent = "CLARIFICATION_NEEDED"
            replay_evidence = []
            replay_route = "replay_without_verified_answer"
        response = ChatOut(
            session_id=sid, answer_text=answer, intent=replay_intent,
            entities=prior_meta.get("entities") or {} if grounded else {},
            sparql_query=None, rows=[], evidence=replay_evidence,
            error=None, route=replay_route, duration_ms=0,
            dataset=dataset_name, graph=chosen_graph,
            grade_scope=body.grade_scope, unit_scope=body.unit_scope,
            source_mode=source_mode_for_turn,
            kb_enabled=body.kb_enabled is not False,
            rag_enabled=body.rag_enabled is not False,
            ollama_enabled=body.ollama_enabled,
        )
        replay_meta = response.model_dump(exclude={"session_id", "answer_text", "rows"})
        replay_meta["qa_context_v3"] = context_to_metadata(context)
        replay_meta["row_count"] = prior_meta.get("row_count", 0) if grounded else 0
        replay_meta["replay_of_message_id"] = previous.get("id") if grounded else None
        if (grounded and replay_intent == "GET_WORD_ENTRY"
                and isinstance(prior_meta.get("vocab_ordinal_navigation"), dict)):
            replay_meta["vocab_ordinal_navigation"] = prior_meta["vocab_ordinal_navigation"]
        response.message_id = webdb.append_chat_message(
            sid, role="assistant", content=answer, meta=replay_meta,
        )
        return response

    # A question about human attestation is not a request for the meaning
    # or IPA itself. Keep it ahead of lexical follow-ups and both retrieval modes.
    from src.question_answering.lexical_review_status_v1 import lexical_review_status_answer
    review_answer = lexical_review_status_answer(body.question) if (
        dataset_name == PRODUCTION_DATASET and not body.library_source
    ) else None
    if review_answer is not None:
        webdb.append_chat_message(
            sid, role="user", content=body.original_question if body.original_question is not None else body.question,
        )
        response = ChatOut(
            session_id=sid, answer_text=review_answer, intent="LEXICAL_REVIEW_STATUS",
            entities={}, sparql_query=None, rows=[], evidence=[], error=None,
            route="lexical_review_status_no_attestation", duration_ms=0,
            dataset=dataset_name, graph=chosen_graph,
            grade_scope=body.grade_scope, unit_scope=body.unit_scope,
            source_mode=source_mode_for_turn, kb_enabled=body.kb_enabled is not False,
            rag_enabled=body.rag_enabled is not False, ollama_enabled=False,
        )
        meta = response.model_dump(exclude={"session_id","answer_text","rows"})
        meta["qa_context_v3"] = context_to_metadata(context)
        response.message_id = webdb.append_chat_message(
            sid, role="assistant", content=review_answer, meta=meta,
        )
        return response

    from src.question_answering.source_grammar_focus_v1 import concepts as explicit_grammar_concepts
    # Grammar comparisons may use "meaning", "translation" and "examples"
    # as pedagogical facets. Do not turn grammar terminology into wordlists.
    grammar_comparison=len(explicit_grammar_concepts(body.question))>=2
    if (dataset_name == PRODUCTION_DATASET and not body.library_source
            and (body.kb_enabled is not False or body.rag_enabled is not False)
            and not grammar_comparison):
        from src.question_answering import learner_composed_qa_v1 as composed_qa
        from src.question_answering import learner_example_dialogue_v1 as dialogue_qa
        from src.rag.kb_adapter import KBDataReader
        prior=next((m.get("meta") or {} for m in reversed(earlier)
                    if m.get("role")=="assistant"),{})
        memory=prior.get("learner_example_memory") if not prior.get("error") else None
        if memory:
            from src.question_answering.entity_linker import link_entities
            named_scope=link_entities(body.question)
            if named_scope.grades or named_scope.volumes or named_scope.units or named_scope.pages or named_scope.lessons:
                memory=None  # An explicitly scoped new turn never inherits this example.
        from src.question_answering import learner_grounded_followup_v1 as generated
        tutor_enabled=bool(body.ollama_enabled if body.tutor_chat_enabled is None else body.tutor_chat_enabled)
        grounded=None
        reference_intent=generated._reference_intent(body.question)
        if reference_intent is not None:
            source_memory=generated.restore_lexical_memory(
                earlier,grade=body.grade_scope,unit=body.unit_scope,graph=chosen_graph)
            if reference_intent[0]=="example_named":
                term=reference_intent[1]
                if (body.grade_scope is not None and body.unit_scope is not None
                    and not any(generated._simple_word(x.get("word"))==term for x in (source_memory or {}).get("items",[]))):
                    from src.question_answering.source_scoped_learning_v1 import LearningRequest,collect
                    rows,_=collect(LearningRequest("vocab",body.grade_scope,None,body.unit_scope,meaning=True,term=term),KBDataReader(),selected_graph=chosen_graph)
                    # The new word must be physically present in the locked Unit.
                    source_memory=generated.make_lexical_memory([dict(row,unit_number=str(body.unit_scope)) for row in rows],selected_word=term)
            grounded=generated.lexical_followup(body.question,source_memory,tutor_enabled)
        comparison=generated.comparison_followup(body.question,earlier,tutor_enabled) if grounded is None else None
        if grounded is not None or comparison is not None:
            if grounded is not None:
                answer,updated_memory,rows,called=grounded
            else:
                answer,rows,called=comparison
                updated_memory=None
            evidence=_build_evidence("LEARNER_COMPOSED_QA",rows)
            response=ChatOut(session_id=sid,answer_text=answer,
                intent="LEARNER_COMPOSED_QA" if rows else "CLARIFICATION_NEEDED",entities={},rows=rows,evidence=evidence,sparql_query=None,error=None,
                route="grounded_unit_followup" if comparison else "learner_composed_qa" if rows else "grounded_lexical_clarification",duration_ms=0,dataset=dataset_name,graph=chosen_graph,
                grade_scope=body.grade_scope,unit_scope=body.unit_scope,source_mode=source_mode_for_turn,
                kb_enabled=body.kb_enabled is not False,rag_enabled=body.rag_enabled is not False,ollama_enabled=tutor_enabled,
                qwen3_enabled=tutor_enabled,qwen3_called=called,qwen3_used=bool(called and rows))
            meta=response.model_dump(exclude={"session_id","answer_text","rows"})
            meta["qa_context_v3"]=context_to_metadata(context)
            if updated_memory is not None:meta["grounded_lexical_memory"]=updated_memory
            response.message_id=webdb.append_chat_turn(sid,body.original_question or body.question,answer,meta)
            return response
        follow_answer=dialogue_qa.answer_followup(body.question,memory) if memory else None
        composed=composed_qa.parse(body.question,body.grade_scope,body.unit_scope)
        source_q=dialogue_qa.parse_source_question(body.question,body.grade_scope,body.unit_scope)
        if follow_answer is not None or composed is not None or source_q is not None:
            made_at=time.monotonic()
            route="learner_composed_qa"
            model_called=False
            model_used=False
            grounded_memory=None
            if follow_answer is not None:
                answer,error=follow_answer,None
                evidence=prior.get("evidence") or []
                rows=[item["raw"] for item in evidence if isinstance(item.get("raw"),dict)]
                entities=prior.get("entities") or {}
            else:
                reader=KBDataReader()
                if composed is not None:
                    grounded_rows=[]
                    answer,rows,error=composed_qa.answer(composed,reader,chosen_graph,grounded_rows=grounded_rows)
                    entities={"grades":[composed.grade] if composed.grade else sorted({int(r["grade"]) for r in rows if r.get("grade")}),"units":list(composed.units)}
                    memory=None
                    if composed.generated_examples and rows:
                        # Generate only for verified words; context retains
                        # verified underlying values even when not displayed.
                        answer,grounded_memory,model_called,model_used=generated.append_examples(
                            composed,answer,rows,tutor_enabled,memory_rows=grounded_rows)
                        if not model_used and not error:error="partial_generated_examples"
                    elif not error:
                        answer,memory,error=dialogue_qa.append_sense_examples(body.question,answer,rows)
                    if grounded_memory is None and grounded_rows:
                        grounded_memory=generated.make_lexical_memory(grounded_rows)
                else:
                    answer,rows,error,memory=dialogue_qa.answer_source_question(source_q,reader,chosen_graph)
                    entities={"grades":[source_q.grade],"units":[source_q.unit]}
                evidence=_build_evidence("LEARNER_COMPOSED_QA",rows)
            response=ChatOut(
                session_id=sid,answer_text=answer,intent="LEARNER_COMPOSED_QA",
                entities=entities,rows=rows,evidence=evidence,
                sparql_query=None,error=error,route=route,
                duration_ms=int((time.monotonic()-made_at)*1000),dataset=dataset_name,
                graph=chosen_graph,grade_scope=body.grade_scope,unit_scope=body.unit_scope,
                source_mode=source_mode_for_turn,kb_enabled=body.kb_enabled is not False,
                rag_enabled=body.rag_enabled is not False,ollama_enabled=model_called,
                qwen3_enabled=tutor_enabled,qwen3_called=model_called,qwen3_used=model_used,
            )
            meta=response.model_dump(exclude={"session_id","answer_text","rows"})
            meta["qa_context_v3"]=context_to_metadata(context)
            if memory is not None and evidence and (not error or error in {"partial_generated_examples","partial_lexical_evidence"}):
                meta["learner_example_memory"]=memory
            if grounded_memory is not None and evidence and (not error or error in {"partial_generated_examples","partial_lexical_evidence"}):
                meta["grounded_lexical_memory"]=grounded_memory
            response.message_id=webdb.append_chat_turn(sid,body.original_question or body.question,answer,meta)
            return response

    # A new named headword wins over the previous lexical referent.
    import re
    continuation=re.fullmatch(r"\s*Còn\s+([a-z][a-z'-]{0,39})\s+(?:có\s+)?nghĩa\s+là\s+gì(?:\s*,\s*(đọc\s+thế\s+nào))?(?:\s+[ạá])?[?!. ]*",body.question,re.I)
    if continuation:
        named_question=(f'Từ "{continuation[1]}" có nghĩa và phiên âm IPA là gì?' if continuation[2]
                        else f'Cho em hỏi từ "{continuation[1]}" nghĩa là gì?')
        body=body.model_copy(update={"original_question":body.original_question or body.question,
                                     "question":named_question})

    from .chat_session_followups_v1 import rewrite_followup
    follow_kind,follow_query,follow_notice = rewrite_followup(
        body.question,earlier,context,grade_scope=body.grade_scope,
        unit_scope=body.unit_scope,selected_graph=chosen_graph,
    )
    if follow_kind is None:
        from .chat_dialogue_followups_v1 import rewrite_dialogue_followup
        follow_kind, follow_query, follow_notice = rewrite_dialogue_followup(
            body.question, earlier, context, grade_scope=body.grade_scope,
            unit_scope=body.unit_scope, selected_graph=chosen_graph,
        )
    webdb.append_chat_message(sid, role="user", content=body.original_question if body.original_question is not None else body.question)
    from .chat_vocab_ordinal_memory import vocabulary_navigation
    is_ordinal = vocabulary_navigation(body.question) is not None
    if follow_notice is not None and not is_ordinal:
        response=ChatOut(
            session_id=sid,answer_text=follow_notice,
            intent="CLARIFICATION_NEEDED",entities={},
            sparql_query=None,rows=[],evidence=[],error=None,
            route="verified_followup_scope_clarification",duration_ms=0,
            dataset=dataset_name,graph=chosen_graph,
            grade_scope=body.grade_scope, unit_scope=body.unit_scope,
            source_mode=source_mode_for_turn,
            kb_enabled=body.kb_enabled is not False,
            rag_enabled=body.rag_enabled is not False,
            ollama_enabled=body.ollama_enabled,
        )
        meta=response.model_dump(exclude={"session_id","answer_text","rows"})
        meta["qa_context_v3"]=context_to_metadata(context)
        response.message_id=webdb.append_chat_message(
            sid,role="assistant",content=follow_notice,meta=meta,
        )
        return response

    # An unresolved demonstrative ("nó", "từ ấy", "từ này") is not a
    # textbook retrieval question. Without a same-session source-backed word,
    # searching similar Unit passages would attach unrelated citations to a
    # clarification. Resolve the lexical target first, or ask the learner.
    from src.question_answering.lexical_intent_v3 import (
        classify_lexical_followup, parse_lexical_question,
    )
    import re
    deictic_lexical = re.search(
        r"\b(?:nó|từ\s+(?:đó|ấy|này|vừa\s+nói)|về\s+nó)\b",
        body.question, re.IGNORECASE,
    )
    if (not is_ordinal and deictic_lexical
            and not context.lexical_term
            and parse_lexical_question(body.question) is None
            and (classify_lexical_followup(body.question) is not None
                 or re.search(r"\b(?:giải\s+thích\s+thêm|dùng|sử\s+dụng|cách\s+dùng)\b", body.question, re.I))):
        message = "Em muốn hỏi về từ nào? Hãy nêu rõ từ tiếng Anh hoặc hỏi một từ cụ thể trước nhé."
        response = ChatOut(
            session_id=sid, answer_text=message, intent="CLARIFICATION_NEEDED",
            entities={}, sparql_query=None, rows=[], evidence=[], error=None,
            route="deictic_without_verified_word", duration_ms=0,
            dataset=dataset_name, graph=chosen_graph,
            grade_scope=body.grade_scope, unit_scope=body.unit_scope,
            source_mode=source_mode_for_turn,
            kb_enabled=body.kb_enabled is not False,
            rag_enabled=body.rag_enabled is not False,
            ollama_enabled=body.ollama_enabled,
        )
        meta=response.model_dump(exclude={"session_id","answer_text","rows"})
        meta["qa_context_v3"]=context_to_metadata(context)
        response.message_id=webdb.append_chat_message(
            sid,role="assistant",content=message,meta=meta,
        )
        return response
    # Source-backed ordinal memory: "từ số 4" points to item 4 of the last
    # 2–3 QA turns' verified list, not to an inferred global word or Unit.
    if is_ordinal and dataset_name == PRODUCTION_DATASET and not body.library_source:
        from .chat_vocab_ordinal_memory import (
            resolve_vocabulary_navigation, anchored_physical_row, ordinal_answer,
        )
        navigation = resolve_vocabulary_navigation(body.question, earlier)
        if navigation is not None and navigation.row is not None:
            ordinal, source_unit = navigation.position, navigation.unit
            word_row = anchored_physical_row(navigation.row)
            if (word_row is not None
                    and (not chosen_graph or word_row["graph"] == chosen_graph)
                    and (body.grade_scope is None or int(word_row["grade"]) == body.grade_scope)
                    and (body.unit_scope is None or source_unit == body.unit_scope)):
                from .chat_context_v3 import context_to_metadata
                source_grade = int(word_row["grade"])
                source_volume = int(word_row["volume"])
                context.grade = source_grade
                context.volume = source_volume
                context.unit = source_unit
                context.lexical_term = word_row["word"]
                context.lexical_grade = source_grade
                context.lexical_volume = source_volume
                reply = ordinal_answer(ordinal, word_row, source_unit)
                evidence_row = {
                    "kind": "vocabulary", "word": word_row["word"],
                    "graph": word_row["graph"], "block": word_row["block"],
                    "page": word_row["page"], "grade": source_grade,
                    "volume": source_volume, "unit_number": source_unit,
                    "source_type": "exact_unit_learning_block",
                }
                response = ChatOut(
                    session_id=sid, answer_text=reply, intent="GET_WORD_ENTRY",
                    entities={"grades": [source_grade], "volumes": [source_volume],
                              "units": [source_unit], "words": [word_row["word"]]},
                    sparql_query=None, rows=[evidence_row],
                    evidence=[{"subject": word_row["block"], "predicate": "vocabulary",
                               "object": word_row["word"], "raw": evidence_row}],
                    error=None, route="source_vocab_ordinal_followup", duration_ms=0,
                    graphs=[word_row["graph"]], dataset=dataset_name, graph=chosen_graph,
                    grade_scope=body.grade_scope, unit_scope=body.unit_scope,
                    source_mode=source_mode_for_turn, kb_enabled=body.kb_enabled is not False,
                    rag_enabled=body.rag_enabled is not False,
                    ollama_enabled=body.ollama_enabled,
                )
                meta = response.model_dump(exclude={"session_id", "answer_text", "rows"})
                meta["qa_context_v3"] = context_to_metadata(context)
                meta["row_count"] = 1
                if type(navigation.list_message_id) is int:
                    meta["vocab_ordinal_navigation"] = {
                        "list_message_id": navigation.list_message_id,
                        "position": ordinal,
                    }
                response.message_id = webdb.append_chat_message(
                    sid, role="assistant", content=reply, meta=meta,
                )
                return response
        # An explicit list request must not fall through to similarity/OCR.
        notice = navigation.notice if navigation is not None else None
        notice = notice or ("Chưa xác minh được mục từ trong danh sách hiện tại. "
                            "Hãy liệt kê lại từ vựng của bài rồi chọn số thứ tự.")
        response = ChatOut(
            session_id=sid, answer_text=notice, intent="CLARIFICATION_NEEDED", entities={},
            sparql_query=None, rows=[], evidence=[], error=None,
            route="vocab_ordinal_clarification", duration_ms=0,
            dataset=dataset_name, graph=chosen_graph,
            grade_scope=body.grade_scope, unit_scope=body.unit_scope,
            source_mode=source_mode_for_turn, kb_enabled=body.kb_enabled is not False,
            rag_enabled=body.rag_enabled is not False,
            ollama_enabled=body.ollama_enabled,
        )
        meta = response.model_dump(exclude={"session_id", "answer_text", "rows"})
        meta["qa_context_v3"] = context_to_metadata(context)
        response.message_id = webdb.append_chat_message(
            sid, role="assistant", content=notice, meta=meta,
        )
        return response

    # Mistyped Unit identifiers are not failures of Fuseki or OCR.
    if dataset_name == PRODUCTION_DATASET:
        from .chat_unit_typo_suggestions import suggest_unit_correction, clarification_text
        choices = suggest_unit_correction(body.question, body.grade_scope)
        if choices:
            answer = clarification_text(body.question, choices)
            response = ChatOut(
                session_id=sid, answer_text=answer, intent="CLARIFICATION_NEEDED",
                entities={"grades": [choices[0]["grade"]], "units": []},
                sparql_query=None, rows=[], evidence=[], error=None,
                route="unit_typo_clarification", duration_ms=0,
                dataset=dataset_name, graph=chosen_graph,
                coverage={"question_suggestions": choices},
                grade_scope=body.grade_scope, unit_scope=body.unit_scope,
                source_mode=source_mode_for_turn,
                kb_enabled=body.kb_enabled is not False,
                rag_enabled=body.rag_enabled is not False,
                ollama_enabled=body.ollama_enabled,
            )
            meta = response.model_dump(exclude={"session_id", "answer_text", "rows"})
            response.message_id = webdb.append_chat_message(
                sid, role="assistant", content=answer, meta=meta,
            )
            return response

    # Exact original-PDF source selection for a grammar concept question.
    # In all-grades mode choose a cited example, never change user's scope.
    if (dataset_name == PRODUCTION_DATASET and not body.library_source
            and (body.kb_enabled is not False or body.rag_enabled is not False)):
        from src.question_answering.source_unit_title_focus_v1 import lookup as title_lookup
        title = title_lookup(body.question, grade=body.grade_scope,
                             unit=body.unit_scope, graph=chosen_graph)
        if title is not None:
            title_evidence = [{"subject": proof["block"],
                               "predicate": "original_pdf_unit_title",
                               "object": proof["label"], "raw": proof}
                              for proof in title["proofs"]]
            response = ChatOut(
                session_id=sid, answer_text=title["answer"],
                intent="GET_UNIT_TITLE" if not title["error"] else "CLARIFICATION_NEEDED",
                entities={"grades": [title["grade"]] if title["grade"] else [],
                          "units": [title["unit"]] if title["unit"] else []},
                sparql_query=None, rows=list(title["proofs"]), evidence=title_evidence,
                error=title["error"], route="source_bound_unit_title", duration_ms=0,
                graphs=title["graphs"], dataset=dataset_name, graph=chosen_graph,
                grade_scope=body.grade_scope, unit_scope=body.unit_scope,
                source_mode=source_mode_for_turn, kb_enabled=body.kb_enabled is not False,
                rag_enabled=body.rag_enabled is not False, ollama_enabled=body.ollama_enabled,
                coverage={"source_unit_title_verified": not bool(title["error"])},
            )
            meta=response.model_dump(exclude={"session_id","answer_text","rows"})
            meta["qa_context_v3"]=context_to_metadata(context)
            response.message_id=webdb.append_chat_message(
                sid,role="assistant",content=title["answer"],meta=meta)
            return response
        from src.question_answering.source_grammar_focus_v1 import (
            concept as grammar_concept, lookup_any as grammar_lookup,
        )
        from src.question_answering.entity_linker import link_entities
        candidate=grammar_concept(body.question)
        entity=link_entities(body.question)
        no_other_scope=(
            len(entity.grades)<=1 and len(entity.units)<=1
            and (body.grade_scope is None
                 or set(entity.grades)<={body.grade_scope})
            and (body.unit_scope is None
                 or set(entity.units)<={body.unit_scope})
        )
        if candidate and no_other_scope:
            selected_grade=(body.grade_scope if body.grade_scope is not None
                            else entity.grades[0] if entity.grades else None)
            selected_unit=(body.unit_scope if body.unit_scope is not None
                           else entity.units[0] if entity.units else None)
            verified=grammar_lookup(body.question,grade=selected_grade,
                unit=selected_unit,graph=chosen_graph)
            if verified:
                source_evidence=[
                    {"subject":proof["block"],
                     "predicate":"original_pdf_grammar_topic",
                     "object":proof["label"],"raw":proof}
                    for proof in verified["proofs"]
                ]
                message=verified["answer"]
                from . import chat_practice_state_v1 as drill
                from src.question_answering.source_grammar_focus_v1 import requested_facets
                practice=None
                if requested_facets(body.question)["cloze"]:
                    practice=drill.compose_source_cloze(body.question,source_evidence,grade=verified["grade"],
                                       unit=verified["unit"],graph=verified["graph"],display=message)
                    if practice:
                        message+="\n\n**Câu luyện tập tự đặt (chưa có đáp án):**\n"+practice[0]
                    else:
                        message+="\n\nMình chưa tạo được câu điền từ có đáp án kiểm chứng cho chủ điểm này."
                response=ChatOut(
                    session_id=sid, answer_text=message,
                    intent="GET_GRAMMAR_EXPLANATION", entities={
                        "grades":[verified["grade"]],
                        "units":verified.get("units",[verified["unit"]]),
                        "grammar":[verified["slug"]]},
                    sparql_query=None,rows=list(verified["proofs"]),
                    evidence=source_evidence,error=None,
                    route="source_bound_grammar_explanation",duration_ms=0,
                    graphs=[verified["graph"]],dataset=dataset_name,
                    graph=chosen_graph,grade_scope=body.grade_scope,
                    unit_scope=body.unit_scope,source_mode=source_mode_for_turn,
                    kb_enabled=body.kb_enabled is not False,
                    rag_enabled=body.rag_enabled is not False,
                    ollama_enabled=body.ollama_enabled,
                    coverage={"grammar_topic_original_pdf_verified":True,
                              "general_explanation_not_textbook_quote":True,
                              "teacher_gold_approved":False,
                              "grammar_composed_cloze":bool(practice)},
                )
                meta=response.model_dump(exclude={"session_id","answer_text","rows"})
                meta["qa_context_v3"]=context_to_metadata(context)
                if practice:meta[drill._STATE_KEY]=practice[1]
                response.message_id=webdb.append_chat_message(
                    sid,role="assistant",content=message,meta=meta)
                return response
            # A focused grammar query with no verified topic in the selected
            # book should never silently return an unrelated whole-Unit answer.
            english = bool(re.search(r"\b(?:explain|what|compare|difference|grammar)\b", body.question, re.I)
                           and not re.search(r"\b(?:lớp|ngữ pháp|giải thích)\b", body.question, re.I))
            message = ("I couldn't verify this grammar topic in the selected textbook or Unit. "
                       "Would you like to change the scope or ask about another grammar topic?"
                       if english else
                       "Mình chưa xác minh được chủ điểm ngữ pháp này trong sách/Unit đang chọn. "
                       "Em muốn đổi phạm vi hay hỏi chủ điểm khác?")
            response=ChatOut(session_id=sid,answer_text=message,
                intent="CLARIFICATION_NEEDED",entities={},sparql_query=None,
                rows=[],evidence=[],error=None,route="source_bound_grammar_unverified",
                duration_ms=0,dataset=dataset_name,graph=chosen_graph,
                grade_scope=body.grade_scope,unit_scope=body.unit_scope,
                source_mode=source_mode_for_turn,kb_enabled=body.kb_enabled is not False,
                rag_enabled=body.rag_enabled is not False,ollama_enabled=body.ollama_enabled)
            meta=response.model_dump(exclude={"session_id","answer_text","rows"})
            meta["qa_context_v3"]=context_to_metadata(context)
            response.message_id=webdb.append_chat_message(
                sid,role="assistant",content=message,meta=meta)
            return response

    if follow_query is not None:
        # Never rewrite a stored user message or mutate persisted evidence.
        body=body.model_copy(update={"question":follow_query})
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
        from copy import deepcopy
        previous_context = deepcopy(context)
        result = qa.ask(body.question)
        if dataset_name == PRODUCTION_DATASET:
            from .chat_verified_data_v1 import guard_kb_result
            result, _ = guard_kb_result(
                result, context=context, previous_context=previous_context,
            )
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


# --- Visual FactCard: separate request after the text response ---
class FactCardIn(BaseModel):
    session_id: str = Field(min_length=1,max_length=150)
    message_id: int = Field(gt=0,strict=True)
    cache_only: StrictBool = False
    word: str | None = Field(default=None, min_length=1, max_length=55)


@router.post("/api/factcard")
def api_factcard(body: FactCardIn):
    import json
    from .factcard_v1 import ASSETS, generate, vocabulary_sources
    with webdb.connect() as con:
        row=con.execute("SELECT content,meta FROM chat_message WHERE id=? AND session_id=? AND role='assistant'",
                        (body.message_id,body.session_id)).fetchone()
    if row is None:raise HTTPException(404,"Không tìm thấy câu trả lời.")
    meta=json.loads(row["meta"] or "{}")
    if meta.get("error") or not meta.get("evidence"):
        return {"status":"not_applicable"}
    # This is an independent UI feature; the answer and its provenance
    # stay unchanged. Only persisted source-backed replies are eligible.
    vocabulary = vocabulary_sources(row["content"])
    if len(vocabulary) != 1 or body.word is not None:
        return {"status": "not_applicable"}
    try:return generate(next(iter(vocabulary.values())),cache_only=body.cache_only)
    except (OSError,ValueError,TypeError,KeyError):return {"status":"unavailable"}


@router.get("/api/factcard/image/{key}")
def api_factcard_image(key: str):
    from fastapi.responses import Response
    from .factcard_v1 import image_bytes
    data=image_bytes(key)
    if not data:raise HTTPException(404,"Không tìm thấy hình minh họa.")
    return Response(content=data,media_type="image/svg+xml",headers={
        "Content-Security-Policy":"default-src 'none'; style-src 'none'; sandbox",
        "X-Content-Type-Options":"nosniff","Cache-Control":"private, max-age=3600"})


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

    try:
        catalogue = build_collections()
    except (FileNotFoundError, ValueError):
        # The live RDF store is independent of the local canonical JSON.
        return {
            "backend": "rdf-read-only" if info.ready else "empty-read-only",
            "dataset": info.name, "graph": selected_graph, "series": "RDF",
            "available_grades": [], "source_graphs": len(info.v3_source_graphs),
            "graph_count": len(info.graph_uris), "triples": cached_triple_count(info.name),
            "connected": True, "read_only": True, "ready": bool(info.ready),
            "canonical_data_ready": False, "rag_ready": False,
            "warning": "Đã kết nối kho sách Global Success (chế độ đọc).",
            "grade_extension_status": {}, "grade6_source_status": "NOT_INGESTED",
            "grade6_uploaded_volumes": [], "grade6_ready_volumes": [],
            "production_modified": False,
        }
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


class DeleteChatSessionsBatchIn(BaseModel):
    session_ids: list[str] = Field(min_length=1, max_length=200)
    active_session_id: str | None = Field(default=None, min_length=12, max_length=70, pattern=r"^[A-Za-z0-9-]+$")


@router.delete("/api/chat/sessions/{session_id}")
def api_chat_delete_session(request: Request, session_id: str) -> dict[str, Any]:
    """Delete one saved chat session (local access only)."""
    _require_local_session_catalog(request)
    if not re.fullmatch(r"[A-Za-z0-9-]{12,70}", session_id):
        raise HTTPException(400, "Mã phiên không hợp lệ.")
    deleted = webdb.delete_chat_session(session_id)
    return {"deleted": bool(deleted), "session_id": session_id}


@router.post("/api/chat/sessions/delete-batch")
def api_chat_delete_sessions_batch(request: Request, body: DeleteChatSessionsBatchIn) -> dict[str, Any]:
    """Delete multiple saved chat sessions for the current view (local access only)."""
    _require_local_session_catalog(request)
    clean_ids = [s for s in body.session_ids if re.fullmatch(r"[A-Za-z0-9-]{12,70}", s)]
    if not clean_ids:
        raise HTTPException(400, "Không có mã phiên hợp lệ.")
    active_deleted = bool(body.active_session_id and body.active_session_id in clean_ids)
    new_sid = uuid.uuid4().hex if active_deleted else None
    deleted_count = webdb.delete_chat_sessions(clean_ids, new_session_id=new_sid)
    return {"deleted_count": deleted_count, "active_deleted": active_deleted, "new_session_id": new_sid}


# --- POST /api/chat/session (create new session) ---

class ChatSessionScopeIn(BaseModel):
    dataset: str = Field(default="AlphaminiEnglishAi",max_length=64,pattern=r"^[A-Za-z][A-Za-z0-9_.-]*$")
    graph: str | None = Field(default=None,max_length=1024)
    library_source: str | None = Field(default=None,pattern=r"^[a-f0-9]{64}$")
    grade_scope: int | None = Field(default=None,ge=1,le=12,strict=True)
    unit_scope: int | None = Field(default=None,ge=1,le=30,strict=True)


def _require_local_session_catalog(request: Request):
    # Session ids were previously unguessable. Do not expose an enumerator to
    # the LAN, a cross-origin browser page, or another remote host.
    if (not request.client or request.client.host not in {"127.0.0.1","::1"}
            or request.url.hostname not in {"127.0.0.1","localhost","::1"}):
        raise HTTPException(403,"Lịch sử phiên chỉ khả dụng trên máy cục bộ.")
    origin=request.headers.get("origin")
    local_origin=f"{request.url.scheme}://{request.url.netloc}"
    if (origin and origin!=local_origin) or request.headers.get("sec-fetch-site") in {"cross-site","same-site"}:
        raise HTTPException(403,"Origin không hợp lệ.")


@router.get("/api/chat/sessions")
def api_chat_sessions(
    request: Request,response: Response,
    dataset: str=Query(default="AlphaminiEnglishAi",max_length=64,pattern=r"^[A-Za-z][A-Za-z0-9_.-]*$"),
    graph: str | None=Query(default=None,max_length=1024),
    library_source: str | None=Query(default=None,pattern=r"^[a-f0-9]{64}$"),
    limit: int=Query(default=100,ge=1,le=200)
):
    _require_local_session_catalog(request)
    response.headers["Cache-Control"]="no-store"
    return {"sessions":webdb.list_saved_chat_sessions(dataset=dataset,graph=graph,
            library_source=library_source,limit=limit,surface="web")}


@router.post("/api/chat/session")
def api_chat_new_session(body: ChatSessionScopeIn | None=None) -> dict[str, str]:
    """Create a new durable chat without deleting the previous conversation."""
    sid = uuid.uuid4().hex
    if body is None:
        webdb.ensure_chat_session(sid)  # existing API clients still work
    else:
        webdb.remember_chat_session(sid,**body.model_dump(),surface="web")
    return {"session_id": sid}
