"""Offline contract tests for ontology-grounded, dynamic, read-only QA."""
from __future__ import annotations

from copy import deepcopy
import re
from urllib.error import URLError

import pytest
from rdflib import Dataset, Literal, Namespace, RDF, RDFS, URIRef

from src.question_answering.graph_scope import CATALOGUE_GRAPH, GraphIndex
from src.question_answering.ontology_dynamic_qa import (
    OntologyRegistry, PlanningError, answer_dynamic, compile_dynamic_plan,
    semantic_model_enabled,
)
from src.question_answering.semantic_qa_v3 import SourceBackedV3QA
from src.question_answering.service import ConversationContext

EX = Namespace("https://alphamini.edu.vn/ontology#")
RESOURCE = Namespace("https://alphamini.edu.vn/resource/")

PLAN = {
    "status": "query", "operation": "list",
    "nodes": [
        {"id": "book", "class": "Book", "scope": "catalogue"},
        {"id": "unit", "class": "Unit", "scope": "catalogue"},
    ],
    "edges": [{"from": "book", "property": "hasUnit", "to": "unit"}],
    "filters": [{"node": "unit", "property": "unitNumber", "op": "eq", "value": 8}],
    "fields": [
        {"node": "unit", "property": "unitNumber", "as": "number"},
        {"node": "unit", "property": "labelEn", "as": "title"},
    ],
    "select": ["unit"], "limit": 20,
}


@pytest.fixture
def schema():
    return OntologyRegistry()


@pytest.fixture
def index():
    return GraphIndex(catalogue_graph=CATALOGUE_GRAPH)


def test_registry_uses_real_turtle_classes_and_predicates(schema):
    assert "Unit" in schema.classes and "Book" in schema.classes
    assert schema.objects["hasUnit"].domain == "Book"
    assert schema.objects["hasUnit"].range == "Unit"
    assert schema.datatypes["unitNumber"].domain == "Unit"


def test_compiler_builds_join_from_structured_semantics(schema, index):
    query, scopes, meta = compile_dynamic_plan(PLAN, schema, index)
    assert "GRAPH ?g_catalogue { ?book ex:hasUnit ?unit . }" in query
    assert "?unit ex:unitNumber ?f_0" in query
    assert "?unit ex:labelEn ?title" in query
    assert "LIMIT 20" in query
    assert scopes == ["catalogue"]
    assert meta["filters"] == [("unitNumber", 8)]
    assert "SELECT DISTINCT" in query


def test_same_query_structure_can_be_reused_for_unseen_values(schema, index):
    a = compile_dynamic_plan(PLAN, schema, index)[0]
    b = deepcopy(PLAN)
    b["filters"][0]["value"] = 17
    out = compile_dynamic_plan(b, schema, index)[0]
    assert "FILTER(?f_0 = 8)" in a
    assert "FILTER(?f_0 = 17)" in out
    assert a != out


def test_multi_hop_semantic_composition_without_question_templates(schema, index):
    plan = {
        "status": "query", "operation": "count",
        "nodes": [
            {"id": "b", "class": "Book", "scope": "catalogue"},
            {"id": "u", "class": "Unit", "scope": "catalogue"},
            {"id": "l", "class": "Lesson", "scope": "catalogue"},
        ],
        "edges": [
            {"from": "b", "property": "hasUnit", "to": "u"},
            {"from": "u", "property": "hasLesson", "to": "l"},
        ],
        "filters": [{"node": "u", "property": "unitNumber", "value": 4}],
        "select": ["l"],
    }
    query, _, _ = compile_dynamic_plan(plan, schema, index)
    assert "COUNT(DISTINCT ?l)" in query
    assert "?b ex:hasUnit ?u" in query
    assert "?u ex:hasLesson ?l" in query


@pytest.mark.parametrize("change", [
    lambda p: p["nodes"][1].update({"class": "InventedUnit"}),
    lambda p: p["edges"][0].update({"property": "fictionalRelation"}),
    lambda p: p["edges"][0].update({"property": "hasQuestion"}),
    lambda p: p["nodes"][0].update({"scope": "http://evil.invalid/graph"}),
    lambda p: p.update({"operation": "UPDATE"}),
    lambda p: p.update({"limit": 999999}),
    lambda p: p["filters"][0].update({"op": "regex"}),
    lambda p: p["fields"][0].update({"as": "item ) } DELETE WHERE"}),
])
def test_untrusted_plans_cannot_introduce_unknown_terms_mutations_or_scopes(schema, index, change):
    plan = deepcopy(PLAN)
    change(plan)
    with pytest.raises(PlanningError):
        compile_dynamic_plan(plan, schema, index)


