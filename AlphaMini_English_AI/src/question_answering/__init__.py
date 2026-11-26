"""Question Answering domain — Phase 5 (Spec §18), PHASE 20.

Layer chinh:
- intent_classifier.py  : cau hoi -> IntentDecision (rule-based, action-first)
- entity_linker.py      : cau hoi -> EntityLinkingResult (grade, volume, unit,
                          lesson, page, content type, scope)
- graph_scope.py        : cau hoi + KB index -> named graphs de truy van
- query_planner.py      : Intent + Entities -> PlannedQuery (SPARQL template)
- answer_builder.py     : retrieved rows -> cau tra loi co bang chung
- service.py            : QAService facade (orchestrates)

Thiet ke theo spec §18:
    Question NLP
    -> Intent + Entity Linking
    -> Query Planner
    -> Fuseki Query
    -> Evidence
    -> Answer Generator
    -> TEXT OUTPUT
"""
from .answer_builder import (
    AnswerSection,
    build_book_answer,
    build_content_answer,
    build_page_answer,
    build_unit_answer,
)
from .entity_linker import (
    EntityLinkingResult,
    detect_content_types,
    detect_scope,
    link_entities,
)
from .graph_scope import (
    BookIndex,
    GraphIndex,
    ScopeResolution,
    build_graph_index,
    resolve_scope,
)
from .intent_classifier import UNKNOWN, IntentDecision, classify_intent
from .query_planner import PlannedQuery, plan
from .service import ConversationContext, QAResult, QAService
from .hybrid_service import HybridEvidence, HybridQAService, HybridResult

__all__ = [
    # intent
    "IntentDecision",
    "UNKNOWN",
    "classify_intent",
    # entity
    "EntityLinkingResult",
    "link_entities",
    "detect_content_types",
    "detect_scope",
    # graph scope
    "BookIndex",
    "GraphIndex",
    "ScopeResolution",
    "build_graph_index",
    "resolve_scope",
    # planner
    "PlannedQuery",
    "plan",
    # answer
    "AnswerSection",
    "build_book_answer",
    "build_page_answer",
    "build_unit_answer",
    "build_content_answer",
    # service
    "ConversationContext",
    "QAService",
    "QAResult",
    "AnswerEvidence",
    # hybrid (Phase 8)
    "HybridQAService",
    "HybridResult",
    "HybridEvidence",
]
