"""Cross-grade random sampling and source-friendly Unit answer regression tests.

These tests do not need network or Fuseki production writes.
"""
from __future__ import annotations

from collections import Counter
from types import SimpleNamespace

import pytest

from src.question_answering.graph_scope import BookIndex, GraphIndex
from src.question_answering.random_exercises_v3 import (
    _clean_instruction, _translation, answer_random_exercises, parse_sample_request,
)
from src.question_answering.answer_builder import build_unit_answer
from src.question_answering.semantic_qa_v3 import SourceBackedV3QA
from src.question_answering.service import ConversationContext

SOURCE = "urn:alphamini:kb-v3:source:"


@pytest.mark.parametrize("question", [
    "Lấy 5 bài tập ngẫu nhiên từ trong 5 lớp",
    "Hãy chọn ngẫu nhiên 5 bài tập từ 5 khối",
    "5 random exercises from grades 1 to 5",
    "Cho 5 bài tập bất kỳ từ lớp 1 đến lớp 5",
])
def test_random_exercises_across_all_five_grades(question):
    r = parse_sample_request(question)
    assert r is not None
    assert r.count == 5
    assert r.grades == (1, 2, 3, 4, 5)


def test_random_request_does_not_hijack_normal_unit_queries():
    assert parse_sample_request("Unit 5 của sách lớp 5") is None
    assert parse_sample_request("Bài tập trang 38 lớp 5 tập 2") is None


@pytest.mark.parametrize("text", [
    "1.", "(10)", "4. b", "1. Peter wants to", "let's", "Look! I can see",
    "Listen and tick.2", "Write", "7. They visited a",
])
def test_broken_ocr_is_not_treated_as_a_complete_task(text):
    assert _clean_instruction(text) is None


def test_literally_sourced_instruction_is_preserved_and_translated():
    assert _clean_instruction("Read and match.") == "Read and match."
    assert _translation("Read and match.") == "Đọc và nối"
    assert _translation("Look, complete and read.") == "Quan sát và hoàn thành và đọc"


class CorpusStub:
    def __init__(self, missing_grade=None):
        self.index = GraphIndex()
        self.missing_grade = missing_grade
        self.items = {}
        for grade in range(1, 6):
            if grade == missing_grade:
                continue
            graph = SOURCE + str(grade) * 64
            self.index.dataset_graphs.append(graph)
            self.index.dataset_books[graph] = [
                BookIndex(uri="urn:Book" + str(grade), grade=grade, volume=1)
            ]
            self.items[graph] = [
                {"src": graph, "page": "10", "blockId": f"b{grade}a",
                 "kind": "instruction", "text": "Read and match.",
                 "grade": str(grade), "vol": "1"},
                {"src": graph, "page": "10", "blockId": f"b{grade}a1",
                 "kind": "example_sentence", "text": "1. What is your favourite subject?",
                 "grade": str(grade), "vol": "1"},
                {"src": graph, "page": "10", "blockId": f"b{grade}a2",
                 "kind": "example_sentence", "text": "a. My favourite subject is English.",
                 "grade": str(grade), "vol": "1"},
                {"src": graph, "page": "11", "blockId": f"b{grade}b",
                 "kind": "instruction", "text": "Look and write.",
                 "grade": str(grade), "vol": "1"},
                {"src": graph, "page": "11", "blockId": f"b{grade}b1",
                 "kind": "example_sentence", "text": "1. Where is your school located?",
                 "grade": str(grade), "vol": "1"},
                {"src": graph, "page": "11", "blockId": f"b{grade}b2",
                 "kind": "example_sentence", "text": "2. My school is in the city.",
                 "grade": str(grade), "vol": "1"},
                {"src": graph, "page": "12", "blockId": f"b{grade}c",
                 "kind": "exercise", "text": "1.", "grade": str(grade), "vol": "1"},
            ]
        self.queries = []

    def query(self, sparql):
        self.queries.append(sparql)
        if "SELECT ?src ?blockId" in sparql:
            graph = next((g for g in self.items if f"<{g}>" in sparql), "")
            rows = self.items.get(graph, [])
        elif "SELECT ?g ?blockId" in sparql:
            import re
            graph = next((g for g in self.items if f"<{g}>" in sparql), "")
            found = re.search(r"FILTER \(\?pageNum = (\d+)\)", sparql)
            page = found.group(1) if found else "10"
            rows = [
                {"g": graph, "blockId": x["blockId"], "label": x["text"],
                 "sourceKind": x["kind"], "pageNum": page}
                for x in self.items.get(graph, []) if x["page"] == page
            ]
        else:
            raise AssertionError("Unexpected query: " + sparql[:150])
        return {"results": {"bindings": [
            {key: {"type": "literal", "value": value} for key, value in row.items()}
            for row in rows
        ]}}