def test_user_literal_is_escaped_not_compiled_as_an_operator(schema, index):
    plan = deepcopy(PLAN)
    plan["filters"][0] = {
        "node": "unit", "property": "labelEn",
        "op": "contains", "value": 'X") } DELETE WHERE { ?s ?p ?o } #'
    }
    query = compile_dynamic_plan(plan, schema, index)[0]
    assert r'X\")' in query
    assert query.count("GRAPH ?g_catalogue {") >= 3
    # The dangerous text remains inside a quoted string literal.
    assert re.search(r'CONTAINS\(LCASE\(STR\(\?f_0\)\), LCASE\("X\\\"\)', query)


class InMemoryFuseki:
    def __init__(self):
        self.dataset = Dataset()
        graph = self.dataset.graph(URIRef(CATALOGUE_GRAPH))
        graph.add((RESOURCE.Book, RDF.type, EX.Book))
        graph.add((RESOURCE.Unit8, RDF.type, EX.Unit))
        graph.add((RESOURCE.Book, EX.hasUnit, RESOURCE.Unit8))
        graph.add((RESOURCE.Unit8, EX.unitNumber, Literal(8)))
        graph.add((RESOURCE.Unit8, EX.labelEn, Literal("School subjects")))
        self.queries = []

    def query(self, sparql):
        self.queries.append(sparql)
        answer = self.dataset.query(sparql)
        variables = [str(v) for v in answer.vars]
        return {"results": {"bindings": [
            {var: {"type": "uri" if isinstance(value, URIRef) else "literal",
                   "value": str(value)}
             for var, value in zip(variables, row) if value is not None}
            for row in answer
        ]}}


def test_end_to_end_dynamic_plan_queries_real_rdf_and_proves_source(schema):
    client = InMemoryFuseki()
    service = SourceBackedV3QA(fuseki_client=client, context=ConversationContext())
    service._index = GraphIndex(catalogue_graph=CATALOGUE_GRAPH)
    answer = answer_dynamic(service, "Tìm Unit 8", proposed=PLAN)
    assert answer.error is None
    assert len(answer.rows) == 1
    assert answer.rows[0]["number"] == "8"
    assert "School subjects" in answer.answer_text
    assert CATALOGUE_GRAPH in answer.answer_text
    assert answer.planned.template_id == "ontology_dynamic_compiled"
    assert not any("INSERT" in q or "DELETE" in q for q in client.queries)


def test_model_cannot_silently_drop_explicit_unit(schema):
    client = InMemoryFuseki()
    service = SourceBackedV3QA(fuseki_client=client, context=ConversationContext())
    service._index = GraphIndex(catalogue_graph=CATALOGUE_GRAPH)
    plan = deepcopy(PLAN)
    plan["filters"] = []
    answer = answer_dynamic(service, "Tìm Unit 8", proposed=plan)
    assert answer.error == "semantic_plan_invalid"
    assert "unit" in answer.answer_text.lower()


def test_model_can_abstain_without_running_sparql():
    client = InMemoryFuseki()
    service = SourceBackedV3QA(fuseki_client=client, context=ConversationContext())
    service._index = GraphIndex(catalogue_graph=CATALOGUE_GRAPH)
    answer = answer_dynamic(service, "Hãy phân tích ảnh trên trang sách",
                            proposed={"status": "unsupported", "explanation": "Ontology only covers text"})
    assert answer.error == "semantic_plan_unsupported"
    # Schema introspection is read-only and allowed; no content retrieval runs.
    assert all("?term" in statement for statement in client.queries)


def test_legacy_qa_remains_default_without_model_configuration(monkeypatch):
    monkeypatch.delenv("ALPHAMINI_NL2SPARQL_MODEL", raising=False)
    monkeypatch.delenv("ALPHAMINI_NL2SPARQL_BASE_URL", raising=False)
    assert not semantic_model_enabled()
    from src.question_answering.question_understanding_v3 import analyze_question
    assert analyze_question("Bài tập Unit 8 lớp 5 tập 1").route in {
        "source_coursework", "source_page_exercises", "semantic_evidence"
    }


def test_dynamic_model_route_is_invoked_when_configured(monkeypatch):
    monkeypatch.setenv("ALPHAMINI_NL2SPARQL_MODEL", "my-nlu-model")
    monkeypatch.setenv("ALPHAMINI_NL2SPARQL_BASE_URL", "http://127.0.0.1:11434/v1")
    from src.question_answering import ontology_dynamic_qa
    monkeypatch.setattr(ontology_dynamic_qa, "_model_response",
                        lambda *args: deepcopy(PLAN))
    service = SourceBackedV3QA(fuseki_client=InMemoryFuseki(),
                              context=ConversationContext())
    service._index = GraphIndex(catalogue_graph=CATALOGUE_GRAPH)
    answer = service.ask("Tìm Unit 8")
    assert answer.error is None
    assert answer.planned.template_id == "ontology_dynamic_compiled"


