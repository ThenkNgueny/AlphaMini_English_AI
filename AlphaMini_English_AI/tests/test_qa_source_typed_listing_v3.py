"""Regression for source-grounded NER/count/ranges on unscoped QA lists.

All tests are offline: no Fuseki writes and no external dictionary facts.
"""
from __future__ import annotations

from dataclasses import dataclass

import pytest

from src.question_answering.entity_linker import link_entities, detect_requested_count
from src.question_answering.intent_classifier import classify_intent
from src.question_answering.graph_scope import GraphIndex, BookIndex
from src.question_answering.service import ConversationContext
from src.question_answering.semantic_qa_v3 import SourceBackedV3QA
from src.question_answering.source_typed_listing_v3 import _typed_sparql

G3 = "urn:alphamini:kb-v3:source:" + "a" * 64
G4 = "urn:alphamini:kb-v3:source:" + "b" * 64


def _binding_row(**fields):
    return {name: {"type": "literal", "value": str(value)}
            for name, value in fields.items()}


class FakeFuseki:
    def __init__(self):
        self.queries = []

    def query(self, sparql):
        self.queries.append(sparql)
        if "SELECT DISTINCT ?g ?unitNum" in sparql:
            rows = []
            for graph in (G3, G4):
                if f"<{graph}>" not in sparql:
                    continue
                for n, start in ((1, 10), (2, 20), (3, 30)):
                    for lesson, p in ((1, start), (2, start + 2)):
                        rows.append(_binding_row(g=graph, unitNum=n, unitPage=start,
                                                 lessonNum=lesson, lessonPage=p))
            return {"results": {"bindings": rows}}
        if "SELECT DISTINCT ?g ?blockId" in sparql:
            rows = [
                (G3, 11, "vocabulary", "Hello and goodbye"),
                (G3, 12, "vocabulary", "hello"),
                (G3, 12, "vocabulary", "bye"),
                (G3, 14, "vocabulary", "apple"),
                (G3, 14, "vocabulary", "book"),
                (G3, 14, "vocabulary", "orange"),
                (G3, 14, "vocabulary", "hello"),
                (G3, 12, "grammar", "Where is your school?"),
                (G3, 12, "sentence_pattern", "How are you?"),
                (G4, 21, "vocabulary", "house"),
                (G4, 22, "grammar", "Where are you from?"),
            ]
            permitted = [
                item for item in rows
                if f"<{item[0]}>" in sparql
                and f'"{item[2]}"' in sparql
            ]
            # Implement just the scoped filtering the caller encoded so test
            # results don't depend on a live Fuseki server.
            import re
            scoped = []
            for graph, page, kind, label in permitted:
                conditions = re.findall(
                    r"\?g = <([^>]+)> && \?pageNum >= (\d+) && \?pageNum < (\d+)",
                    sparql,
                )
                if not any(g == graph and int(first) <= page < int(after)
                           for g, first, after in conditions):
                    continue
                scoped.append((graph, page, kind, label))
            return {"results": {"bindings": [
                _binding_row(g=g, pageNum=p, kind=k, label=label,
                             blockId=f"{g[-5:]}-page{p}-block{i}", pdf="source.pdf")
                for i, (g, p, k, label) in enumerate(scoped)
            ]}}
        raise AssertionError("Unexpected SPARQL: " + sparql[:250])


def _service():
    client = FakeFuseki()
    service = SourceBackedV3QA(fuseki_client=client, context=ConversationContext())
    service._index = GraphIndex(
        dataset_graphs=[G3, G4],
        dataset_books={
            G3: [BookIndex(uri="urn:book:3", grade=3, volume=1)],
            G4: [BookIndex(uri="urn:book:4", grade=4, volume=1)],
        },
    )
    return service, client


@pytest.mark.parametrize("question,expected_count,grade,unit", [
    ("Lấy 5 từ vựng?", 5, [], []),
    ("Cho tôi 5 cấu trúc ngữ pháp", 5, [], []),
    ("Lấy 12 mẫu câu Unit 3 lớp 4", 12, [4], [3]),
    ("Lấy 5 từ vựng lớp 3 tập 1", 5, [3], []),
    ("lớp 5 từ vựng", None, [5], []),
    ("Cho tôi từ vựng trang 20 lớp 4", None, [4], []),
])
def test_ner_distinguishes_result_count_from_grade_page_unit(question,expected_count,grade,unit):
    entities = link_entities(question)
    assert entities.requested_count == expected_count
    assert entities.grades == grade
    assert entities.units == unit