def test_generic_sample_operator_returns_one_verified_source_per_grade(monkeypatch):
    monkeypatch.delenv("ALPHAMINI_NL2SPARQL_MODEL", raising=False)
    monkeypatch.delenv("ALPHAMINI_NL2SPARQL_BASE_URL", raising=False)
    data = CorpusStub()
    qa = SourceBackedV3QA(fuseki_client=data, context=ConversationContext())
    qa._index = data.index
    result = qa.ask("Lấy 5 bài tập ngẫu nhiên từ trong 5 lớp")
    assert result.intent.intent == "SAMPLE_EXERCISES"
    assert result.error is None
    assert len(result.rows) == 5
    assert {row["grade"] for row in result.rows} == set(range(1, 6))
    assert all(row["source"] == "EXACT_SOURCEBLOCK_OCR_UNREVIEWED" for row in result.rows)
    assert all(row["block"] and row["graph"] for row in result.rows)
    assert "Nội dung trích từ sách" in result.answer_text
    assert "Truy vấn & nguồn dữ liệu" in result.answer_text
    assert "urn:alphamini" not in result.answer_text
    assert all(len(row["content"]) >= 2 for row in result.rows)
    assert result.sparql_query is not None
    assert result.sparql_query.count("SELECT") == 1
    assert "VALUES (?g ?pageNum)" in result.sparql_query
    assert not any(word in query.upper()
                   for query in data.queries for word in ("DELETE ", "INSERT ", "DROP "))
    # Every chosen item was compared with original SourceBlock via page query.
    assert len([q for q in data.queries if "SELECT ?g ?blockId" in q]) >= 5


def test_missing_grade_does_not_silently_repeat_another_grade():
    data = CorpusStub(missing_grade=2)
    qa = SourceBackedV3QA(fuseki_client=data, context=ConversationContext())
    qa._index = data.index
    r = qa.ask("Lấy 5 bài tập ngẫu nhiên từ trong 5 lớp")
    assert len(r.rows) == 4
    assert r.error == "source_sample_incomplete"
    assert "cho lớp:** 2" in r.answer_text.lower()
    assert [x["grade"] for x in r.rows] == [1, 3, 4, 5]


def test_unit_summary_has_grouped_sections_and_excludes_unfinished_items():
    rows = [
        {"kind": "https://alphamini.edu.vn/ontology#Lesson", "label": "Lesson 2", "pageNum": "40"},
        {"kind": "https://alphamini.edu.vn/ontology#Lesson", "label": "Lesson 1", "pageNum": "38"},
        {"kind": "https://alphamini.edu.vn/ontology#Exercise", "label": "1.", "pageNum": "40"},
        {"kind": "https://alphamini.edu.vn/ontology#Exercise", "label": "2. Peter wants to", "pageNum": "40"},
        {"kind": "https://alphamini.edu.vn/ontology#VocabularyItem", "label": "(10)", "pageNum": "39"},
        {"kind": "https://alphamini.edu.vn/ontology#VocabularyItem", "label": "doctor", "pageNum": "39"},
        {"kind": "https://alphamini.edu.vn/ontology#Activity", "label": "Read and match.", "pageNum": "40"},
    ]
    answer = build_unit_answer(rows, unit=5, title="My future job")
    assert "Unit 5 — My future job" in answer
    assert "**Từ vựng**" in answer and "doctor" in answer
    assert "Read and match." in answer
    assert "\n  - (10)" not in answer and "\n  - 1." not in answer
    assert "\n  - 2. Peter wants to" not in answer
    assert answer.index("Lesson 1") < answer.index("Lesson 2")
    assert "trang pdf" in answer.lower()
    assert "38, 39, 40" in answer
    assert "ngữ pháp" in answer.lower()