def test_grade_volume_selects_only_matching_published_source_graph(schema):
    from src.question_answering.graph_scope import BookIndex
    g_a = "urn:alphamini:kb-v3:source:" + "a" * 64
    g_b = "urn:alphamini:kb-v3:source:" + "b" * 64
    indexed = GraphIndex(
        catalogue_graph=CATALOGUE_GRAPH,
        dataset_graphs=[g_a, g_b],
        dataset_books={
            g_a: [BookIndex(uri=str(RESOURCE.BookA), grade=5, volume=1)],
            g_b: [BookIndex(uri=str(RESOURCE.BookB), grade=5, volume=2)],
        },
    )
    plan = {
        "status": "query",
        "nodes": [{"id": "unit", "class": "Unit", "scope": "source"}],
        "filters": [{"node": "unit", "property": "unitNumber", "value": 8}],
        "select": ["unit"],
    }
    query, scopes, _ = compile_dynamic_plan(plan, schema, indexed, grade=5, volume=1)
    assert scopes == ["source"]
    assert "<" + g_a + ">" in query
    assert "<" + g_b + ">" not in query
    with pytest.raises(PlanningError, match="No indexed named graphs"):
        compile_dynamic_plan(plan, schema, indexed, grade=6, volume=1)


def test_page_number_property_can_read_actual_sourcepage_usage(schema, index):
    # RDFS domain induces additional types; it is not a closed-world ban.
    plan = {
        "status": "query",
        "nodes": [{"id": "page", "class": "SourcePage", "scope": "source"}],
        "filters": [{"node": "page", "property": "pageNumber", "value": 38}],
        "select": ["page"],
    }
    query = compile_dynamic_plan(
        plan, schema, GraphIndex(dataset_graphs=["urn:alphamini:kb-v3:source:" + "a" * 64])
    )[0]
    assert "?page ex:pageNumber ?f_0" in query
    assert "FILTER(?f_0 = 38)" in query


def test_schema_profile_distinguishes_catalogue_and_source_graphs():
    from src.question_answering.ontology_dynamic_qa import _observed_profile
    from src.question_answering.graph_scope import BookIndex
    src = "urn:alphamini:kb-v3:source:" + "a" * 64
    idx = GraphIndex(
        catalogue_graph=CATALOGUE_GRAPH,
        dataset_graphs=[src],
        dataset_books={src: [BookIndex(uri=str(RESOURCE.Book), grade=5, volume=1)]},
    )
    class DummyClient:
        def query(self, query):
            if "a ?term" in query:
                kind = "SourceDataset" if "<" + CATALOGUE_GRAPH + ">" in query else "Unit"
            else:
                kind = "volumeIndex" if "<" + CATALOGUE_GRAPH + ">" in query else "unitNumber"
            return {"results": {"bindings": [
                {"term": {"value": str(EX[kind])}}
            ]}}
    result = _observed_profile(DummyClient(), idx)
    assert result["catalogue"]["classes"] == ["SourceDataset"]
    assert result["source"]["classes"] == ["Unit"]


def test_openai_compatible_planner_adapter_accepts_structured_json(monkeypatch, schema, index):
    import json
    from src.question_answering import ontology_dynamic_qa as dynamic
    monkeypatch.setenv("ALPHAMINI_NL2SPARQL_MODEL", "mock-model")
    monkeypatch.setenv("ALPHAMINI_NL2SPARQL_BASE_URL", "http://127.0.0.1:11434/v1")
    monkeypatch.delenv("ALPHAMINI_NL2SPARQL_API_KEY", raising=False)
    captured = {}
    class FakeHTTP:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return None
        def read(self, count):
            return json.dumps({"choices": [{"message": {
                "content": json.dumps(PLAN)
            }}]}).encode("utf-8")
    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        return FakeHTTP()
    monkeypatch.setattr(dynamic, "urlopen", fake_urlopen)
    planned = dynamic._model_response(
        "Show Unit 8", schema, index, ConversationContext(), client=None
    )
    assert planned == PLAN
    assert captured["url"] == "http://127.0.0.1:11434/v1/chat/completions"
    assert captured["payload"]["model"] == "mock-model"
    assert captured["payload"]["response_format"]["type"] == "json_object"
    assert "ontology_schema" in json.loads(
        captured["payload"]["messages"][1]["content"]
    )


def test_planner_rejects_unencrypted_remote_model_endpoint(monkeypatch, schema, index):
    from src.question_answering.ontology_dynamic_qa import _model_response
    monkeypatch.setenv("ALPHAMINI_NL2SPARQL_MODEL", "model")
    monkeypatch.setenv("ALPHAMINI_NL2SPARQL_BASE_URL", "http://remote.example/v1")
    with pytest.raises(PlanningError, match="HTTPS"):
        _model_response("List units", schema, index, ConversationContext())
