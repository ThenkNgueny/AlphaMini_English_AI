"""General semantic dialogue QA: typed frame/ontology deltas, not utterance regex.

The unit tests provide independent JSON semantic interpretations (as a real
language model would). No English word or Vietnamese question is matched in
this implementation. A configured model is mandatory for this route.
"""
from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace

import pytest
from rdflib import Dataset, Literal, Namespace, RDF, URIRef

from src.question_answering.graph_scope import CATALOGUE_GRAPH, GraphIndex
from src.question_answering.ontology_dynamic_qa import PlanningError, compile_dynamic_plan, OntologyRegistry
from src.question_answering.semantic_qa_v3 import SourceBackedV3QA
from src.question_answering.semantic_turn_v3 import (
    _vocabulary_frame, patch_ontology_plan, answer_semantic_turn,
)
from src.question_answering.service import ConversationContext
from src.web.chat_context_v3 import context_to_metadata, restore_chat_context

EX = Namespace("https://alphamini.edu.vn/ontology#")
RESOURCE = Namespace("https://alphamini.edu.vn/resource/")

PLAN = {
    "status": "query",
    "operation": "list",
    "nodes": [
        {"id": "book", "class": "Book", "scope": "catalogue"},
        {"id": "unit", "class": "Unit", "scope": "catalogue"},
    ],
    "edges": [{"from": "book", "property": "hasUnit", "to": "unit",
               "scope": "catalogue"}],
    "filters": [{"node": "unit", "property": "unitNumber",
                 "op": "eq", "value": 8}],
    "fields": [
        {"node": "unit", "property": "unitNumber", "as": "number"},
        {"node": "unit", "property": "labelEn", "as": "title"},
    ],
    "select": ["unit"],
    "limit": 20,
}


class MemoryFuseki:
    def __init__(self):
        self.dataset = Dataset()
        graph = self.dataset.graph(URIRef(CATALOGUE_GRAPH))
        graph.add((RESOURCE.Book, RDF.type, EX.Book))
        for number, title in [(8, "School subjects"),
                              (4, "Free time"),
                              (2, "Hobbies")]:
            uri = RESOURCE[f"Unit{number}"]
            graph.add((uri, RDF.type, EX.Unit))
            graph.add((RESOURCE.Book, EX.hasUnit, uri))
            graph.add((uri, EX.unitNumber, Literal(number)))
            graph.add((uri, EX.labelEn, Literal(title)))
        self.queries = []

    def query(self, sparql):
        self.queries.append(sparql)
        answer = self.dataset.query(sparql)
        names = [str(v) for v in answer.vars]
        return {"results": {"bindings": [
            {name: {"type": "uri" if isinstance(obj, URIRef) else "literal",
                    "value": str(obj)}
             for name, obj in zip(names, row) if obj is not None}
            for row in answer
        ]}}


def _service():
    service = SourceBackedV3QA(fuseki_client=MemoryFuseki(),
                              context=ConversationContext())
    service._index = GraphIndex(catalogue_graph=CATALOGUE_GRAPH)
    return service


def _batch(count=10):
    return [
        {"word": "forest" if i == 0 else f"flower{chr(96+i)}",
         "graph": "urn:alphamini:kb-v3:source:" + "a" * 64,
         "block": f"daaaaaaaa-p0044-b{i+1:04d}",
         "grade": "5", "volume": "2", "page": "44"}
        for i in range(count)
    ]


def test_plan_delta_replaces_only_updated_ontology_constraint():
    source = deepcopy(PLAN)
    patch = {
        "set_filters": [{"node": "unit", "property": "unitNumber",
                         "op": "eq", "value": 4}],
        "limit": 12,
    }
    result = patch_ontology_plan(source, patch)
    assert result["filters"] == patch["set_filters"]
    assert result["edges"] == PLAN["edges"]
    assert result["nodes"] == PLAN["nodes"]
    assert result["limit"] == 12
    assert source == PLAN
    sparql = compile_dynamic_plan(result, OntologyRegistry(),
                                  GraphIndex(catalogue_graph=CATALOGUE_GRAPH))[0]
    assert "FILTER(?f_0 = 4)" in sparql
    assert "FILTER(?f_0 = 8)" not in sparql


def test_delta_can_update_any_property_not_hardcoded_per_dimension():
    source = deepcopy(PLAN)
    source["filters"].append(
        {"node": "unit", "property": "labelEn",
         "op": "contains", "value": "subject"}
    )
    modified = patch_ontology_plan(source, {
        "set_filters": [{"node": "unit", "property": "labelEn",
                         "op": "prefix", "value": "Free"}],
        "operation": "count",
    })
    assert len(modified["filters"]) == 2
    assert modified["filters"][0]["value"] == 8
    assert modified["filters"][1]["value"] == "Free"
    sparql = compile_dynamic_plan(modified, OntologyRegistry(),
                                  GraphIndex(catalogue_graph=CATALOGUE_GRAPH))[0]
    assert "STRSTARTS" in sparql and "COUNT(DISTINCT ?unit)" in sparql