def test_unscoped_five_vocabulary_are_actual_distinct_source_blocks():
    service, client = _service()
    result = service.ask("Lấy 5 từ vựng?")
    assert result.intent.intent == "GET_VOCAB"
    assert result.error is None
    assert len(result.rows) == 5
    assert result.answer_text.startswith("5 từ vựng từ kho Global Success:")
    assert all(row["block"] and row["page"] and row["graph"] for row in result.rows)
    assert len({row["label"].casefold() for row in result.rows}) == 5
    # Prefer five real vocabulary headwords to OCR topic "Hello and goodbye".
    assert all(len(row["label"].split()) == 1 for row in result.rows)
    assert any("ex:sourceContentType ?kind" in q for q in client.queries)


def test_grammar_unscoped_does_not_return_no_plan_or_fake_rule():
    service, client = _service()
    result = service.ask("Cho tôi 5 cấu trúc ngữ pháp")
    assert result.intent.intent == "GET_GRAMMAR"
    assert result.error is None
    assert result.rows
    assert result.rows[0]["kind"] == "grammar"
    assert "Where is your school?" in result.answer_text
    assert "3/5" in result.answer_text  # only three matching source lines exist
    assert result.sparql_query and "GRAPH ?g" in result.sparql_query


def test_sentence_pattern_lists_only_source_type():
    service, _ = _service()
    result = service.ask("Cho 5 mẫu câu")
    assert result.intent.intent == "GET_SENTENCE"
    assert len(result.rows) == 1
    assert result.rows[0]["kind"] == "sentence_pattern"
    assert "mẫu câu" in result.answer_text


def test_ner_grade_volume_unit_and_lesson_are_enforced_in_sparql():
    service, _ = _service()
    result = service.ask("Cho tôi 5 cấu trúc ngữ pháp Unit 2 Lesson 2 lớp 4 tập 1")
    assert result.intent.intent == "GET_GRAMMAR"
    assert len(result.rows) == 1
    assert result.rows[0]["grade"] == "4"
    assert result.rows[0]["page"] == "22"
    assert G4 in result.sparql_query and G3 not in result.sparql_query
    assert "?pageNum >= 22" in result.sparql_query
    assert "?pageNum < 30" in result.sparql_query


def test_ner_explicit_page_limit_is_preserved():
    service, _ = _service()
    result = service.ask("Lấy 2 từ vựng trang 14 lớp 3 tập 1")
    assert result.intent.intent == "GET_VOCAB"
    assert len(result.rows) == 2
    assert {row["page"] for row in result.rows} == {"14"}
    assert "?pageNum >= 14" in result.sparql_query
    assert "?pageNum < 15" in result.sparql_query


def test_missing_grade6_or_ambiguous_lesson_never_falls_back_to_other_book():
    service, _ = _service()
    absent = service.ask("Cho tôi 5 từ vựng lớp 6")
    assert absent.error == "source_scope_not_found"
    assert absent.rows == []
    fresh, _ = _service()
    unclear = fresh.ask("Cho tôi 5 từ vựng Lesson 2")
    assert unclear.error == "ambiguous_lesson_scope"
    assert unclear.rows == []


def test_sparql_rejects_invalid_graph_range_and_not_user_interpolated():
    with pytest.raises(ValueError):
        _typed_sparql([("http://untrusted/graph", 1, 4)], ("vocabulary",), 20)
    with pytest.raises(ValueError):
        _typed_sparql([(G3, 4, 4)], ("vocabulary",), 20)


def test_quantity_over_limit_returns_explicit_error():
    service, _ = _service()
    result = service.ask("Lấy 100 từ vựng?")
    assert result.error == "requested_count_exceeds_limit"
    assert "tối đa 50" in result.answer_text


def test_no_match_does_not_invent_five_answers():
    service, _ = _service()
    result = service.ask("Lấy 5 từ vựng Unit 20 lớp 3 tập 1")
    assert result.error == "unit_source_bounds_not_found"
    assert result.rows == []


def test_pronunciation_word_entry_routing_unchanged():
    assert classify_intent("Từ book có phát âm là gì?").intent == "GET_WORD_PRONUNCIATION"

