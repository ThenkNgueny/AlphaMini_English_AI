"""Reverse provenance QA regression for sentence/grammar/exercise/vocabulary text.

No hardcoded question->answer fixtures in application; this test CorpusStub
models genuinely sourced RDF SourceBlocks and enforces source graph scoping.
"""
from __future__ import annotations

from types import SimpleNamespace
import re

import pytest

from src.question_answering.graph_scope import BookIndex, GraphIndex
from src.question_answering.service import ConversationContext
from src.question_answering.semantic_qa_v3 import SourceBackedV3QA
from src.question_answering.source_reverse_provenance_v3 import (
    _query_candidates, _similarity, parse_reverse_source_request,
    referents_from_evidence,
)

SRC = "urn:alphamini:kb-v3:source:"
MAIN = SRC + "a" * 64
OTHER = SRC + "b" * 64
BLOCK = "daaaaaaa-p0072-b0026"
ALT_BLOCK = "dbbbbbb-p0037-b0005"


@pytest.mark.parametrize("question,target", [
    ('Câu tiếng anh "How faris it from Ho Chi Minh City to Phu Quoc?" được lấy ở đâu',
     "How faris it from Ho Chi Minh City to Phu Quoc?"),
    ('Câu tiếng Anh "How far is it from Ho Chi Minh City to Phu Quoc?" thuộc sách nào?',
     "How far is it from Ho Chi Minh City to Phu Quoc?"),
    ('Mẫu câu "What would you like to be?" được lấy từ bài nào?',
     "What would you like to be?"),
    ('Ngữ pháp "Where are you going?" ở trang nào?',
     "Where are you going?"),
    ('Bài tập "1. How old is your sister?" nằm trong sách nào?',
     "1. How old is your sister?"),
    ('Where is the sentence "How old is your sister?" from?',
     "How old is your sister?"),
])
def test_quoted_reverse_source_request_is_not_a_dictionary_followup(question, target):
    got = parse_reverse_source_request(question)
    assert got is not None and got.text == target and not got.relative


def test_source_ellipsis_requires_verified_prior_referent():
    parsed = parse_reverse_source_request("Câu này lấy từ đâu?")
    assert parsed is not None and parsed.text is None and parsed.relative
    numbered = parse_reverse_source_request("Bài 10 trong phần trên lấy từ đâu?")
    assert numbered is not None and numbered.exercise_index == 10


def test_unrelated_dictionary_or_workbook_questions_are_not_intercepted():
    for q in (
        "Unit 5 của sách lớp 5",
        "Cho 5 bài tập ngẫu nhiên từ 5 lớp",
        "Nghĩa của từ apple là gì?",
        "Từ apple xuất hiện ở đâu?",
        'Các lần xuất hiện của từ "book" có cùng nghĩa không?',
        "Lấy Review 3 lớp 5 tập 2",
        "Cho tôi 5 mẫu câu lớp 5 tập 1",
    ):
        assert parse_reverse_source_request(q) is None, q


def test_ocr_spacing_faris_and_far_is_match_but_unrelated_text_fails():
    actual = "1. How faris it from Ho Chi Minh City to Phu Quoc?"
    requested = "How far is it from Ho Chi Minh City to Phu Quoc?"
    assert _similarity(requested, actual) == 1.0
    assert _similarity(requested, "How are you today, my friend?") < 0.5


class FusekiReadOnly:
    def __init__(self, hits=None):
        self.calls = []
        self.hits = hits if hits is not None else [
            {
                "g": MAIN, "blockId": BLOCK, "pageNum": "72",
                "label": "1. How faris it from Ho Chi Minh City to Phu Quoc?",
                "kind": "sentence_pattern", "pdf": "TiengAnh5GS-T2",
            },
        ]

    def query(self, statement):
        assert statement.strip().startswith("PREFIX ex:") or statement.strip().startswith("SELECT")
        assert "SELECT" in statement
        assert not any(w in statement.upper() for w in (
            "DELETE WHERE", "INSERT DATA", "DROP GRAPH", "LOAD <"
        ))
        self.calls.append(statement)
        data = self.hits
        if "VALUES (?g ?blockId)" in statement:
            data = [r for r in data if r["g"] in statement and r["blockId"] in statement]
        return {"results": {"bindings": [
            {k: {"type": "literal" if k not in ("g",) else "uri", "value": v}
             for k, v in row.items()}
            for row in data
        ]}}


def _qa(client=None, context=None):
    idx = GraphIndex()
    idx.dataset_graphs = [MAIN, OTHER]
    idx.dataset_books = {
        MAIN: [BookIndex(uri="urn:grade5v2", grade=5, volume=2)],
        OTHER: [BookIndex(uri="urn:grade3v2", grade=3, volume=2)],
    }
    idx.pages = {MAIN: [72], OTHER: [37]}
    qa = SourceBackedV3QA(fuseki_client=client or FusekiReadOnly(),
                          context=context or ConversationContext())
    qa._index = idx
    return qa


def test_reverse_source_lookup_reports_true_book_page_block_without_urn_in_answer():
    qa = _qa()
    result = qa.ask('Câu tiếng anh "How faris it from Ho Chi Minh City to Phu Quoc?" được lấy ở đâu')
    assert result.intent.intent == "FIND_SOURCE_PROVENANCE"
    assert result.error is None
    assert len(result.rows) == 1
    assert result.rows[0]["grade"] == 5
    assert result.rows[0]["volume"] == 2
    assert result.rows[0]["page"] == 72
    assert result.rows[0]["block"] == BLOCK
    assert "Lớp 5, tập 2, trang PDF 72" in result.answer_text
    assert "urn:alphamini" not in result.answer_text
    assert "VALUES ?g" in result.sparql_query
    assert qa.fuseki.calls


