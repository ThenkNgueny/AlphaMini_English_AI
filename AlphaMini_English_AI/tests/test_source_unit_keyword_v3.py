"""Generic Unit-contains-word searches must never degrade to LIST_UNITS.

All examples are mock source evidence. No headword-specific production code.
"""
from types import SimpleNamespace

import pytest

from src.question_answering.source_unit_keyword_v3 import (
    UnitKeywordRequest, parse_unit_keyword_request, answer_unit_keyword_request,
)
from src.question_answering.service import ConversationContext

G3 = "urn:alphamini:kb-v3:source:" + "a" * 64
G4 = "urn:alphamini:kb-v3:source:" + "b" * 64

@pytest.mark.parametrize("question,expected", [
    ('Hãy tìm 10 unit có từ "to"', UnitKeywordRequest("to", 10)),
    ('Liệt kê 3 Unit chứa từ school trong sách lớp 5 tập 1',
     UnitKeywordRequest("school", 3, 5, 1)),
    ('Find 5 units containing the word teacher in grade 4 volume 2',
     UnitKeywordRequest("teacher", 5, 4, 2)),
])
def test_parse_typed_unit_keyword_request(question, expected):
    assert parse_unit_keyword_request(question) == expected


@pytest.mark.parametrize("question", [
    "Hãy liệt kê 10 unit",
    "Unit 5 có từ nào?",
    "Unit 5 có từ school không?",
])
def test_not_a_generic_keyword_unit_list(question):
    assert parse_unit_keyword_request(question) is None


class MockFuseki:
    def __init__(self):
        self.queries = []
    def query(self, query):
        self.queries.append(query)
        if "sourceContentType ?kind" in query:
            # Structural evidence from independent SourceBlocks: a true
            # header+footer on Unit starts, and Review between two Units.
            structure = []
            for graph, initial in ((G3, "a"), (G4, "b")):
                for page, num in ((7, 1), (14, 2)):
                    structure.extend([
                        (graph,page,"UNIT","heading",f"d{initial*20}-p{page:04d}-b0001"),
                        (graph,page,f"Unit {num} My topic {num}","other",
                         f"d{initial*20}-p{page:04d}-b0030"),
                    ])
                structure.append((graph,12,"Review 1","heading",
                                  f"d{initial*20}-p0012-b0001"))
            return {"results": {"bindings": [
                {"g":g, "pageNum":str(page), "label":label, "kind":kind,
                 "blockId":block}
                for g,page,label,kind,block in structure
            ]}}
        evidence = [
            (G3, 5, "Welcome to our book.", "d" + "a" * 20 + "-p0005-b0001"),
            (G3, 8, "We are going today.", "d" + "a" * 20 + "-p0008-b0001"),
            (G3, 9, "Listen to the new teacher.", "d" + "a" * 20 + "-p0009-b0001"),
            (G3, 10, "to, ln", "d" + "a" * 20 + "-p0010-b0001"),
            (G3, 11, "Would you like to play?", "d" + "a" * 20 + "-p0011-b0001"),
            (G3, 12, "We go to school.", "d" + "a" * 20 + "-p0012-b0002"),
            (G3, 13, "Would you like to sing?", "d" + "a" * 20 + "-p0013-b0002"),
            (G3, 18, "Go to the music room.", "d" + "a" * 20 + "-p0018-b0001"),
            (G4, 8, "Let's go to school.", "d" + "b" * 20 + "-p0008-b0001"),
            (G4, 18, "Please listen to me.", "d" + "b" * 20 + "-p0018-b0001"),
        ]
        return {"results": {"bindings": [
            {"g":g, "pageNum":str(p), "label":label, "blockId":block}
            for g,p,label,block in evidence
        ]}}


def _service():
    fuseki = MockFuseki()
    index = SimpleNamespace(
        dataset_graphs=[G3,G4],
        dataset_books={G3:[SimpleNamespace(grade=3,volume=1)],
                       G4:[SimpleNamespace(grade=4,volume=1)]},
    )
    context = ConversationContext()
    # Stale previous turn must NOT limit a new explicit unit-keyword search.
    context.lexical_grade = 5
    context.lexical_volume = 2
    return SimpleNamespace(
        context=context, fuseki=fuseki,
        _graph_index=lambda: index,
        _bindings_to_rows=lambda x:x,
    )


def test_distinct_source_units_with_exact_word_and_provenance(monkeypatch):
    monkeypatch.setattr(
        "src.question_answering.source_unit_keyword_v3._source_ranges",
        lambda _service, _graphs: {
            G3: [{"first":7,"number":1},
                 {"first":14,"number":2}],
            G4: [{"first":7,"number":1},
                 {"first":14,"number":2}],
        },
    )
    service = _service()
    question = 'Hãy tìm 10 unit có từ "to"'
    result = answer_unit_keyword_request(
        service, question, parse_unit_keyword_request(question)
    )
    assert result.error is None
    assert result.intent.intent == "FIND_UNITS_BY_WORD"
    assert len(result.rows) == 4
    assert {(r["grade"],r["volume"],r["unit_number"]) for r in result.rows} == {
        ("3","1","1"),("3","1","2"),("4","1","1"),("4","1","2")
    }
    assert all(r["graph"] in (G3,G4) and r["block"].startswith("d") for r in result.rows)
    assert all("today" not in r["label"] and "to, ln" not in r["label"] for r in result.rows)
    assert len(service.fuseki.queries) == 3
    assert "sourceContentType ?kind" in service.fuseki.queries[0]
    assert "FILTER(REGEX" in service.fuseki.queries[2]
    assert "VALUES ?g" in service.fuseki.queries[2]
    assert "Chỉ có 4/10" in result.answer_text


def test_explicit_grade_and_volume_scope_is_respected(monkeypatch):
    monkeypatch.setattr(
        "src.question_answering.source_unit_keyword_v3._source_ranges",
        lambda _service, graphs: {
            g:[{"first":7,"number":1},{"first":14,"number":2}]
            for g in graphs
        },
    )
    service = _service()
    result = answer_unit_keyword_request(
        service, "Find 3 units containing the word to in grade 4 volume 1",
        UnitKeywordRequest("to",3,grade=4,volume=1)
    )
    assert len(result.rows) == 2
    assert all(row["grade"] == "4" for row in result.rows)
    assert all(G3 not in query for query in service.fuseki.queries)
    assert all(G4 in query for query in service.fuseki.queries)


def test_invalid_or_missing_book_cannot_fabricate_results():
    service = _service()
    result = answer_unit_keyword_request(
        service, "Find 50 units containing the word to",
        UnitKeywordRequest("to",50),
    )
    assert result.error == "invalid_unit_keyword_count"
    assert not service.fuseki.queries
    result = answer_unit_keyword_request(
        service, "Find 2 units containing the word to in grade 9",
        UnitKeywordRequest("to",2,grade=9),
    )
    assert result.error == "source_scope_not_found"
    assert not service.fuseki.queries