def test_all_quantifier_and_section_are_independent_of_grade_volume_numbers():
    cases=[
        ("Đưa ra tui toàn bộ cấu trúc ngữ pháp của lớp 5",True,1,[5],[]),
        ("Toàn bộ cấu trúc ngữ pháp lớp 5 phần 2",True,2,[5],[]),
        ("Give me all grammar patterns from grade 5 part 3",True,3,[5],[]),
        ("Lấy 5 cấu trúc ngữ pháp lớp 5",False,1,[5],[]),
        ("Give me all grammar structures grade five volume two",True,1,[5],[2]),
    ]
    for q,requested,part,grades,volumes in cases:
        ent=link_entities(q)
        assert ent.all_requested is requested,q
        assert ent.list_part==part,q
        assert ent.grades==grades,q
        assert ent.volumes==volumes,q
        assert classify_intent(q).intent=="GET_GRAMMAR"


@pytest.mark.parametrize("text,expected",[
    ("Did you swim?",True),
    ("When did you go to London?",True),
    ("A: What did your family do there?",True),
    ("B: Yes, I did. I walked there.",True),
    ("Hi Mai, where did your",False),
    ("Yes, I did. I swam",False),
    ("Did you",False),
    ("Listen and circle.7",False),
    ("1. A: Did you walk/ walked on the beach?",False),
    ("What did your family",False),
    ("I was in the (2)",False),
])
def test_grammar_source_mapping_rejects_incomplete_or_exercise_noise(text,expected):
    from src.question_answering.source_typed_listing_v3 import _grammar_complete_candidate
    assert _grammar_complete_candidate(text) is expected


def test_grade_wide_grammar_resets_stale_volume_unit_and_queries_both_books():
    service,client=_service()
    service._index.dataset_books={
        G3:[BookIndex(uri="urn:book:v1",grade=5,volume=1)],
        G4:[BookIndex(uri="urn:book:v2",grade=5,volume=2)],
    }
    service.context.grade=5
    service.context.volume=2
    service.context.unit=2
    result=service.ask("Đưa ra tui toàn bộ cấu trúc ngữ pháp của lớp 5")
    assert result.intent.intent=="GET_GRAMMAR"
    assert result.error is None
    assert {r["volume"] for r in result.rows}=={"1","2"}
    assert G3 in result.sparql_query and G4 in result.sparql_query
    assert service.context.volume is None
    assert service.context.unit is None
    assert result.entities.requested_count is None
    assert "chưa" in result.answer_text.casefold() or "Chưa" in result.answer_text
    assert "Gold" in result.answer_text


def test_all_grammar_candidates_paginate_with_stable_source_and_both_volumes():
    service,client=_service()
    service._index.dataset_books={
        G3:[BookIndex(uri="urn:book:v1",grade=5,volume=1)],
        G4:[BookIndex(uri="urn:book:v2",grade=5,volume=2)],
    }
    class ManyFake(FakeFuseki):
        def query(self,query):
            if "SELECT DISTINCT ?g ?blockId" in query:
                self.queries.append(query)
                result=[]
                for g in (G3,G4):
                    if f"<{g}>" not in query:
                        continue
                    for k in range(70):
                        result.append(_binding_row(
                            g=g, pageNum=21,kind="grammar",
                            label=f"Where did person {k} go in volume {1 if g==G3 else 2}?", 
                            blockId=f"{g[-5:]}-p0021-b{k:04d}",
                            pdf="source.pdf",
                        ))
                return {"results":{"bindings":result}}
            return super().query(query)
    service.fuseki=ManyFake()
    pages=[]
    for part,count in ((1,50),(2,50),(3,40)):
        result=service.ask(f"Toàn bộ cấu trúc ngữ pháp lớp 5 phần {part}")
        assert result.error is None
        assert len(result.rows)==count
        assert {r["volume"] for r in result.rows}=={"1","2"}
        assert "140" in result.answer_text
        assert "Gold" in result.answer_text
        pages.append({(r["graph"],r["block"]) for r in result.rows})
    assert not (pages[0]&pages[1] or pages[1]&pages[2] or pages[0]&pages[2])
    overflow=service.ask("Toàn bộ cấu trúc ngữ pháp lớp 5 phần 4")
    assert overflow.error=="source_list_part_out_of_range"
    assert not overflow.rows
    assert "Phần 4" in overflow.answer_text


def test_source_all_query_explicit_pdf_page_does_not_inherit_old_unit():
    service,_=_service()
    service.context.grade=3
    service.context.volume=1
    service.context.unit=3
    result=service.ask("Tất cả mẫu câu trang 12 lớp 3 tập 1")
    assert result.intent.intent=="GET_SENTENCE"
    assert result.entities.pages==[12]
    assert result.entities.units==[]
    assert service.context.unit is None
    # The fake graph fixture does not provide a page-content graph; scope
    # safety must hold even when no source page can be resolved.