def test_relative_query_uses_only_same_session_verified_block():
    ctx = ConversationContext(source_referents=[{
        "graph": MAIN, "block": BLOCK,
        "text": "1. How faris it from Ho Chi Minh City to Phu Quoc?",
        "exercise_index": 1,
    }])
    qa = _qa(context=ctx)
    answer = qa.ask("Câu này lấy ở đâu?")
    assert answer.error is None and answer.rows[0]["page"] == 72
    assert "VALUES (?g ?blockId)" in answer.sparql_query


def test_ambiguous_anaphora_does_not_guess_from_many_previous_exercises():
    ctx = ConversationContext(source_referents=[
        {"text": "What time is it?", "block": BLOCK, "graph": MAIN,
         "exercise_index": 1},
        {"text": "How far is it?", "block": ALT_BLOCK, "graph": OTHER,
         "exercise_index": 2},
    ])
    qa = _qa(context=ctx)
    result = qa.ask("Câu trên lấy từ đâu?")
    assert result.error == "source_referent_ambiguous"
    assert not result.rows
    assert not qa.fuseki.calls


def test_exercise_ordinal_is_bound_to_original_source_not_random_duplicate():
    ctx = ConversationContext(source_referents=[
        {"text": "Read and tick.", "block": BLOCK, "graph": MAIN,
         "exercise_index": 10},
        {"text": "1. Where are you going?", "block": "daaaaaaa-p0072-b0027",
         "graph": MAIN, "exercise_index": 10},
        {"text": "Read and tick.", "block": ALT_BLOCK, "graph": OTHER,
         "exercise_index": 2},
    ])
    qa = _qa(client=FusekiReadOnly([{
        "g": MAIN, "blockId": BLOCK, "pageNum": "72",
        "label": "Read and tick.", "kind": "instruction",
    }]), context=ctx)
    result = qa.ask("Bài 10 lấy từ đâu?")
    assert result.error is None and len(result.rows) == 1
    assert result.rows[0]["graph"] == MAIN
    assert "VALUES (?g ?blockId)" in result.sparql_query


def test_missing_source_never_replaces_it_with_another_book():
    qa = _qa(client=FusekiReadOnly([]))
    res = qa.ask('Câu "A sentence not in the books?" ở đâu?')
    assert res.error == "source_text_not_found"
    assert not res.rows


def test_source_referents_are_copied_from_evidence_not_assistant_prose():
    e = [{"object": "AI says something unverified", "raw": {
        "graph": MAIN, "block": BLOCK, "label": "Read and match.",
        "content": ["1. How old are you?", "a. I am nine years old."],
        "source_blocks": ["daaaaaaa-p0072-b0027", "daaaaaaa-p0072-b0028"],
    }}]
    refs = referents_from_evidence(e)
    assert len(refs) == 3
    assert refs[1]["text"] == "1. How old are you?"
    assert refs[1]["exercise_index"] == 1
    assert not any("AI says" in x["text"] for x in refs)


def test_sparql_literal_is_escaped_and_graphs_must_be_indexed():
    q = _query_candidates('What is "love" \\ new?', [MAIN])
    assert "SELECT DISTINCT" in q
    assert "VALUES ?g" in q
    with pytest.raises(ValueError):
        _query_candidates("hello", ["http://example.com/unknown"])


def test_evidence_has_no_pretend_grammar_answer_key():
    qa = _qa()
    out = qa.ask('Nguồn câu "How faris it from Ho Chi Minh City to Phu Quoc?" ở đâu?')
    assert "không tự suy diễn" in out.answer_text
    assert "đáp án" in out.answer_text



def test_source_context_is_grounded_in_page_heading_and_nearest_activity():
    class PageEvidence(FusekiReadOnly):
        def query(self, statement):
            if "SELECT ?g ?blockId ?label ?sourceKind ?pageNum ?pdf" in statement:
                blocks = [
                    {"g": MAIN, "blockId": "daaaaaaa-p0072-b0018",
                     "label": "Read and tick.", "sourceKind": "instruction",
                     "pageNum": "72"},
                    {"g": MAIN, "blockId": BLOCK,
                     "label": "1. How faris it from Ho Chi Minh City to Phu Quoc?",
                     "sourceKind": "sentence_pattern", "pageNum": "72"},
                    {"g": MAIN, "blockId": "daaaaaaa-p0072-b0055",
                     "label": "Review 4 71", "sourceKind": "other", "pageNum": "72"},
                ]
                return {"results": {"bindings": [
                    {k: {"type": "uri" if k == "g" else "literal", "value": v}
                     for k, v in row.items()}
                    for row in blocks
                ]}}
            return super().query(statement)
    qa = _qa(client=PageEvidence())
    answer = qa.ask('Câu "How faris it from Ho Chi Minh City to Phu Quoc?" được lấy từ đâu?')
    assert answer.error is None
    row = answer.rows[0]
    assert row["section"] == "Review 4"
    assert row["nearby_activity"] == "Read and tick."
    assert row["activity_link_status"] == "OCR_ORDER_HINT_NOT_VERIFIED_MEMBERSHIP"
    assert "Review 4" in answer.answer_text
    assert "Chỉ dẫn hoạt động gần nhất" in answer.answer_text
    assert "quan hệ với câu cần đối chiếu PDF" in answer.answer_text


def test_source_question_supports_single_quoted_english_contraction():
    request = parse_reverse_source_request("Câu 'What's your name?' lấy ở đâu?")
    assert request is not None and request.text == "What's your name?"


def test_source_question_accepts_locating_text_in_a_book():
    request = parse_reverse_source_request('Câu "What is your name?" có trong sách nào?')
    assert request is not None and request.text == "What is your name?"