@pytest.mark.parametrize("patch", [
    {"set_filters": [{"node": "unit", "property": "inventedRelation",
                      "value": "x"}]},
    {"set_filters": [{"node": "unit", "property": "unitNumber",
                      "op": "INSERT DATA", "value": 2}]},
    {"set_filters": [{"node": "unit", "property": "unitNumber",
                      "value": 2}], "secret": "DROP ALL"},
    {"limit": 6000},
])
def test_malicious_or_unknown_patch_is_not_executable(patch):
    try:
        proposed = patch_ontology_plan(PLAN, patch)
    except PlanningError:
        return
    with pytest.raises(PlanningError):
        compile_dynamic_plan(proposed, OntologyRegistry(),
                             GraphIndex(catalogue_graph=CATALOGUE_GRAPH))


def test_no_previous_grounded_plan_cannot_be_modified():
    with pytest.raises(PlanningError):
        patch_ontology_plan(None, {"limit": 5})


def test_frame_merges_arbitrary_slots_from_grounded_previous_selection():
    ctx = ConversationContext(lexical_batch=_batch(),
                              lexical_count=10, lexical_initial="f",
                              lexical_filter_grade=5,
                              lexical_filter_volume=2)
    for updates, expected in [
        ({"initial": "a"}, (10, "a", 5, 2, "entry")),
        ({"count": 4}, (4, "f", 5, 2, "entry")),
        ({"grade": 4, "initial": "b"}, (10, "b", 4, 2, "entry")),
        ({"volume": None}, (10, "f", 5, None, "entry")),
        ({"mode": "previous", "facet": "pronunciation"},
         (10, "f", 5, 2, "pronunciation")),
        ({"mode": "next"}, (10, "f", 5, 2, "entry")),
    ]:
        request = _vocabulary_frame(
            {"inherit": True, "updates": updates}, ctx,
        )
        assert (request.count, request.initial, request.grade,
                request.volume, request.facet) == expected


def test_vocabulary_frame_not_inferred_from_absent_context():
    with pytest.raises(PlanningError):
        _vocabulary_frame({"inherit": True, "updates": {"initial": "a"}},
                          ConversationContext())


@pytest.mark.parametrize("updates", [
    {"initial": "ab"}, {"count": -1}, {"count": 100000},
    {"count": True}, {"grade": 7}, {"volume": -1},
    {"mode": "DELETE"}, {"facet": "unverified_answer"},
    {"words": ["invented_answer"]},
])
def test_semantic_slots_are_guarded(updates):
    with pytest.raises(PlanningError):
        _vocabulary_frame({"inherit": False, "updates": updates},
                          ConversationContext())


def test_full_ontology_query_followed_by_generic_attribute_delta(monkeypatch):
    from src.question_answering import ontology_dynamic_qa as dynamic
    outputs = [
        deepcopy(PLAN),
        {"route": "ontology", "status": "modify",
         "patch": {"set_filters": [{
             "node": "unit", "property": "unitNumber", "op": "eq", "value": 4
         }]}},
        {"route": "ontology", "status": "modify",
         "patch": {"set_filters": [{
             "node": "unit", "property": "unitNumber", "op": "eq", "value": 2
         }]}},
    ]
    monkeypatch.setattr(dynamic, "_model_response",
                        lambda *args: outputs.pop(0))
    service = _service()
    answers = [
        answer_semantic_turn(service, question)
        for question in ("Câu hỏi độc lập không theo mẫu cố định",
                         "Diễn đạt khác ở lượt tiếp",
                         "Thay một thuộc tính nữa")
    ]
    assert [answer.error for answer in answers] == [None, None, None]
    assert [answer.rows[0]["number"] for answer in answers] == ["8", "4", "2"]
    assert service.context.semantic_plan["filters"][0]["value"] == 2
    assert len(service.fuseki.queries) >= 3
    assert all(not any(token in q.upper() for token in ("INSERT DATA", "DROP ALL"))
               for q in service.fuseki.queries)