def test_sample_sentence_listing_rejects_cut_ocr_but_keeps_complete_patterns():
    from src.question_answering.source_typed_listing_v3 import _acceptable_label
    assert not _acceptable_label("What's your", "GET_SENTENCE")
    assert not _acceptable_label("Look, listen and repeat.", "GET_SENTENCE")
    assert _acceptable_label("What would you like to be in the future?", "GET_SENTENCE")
    assert _acceptable_label("What about you?", "GET_SENTENCE")


def test_web_chat_output_accepts_typed_source_evidence():
    from src.web.routes_chat import ChatOut
    value = ChatOut(
        session_id="test", answer_text="source checked", intent="SAMPLE_EXERCISES",
        entities={}, sparql_query="SELECT ?x WHERE {?x ?p ?o} LIMIT 1",
        rows=[{"grade": 5, "page": 38, "answer_key_verified": False,
               "label": "Read and match."}],
        evidence=[], route="fuseki_query", duration_ms=9,
    )
    assert value.rows[0]["grade"] == 5
    assert value.rows[0]["answer_key_verified"] is False



def test_random_source_span_contains_questions_options_not_just_command():
    from src.question_answering.random_exercises_v3 import _complete_activity
    graph = SOURCE + "a" * 64
    source = {"src": graph, "blockId": "b1", "text": "Read and match."}
    page = [
        {"g": graph, "blockId": "b1", "label": "Read and match.", "sourceKind": "heading"},
        {"g": graph, "blockId": "b2", "label": "1. How old is your sister?",
         "sourceKind": "sentence_pattern"},
        {"g": graph, "blockId": "b3", "label": "a. She's sixteen years old.",
         "sourceKind": "example_sentence"},
        {"g": graph, "blockId": "b4", "label": "Listen and repeat.",
         "sourceKind": "instruction"},
        {"g": graph, "blockId": "b5", "label": "This is from the next activity.",
         "sourceKind": "example_sentence"},
    ]
    got = _complete_activity(source, page)
    assert got is not None
    assert len(got["content"]) == 2
    assert got["content_blocks"] == ["b2", "b3"]
    assert all("next activity" not in x for x in got["content"])


def test_random_source_span_refuses_command_without_actual_exercise():
    from src.question_answering.random_exercises_v3 import _complete_activity
    graph = SOURCE + "a" * 64
    source = {"src": graph, "blockId": "b1", "text": "Read and match."}
    page = [
        {"g": graph, "blockId": "b1", "label": "Read and match.",
         "sourceKind": "instruction"},
        {"g": graph, "blockId": "b2", "label": "1.",
         "sourceKind": "exercise"},
        {"g": graph, "blockId": "b3", "label": "Listen and tick.",
         "sourceKind": "instruction"},
    ]
    assert _complete_activity(source, page) is None


def test_ocr_completion_fragments_are_rejected():
    from src.question_answering.random_exercises_v3 import _clean_exercise_line
    assert _clean_exercise_line("on the table.", "dialogue") is None
    assert _clean_exercise_line("2. London was busy and the city was", "exercise") is None
    assert _clean_exercise_line("1. How old is your sister?", "example_sentence")


def test_trace_has_exercise_content_but_no_code_in_main_answer():
    from src.web.routes_chat import _build_evidence
    data = [{
        "graph": SOURCE + "a"*64, "block": "block-42",
        "label": "Read and match.",
        "content": ["1. How old is your sister?", "a. She's sixteen years old."],
    }]
    evidence = _build_evidence("SAMPLE_EXERCISES", data)
    assert "How old" in evidence[0]["object"]
    assert evidence[0]["subject"] == "block-42"


def test_instruction_translation_includes_common_activities():
    assert _translation("Let's sing!") == "Hát"
    assert _translation("Read and tick True or False.") == "Đọc và đánh dấu Đúng hoặc Sai"
