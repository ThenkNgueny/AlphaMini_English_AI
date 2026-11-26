"""General conversational semantic planner front-end.

One model interprets utterances into a small typed *change of meaning* rather
than matching a library of user sentences. The executor never runs model SPARQL:
it checks ontology terms, bound graph scopes and source-backed operations.

This module is only active when an actual semantic model is configured.
Otherwise the existing deterministic QA routes remain available as a limited
fallback (NOT represented as full natural-language understanding).
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from .entity_linker import link_entities
from .intent_classifier import IntentDecision
from . import ontology_dynamic_qa as dynamic_planner
from .ontology_dynamic_qa import (
    OntologyRegistry, PlanningError, answer_dynamic,
)
from .service import QAResult
from .vocabulary_sequence_v3 import VocabRequest, answer_vocabulary_sequence

_VOCAB_FIELDS = frozenset({
    "mode", "count", "initial", "grade", "volume", "facet",
    "books_count", "by_grade",
})
_VOCAB_MODES = frozenset({"sample", "next", "previous", "referent"})
_VOCAB_FACETS = frozenset({"entry", "meaning", "pronunciation"})
_PLAN_PATCH_FIELDS = frozenset({
    "set_filters", "remove_filters", "operation", "limit",
    "select", "fields",
})


def _error(service: Any, question: str, message: str, error: str) -> QAResult:
    return QAResult(
        question=question,
        intent=IntentDecision(
            "SEMANTIC_UNDERSTANDING", 0.0, "semantic interpretation not grounded",
            action="clarify", content_type="knowledge",
        ),
        entities=link_entities(question),
        planned=None, sparql_query=None, rows=[], answer_text=message,
        error=error, context=service.context,
    )


def _valid_int(value: object, minimum: int, maximum: int,
               *, allow_none: bool = True) -> int | None:
    if value is None and allow_none:
        return None
    if type(value) is not int or not minimum <= value <= maximum:
        raise PlanningError("Invalid numerical semantic constraint")
    return value


def _vocabulary_frame(output: dict[str, Any], context: Any) -> VocabRequest:
    """Merge semantic *slots* instead of writing rules for each expression.

    A model may change any subset: topic, facet, letter, quantity or book.
    Missing slots inherit only from the previous grounded vocabulary task.
    """
    updates = output.get("updates")
    if not isinstance(updates, dict) or set(updates) - _VOCAB_FIELDS:
        raise PlanningError("Invalid typed vocabulary semantic update")
    inherit = output.get("inherit", False)
    if type(inherit) is not bool:
        raise PlanningError("Invalid semantic inheritance flag")

    batch = list(getattr(context, "lexical_batch", []) or [])
    if inherit and not batch:
        raise PlanningError("No verified vocabulary discourse context")
    base: dict[str, Any] = {
        "mode": "sample", "count": 10, "initial": None,
        "grade": None, "volume": None,
        "facet": "entry", "books_count": None, "by_grade": False,
    }
    if inherit:
        base.update({
            "count": (getattr(context, "lexical_count", None)
                      or len(batch)),
            "initial": getattr(context, "lexical_initial", None),
            "grade": getattr(context, "lexical_filter_grade", None),
            "volume": getattr(context, "lexical_filter_volume", None),
        })
    base.update(updates)
    mode = base["mode"]
    if mode not in _VOCAB_MODES:
        raise PlanningError("Unknown vocabulary selection operation")
    facet = base["facet"]
    if facet not in _VOCAB_FACETS:
        raise PlanningError("Unknown vocabulary answer attribute")
    if mode in {"previous", "referent"} and not batch:
        raise PlanningError("No verified earlier vocabulary batch")
    if type(base["by_grade"]) is not bool:
        raise PlanningError("Invalid book-grouping constraint")
    initial = base["initial"]
    if initial is not None:
        if (not isinstance(initial, str) or len(initial) != 1
                or not initial.isascii() or not initial.isalpha()):
            raise PlanningError("Initial letter must be one English letter")
        initial = initial.lower()

    return VocabRequest(
        mode=mode,
        count=_valid_int(base["count"], 1, 40, allow_none=False),
        facet=facet,
        initial=initial,
        grade=_valid_int(base["grade"], 1, 5),
        volume=_valid_int(base["volume"], 1, 2),
        books_count=_valid_int(base["books_count"], 1, 8),
        by_grade=base["by_grade"],
    )


def _filter_identity(item: dict[str, Any]) -> tuple[str, str]:
    """Identify the ontology property, not the surface wording of a question."""
    return (item.get("node"), item.get("property"))


def patch_ontology_plan(previous: dict[str, Any] | None,
                        patch: dict[str, Any]) -> dict[str, Any]:
    """Safely modify the previous typed KG query with a generic delta.

    No word lists, intents or question templates are embedded here.
    Nodes/edges are inherited intact; replacing a relation requires a new
    full model plan. The ontology compiler revalidates every updated property.
    """
    if not isinstance(previous, dict) or previous.get("status") != "query":
        raise PlanningError("No earlier grounded graph query to update")
    if not isinstance(patch, dict) or set(patch) - _PLAN_PATCH_FIELDS:
        raise PlanningError("Malformed ontology query change")
    if len(str(patch)) > 12000:
        raise PlanningError("Ontology patch too large")

    plan = deepcopy(previous)
    existing = plan.get("filters", [])
    if not isinstance(existing, list):
        raise PlanningError("Earlier semantic filters are invalid")
    remove = patch.get("remove_filters", [])
    change = patch.get("set_filters", [])
    if not isinstance(remove, list) or not isinstance(change, list):
        raise PlanningError("Malformed attribute changes")
    if len(remove) > 14 or len(change) > 14:
        raise PlanningError("Too many attribute changes")
    for item in (*remove, *change):
        if (not isinstance(item, dict) or
                not isinstance(item.get("node"), str) or
                not isinstance(item.get("property"), str)):
            raise PlanningError("Missing typed ontology filter identity")

    # Replacement is by (node, ontology property): a modified value cannot
    # accidentally be ADDED alongside the stale value.
    changed = {_filter_identity(item) for item in (*remove, *change)}
    remaining = [item for item in existing if _filter_identity(item) not in changed]
    remaining.extend(deepcopy(change))
    if len(remaining) > 14:
        raise PlanningError("Too many total attribute constraints")
    plan["filters"] = remaining

    for key in ("operation", "limit", "select", "fields"):
        if key in patch:
            plan[key] = deepcopy(patch[key])
    plan["status"] = "query"
    return plan


def _ontology_plan(output: dict[str, Any], context: Any) -> dict[str, Any]:
    if output.get("status") == "modify":
        return patch_ontology_plan(
            getattr(context, "semantic_plan", None),
            output.get("patch"),
        )
    if "plan" in output:
        plan = output["plan"]
        if not isinstance(plan, dict):
            raise PlanningError("Invalid ontology query plan")
        return plan
    # The language model may include envelope metadata (route/explanation)
    # alongside the typed ontology fields. Strip it BEFORE persistence so the
    # next turn can safely rehydrate exactly this compiled query structure.
    permitted = {
        "status", "operation", "nodes", "edges", "filters",
        "fields", "select", "comparisons", "limit",
    }
    return {key: deepcopy(value) for key, value in output.items()
            if key in permitted}


def answer_semantic_turn(service: Any, question: str) -> QAResult:
    """Interpret every turn through the SAME configured semantic model.

    The model returns either a typed source vocabulary operation or a
    graph-query plan/patch; the trusted executors still own all evidence.
    """
    try:
        index = service._graph_index()
        schema = OntologyRegistry()
        schema.add_live_evidence_terms(service.fuseki)
        output = dynamic_planner._model_response(
            question, schema, index, service.context, service.fuseki,
        )
        # A validated JSON response was returned by the configured model.
        # Distinguish this from 'model enabled' and 'model call attempted'.
        if getattr(service, "qwen3_called", False):
            service.qwen3_used = True
        status = output.get("status")
        if status in ("clarify", "unsupported"):
            detail = str(output.get("explanation") or "Chưa đủ thông tin để truy vấn.")[:350]
            return _error(service, question,
                          "Cần làm rõ yêu cầu: " + detail,
                          "semantic_" + status)

        if output.get("route") == "vocabulary":
            if status != "query":
                raise PlanningError("Unknown vocabulary planning status")
            request = _vocabulary_frame(output, service.context)
            answer = answer_vocabulary_sequence(service, question, request)
            if answer.error is None and service.context is not None:
                # A new topic invalidates a stale previous KG query.
                service.context.semantic_plan = None
            return answer

        if output.get("route", "ontology") != "ontology":
            raise PlanningError("No grounded semantic executor for that operation")

        plan = _ontology_plan(output, service.context)
        answer = answer_dynamic(service, question, proposed=plan)
        if (answer.error in (None, "no_grounded_rows")
                and answer.sparql_query is not None
                and service.context is not None):
            # This is a validated, EXECUTED graph query plan, not model prose.
            service.context.semantic_plan = deepcopy(plan)
        return answer
    except PlanningError as exc:
        return _error(service, question,
                      "Không thể lập kế hoạch truy vấn có căn cứ: " + str(exc),
                      "semantic_plan_invalid")
    except Exception:
        return _error(service, question,
                      "Bộ hiểu ngữ nghĩa chưa sẵn sàng. Hãy kiểm tra kết nối "
                      "mô hình và kho Fuseki trước khi tiếp tục.",
                      "semantic_model_unavailable")