def test_session_rehydrates_safe_query_frame_for_new_web_request(monkeypatch):
    from src.question_answering import ontology_dynamic_qa as dynamic
    answers = iter([
        deepcopy(PLAN),
        {"route": "ontology", "status": "modify",
         "patch": {"set_filters": [{
             "node": "unit", "property": "unitNumber", "op": "eq", "value": 4,
         }]}},
    ])
    monkeypatch.setattr(dynamic, "_model_response", lambda *args: next(answers))
    first = _service()
    initial = answer_semantic_turn(first, "Bất kỳ cách diễn đạt nào")
    assert initial.error is None
    saved = context_to_metadata(first.context)
    assert saved["semantic_plan"]["filters"][0]["value"] == 8
    restored = restore_chat_context([
        {"role": "assistant", "meta": {
            "qa_context_v3": saved, "intent": "ONTOLOGY_DYNAMIC",
        }}
    ])
    second = _service()
    second.context = restored
    following = answer_semantic_turn(second, "Câu tiếp diễn không viết sẵn")
    assert following.error is None and following.rows[0]["number"] == "4"


def test_model_envelope_is_not_persisted_as_ontology_query(monkeypatch):
    from src.question_answering import ontology_dynamic_qa as dynamic
    structured = {**deepcopy(PLAN), "route": "ontology",
                  "explanation": "model rationale not graph facts"}
    monkeypatch.setattr(dynamic, "_model_response", lambda *args: structured)
    service = _service()
    answer = answer_semantic_turn(service, "Một câu hỏi theo ngôn ngữ tự nhiên")
    assert answer.error is None
    plan = service.context.semantic_plan
    assert plan is not None and plan["status"] == "query"
    assert "route" not in plan and "explanation" not in plan
    saved = context_to_metadata(service.context)
    assert saved["semantic_plan"] == plan
    restored = restore_chat_context([
        {"role": "assistant", "meta": {"qa_context_v3": saved}}
    ])
    assert restored.semantic_plan == plan


def test_stored_raw_sparql_and_invalid_plan_dropped_before_compilation():
    ctx = ConversationContext(semantic_plan=deepcopy(PLAN))
    state = context_to_metadata(ctx)
    assert state["semantic_plan"] is not None
    assert "DROP" not in str(state["semantic_plan"])
    state["semantic_plan"] = {"status": "query", "sparql": "DROP ALL"}
    recovered = restore_chat_context([{
        "role": "assistant", "meta": {"qa_context_v3": state}
    }])
    assert recovered.semantic_plan is None


def test_api_reports_real_understanding_mode_without_exposing_secrets(monkeypatch):
    from src.web.routes_chat import api_chat_understanding_status
    from src.question_answering import ontology_dynamic_qa

    monkeypatch.setattr(ontology_dynamic_qa, "semantic_model_enabled",
                        lambda: False)
    status = api_chat_understanding_status()
    assert status["engine"] == "rules_fallback"
    assert not status["model_configured"]
    assert status["read_only"]
    assert "chưa" in status["description"].lower()

    monkeypatch.setattr(ontology_dynamic_qa, "semantic_model_enabled",
                        lambda: True)
    configured = api_chat_understanding_status()
    assert configured["engine"] == "ontology_semantic_model"
    assert configured["model_configured"]
    # Local Ollama is probed even without explicit model environment variables.
    # A configured but unavailable model is reported as False, not silently
    # treated as connected or as an unknown status.
    assert configured["model_connected"] in (None, False)
    assert "api_key" not in str(configured).lower()


def test_dialogue_declines_unconfigured_or_unsupported_ontology_action(monkeypatch):
    from src.question_answering import ontology_dynamic_qa as dynamic
    monkeypatch.setattr(dynamic, "_model_response",
                        lambda *args: {
                            "route": "ontology", "status": "modify",
                            "patch": {"set_filters": [
                                {"node": "n", "property": "labelEn",
                                 "op": "eq", "value": "unverified"}]},
                        })
    service = _service()
    answer = answer_semantic_turn(service, "Câu hỏi không có context")
    assert answer.error == "semantic_plan_invalid"
    assert not answer.rows
    assert service.context.semantic_plan is None


def test_configured_model_precedes_legacy_phrase_dispatch(monkeypatch):
    from src.question_answering import ontology_dynamic_qa, semantic_turn_v3
    monkeypatch.setattr(ontology_dynamic_qa, "semantic_model_enabled", lambda: True)
    observed = []
    def fake_understanding(service, question):
        observed.append(question)
        return SimpleNamespace(intent=SimpleNamespace(intent="SENTINEL"))
    monkeypatch.setattr(semantic_turn_v3, "answer_semantic_turn", fake_understanding)
    service = _service()
    for question in ("Lấy 10 từ vựng", "Từ khác",
                     "Unit 8 lớp 5", "Một lời hỏi chưa từng gặp"):
        assert service.ask(question).intent.intent == "SENTINEL"
    assert len(observed) == 4
