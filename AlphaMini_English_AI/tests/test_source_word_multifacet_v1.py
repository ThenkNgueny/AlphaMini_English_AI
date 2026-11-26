"""Explicit headword + IPA/meaning + N grade-scoped source sentences.

Regression for the reported 'colour' query across all source toggles and for
unseen headwords. No dictionary values or sentence lists in production code.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.question_answering.source_word_multifacet_v1 import (
    WordMultifacetRequest,
    parse_word_multifacet,
    _verified_glossary_facets,
    _example_lines,
)
from src.web.app import app
from src.web import db as webdb


QUESTION = (
    'Từ "colour" có phát âm , nghĩa là gi lấy 2 câu trong lớp 7 '
    'có từ này nếu không đủ thì báo không tự sinh nghĩa'
)


@pytest.mark.parametrize("question, expected", [
    (QUESTION, WordMultifacetRequest("colour", 2, 7, None, True, True)),
    ('Từ "colour" có phát âm , nghĩa là gì lấy 2 câu trong lớp 7 có từ này',
     WordMultifacetRequest("colour", 2, 7, None, True, True)),
    ('Từ "red" nghĩa là gì, phát âm thế nào, lấy 2 câu lớp 3 có từ này?',
     WordMultifacetRequest("red", 2, 3, None, True, True)),
    ('Word "school" meaning pronunciation, give 3 sentences from grade 4',
     WordMultifacetRequest("school", 3, 4, None, True, True)),
    ('Từ "japan" có phiên âm và nghĩa không? Lấy một câu trong lớp 4.',
     WordMultifacetRequest("japan", 1, 4, None, True, True)),
    ('Từ "school" nghĩa là gì? Lấy 2 câu lớp 5 tập 2 có từ này.',
     WordMultifacetRequest("school", 2, 5, 2, True, False)),
    ('Từ "house" phát âm thế nào? Cho 3 câu tiếng Anh lớp 3 chứa từ này.',
     WordMultifacetRequest("house", 3, 3, None, False, True)),
])
def test_generic_multifacet_intent(question, expected):
    assert parse_word_multifacet(question) == expected


@pytest.mark.parametrize("question", [
    'Từ "colour" nghĩa và phát âm là gì?',
    'Lấy 2 câu lớp 7 có từ colour',
    'Cho tui tất cả từ vựng lớp 3 mỗi từ lấy 1 câu',
    'japan phát âm và xuất hiện ở các Unit nào',
    'Tên Unit 7 của 12 lớp',
    'Từ "red" xuất hiện ở trang PDF nào lớp 3?',
    'Từ "school" nghĩa là gì? Unit 1 lớp 3 có những câu nào?',
    'Cho 2 từ vựng và 2 câu có chúng',
])
def test_existing_single_facet_and_curriculum_intents_not_stolen(question):
    assert parse_word_multifacet(question) is None


def test_only_image_checked_glossary_text_is_accepted_as_fact():
    raw = [
        {"kind": "glossary_meaning", "label": "garbled ocr",
         "grade": "3", "volume": "1", "page": "12", "graph": "g", "block": "b"},
        {"kind": "glossary_pronunciation", "label": "/garbled/",
         "grade": "3", "volume": "1", "page": "12", "graph": "g", "block": "b"},
    ]
    request = WordMultifacetRequest("randomterm", 2, 3, None, True, True)
    lines, accepted = _verified_glossary_facets(raw, request)
    assert accepted == []
    assert "chưa có dữ liệu được xác minh" in " ".join(lines)
    assert "garbled" not in " ".join(lines)

    checked = raw + [
        {"kind": "glossary_meaning_pdf_checked", "label": "nghĩa được duyệt",
         "grade": "3", "volume": "1", "page": "12", "graph": "g", "block": "b"},
        {"kind": "glossary_pronunciation_pdf_checked", "label": "/reviewed/",
         "grade": "3", "volume": "1", "page": "12", "graph": "g", "block": "b"},
    ]
    lines, accepted = _verified_glossary_facets(checked, request)
    assert len(accepted) == 2
    assert "nghĩa được duyệt" in " ".join(lines)
    assert "/reviewed/" in " ".join(lines)


def test_sentence_scoping_and_word_boundary_never_count_partial_words():
    r = WordMultifacetRequest("red", 2, 7, None, False, True)
    rows = [
        {"kind": "usage_example", "display_label": "We are ready.",
         "grade": "7", "volume": "1", "block": "1", "graph": "g"},
        {"kind": "usage_example", "display_label": "I have a red bag.",
         "grade": "3", "volume": "1", "block": "2", "graph": "g"},
        {"kind": "usage_example", "display_label": "He has a red shirt.",
         "grade": "7", "volume": "1", "block": "3", "graph": "g",
         "page": "16"},
    ]
    lines, selected = _example_lines(rows, r)
    assert len(selected) == 1
    assert selected[0]["display_label"] == "He has a red shirt."
    assert "1/2" in " ".join(lines)
    assert "Thiếu 1 câu" in " ".join(lines)


def _post(client, q, kb, rag, sid=None):
    body = {
        "question": q, "kb_enabled": kb, "rag_enabled": rag,
        "ollama_enabled": False,
    }
    if sid:
        body["session_id"] = sid
    response = client.post("/api/chat", json=body)
    assert response.status_code == 200, response.text[:450]
    return response.json()


@pytest.mark.parametrize("kb,rag,mode", [
    (True, False, "kb_only"),
    (False, True, "rag_only"),
    (True, True, "kb_rag"),
])
def test_reported_query_answered_not_previous_word_list(
    tmp_path, monkeypatch, kb, rag, mode,
):
    monkeypatch.setattr(webdb, "DEFAULT_DB_PATH", tmp_path / "bug.sqlite")
    monkeypatch.setenv("ALPHAMINI_SOURCE_PDF_ROOT",
                       str(tmp_path / "deleted-TaiLieu"))
    with TestClient(app) as client:
        data = _post(client, QUESTION, kb, rag)
    assert data["source_mode"] == mode
    assert data["error"] is None
    assert data["intent"] == "GET_WORD_MEANING_IPA_EXAMPLES"
    answer = data["answer_text"].casefold()
    assert "colour" in answer
    assert "lớp 7" in answer
    assert "0/2" in answer
    # Grade-3 Wordlist page 78 has now been manually image-checked.
    # It must never be treated as a Grade-7 example or a model guess.
    assert "màu sắc" in answer
    assert "/ˈkʌlə/" in answer
    assert "không tự sinh câu" in answer
    assert "chưa" in answer
    assert "chưa có danh sách từ vựng" not in answer
    assert "kb chưa xác minh được đúng nguồn sách/unit" not in answer
    assert "màu sc" not in answer
    assert "/'k^lə/" not in answer
    assert data["evidence"]
    if kb:
        assert data["qa_backend"] == "v3-read-only"
        assert data["rows"]
        assert all(row.get("graph") and row.get("block") for row in data["rows"])
        assert data["sparql_query"] and "SELECT" in data["sparql_query"].upper()
        kb_log = data["kb_telemetry"]
        assert kb_log["called"] is True
        assert kb_log["backend"] == "fuseki_read_only"
        assert kb_log["query_count"] == 2
        assert {q["facet"] for q in kb_log["source_queries"]} == {
            "wordlist", "usage_examples"
        }
        assert all(q["sparql"] and "SELECT" in q["sparql"].upper()
                   for q in kb_log["source_queries"])
        assert kb_log["source_coverage"] == {
            "wordlist_source_found": True,
            "meaning": "pdf_image_checked",
            "ipa": "pdf_image_checked",
            "examples_requested": 2,
            "examples_found": 0,
            "example_grade": 7,
            "status": "partial_source_evidence",
        }
        assert any(row.get("kind") == "glossary_meaning_pdf_checked"
                   and row.get("label") == "màu sắc" for row in data["rows"])
        assert any(row.get("kind") == "glossary_pronunciation_pdf_checked"
                   and row.get("label") == "/ˈkʌlə/" for row in data["rows"])
    else:
        assert data["kb_telemetry"]["called"] is False
        assert not data["sparql_query"]
        assert not data["rows"]


@pytest.mark.parametrize("kb,rag", [
    (True, False),
    (False, True),
    (True, True),
])
def test_verified_meaning_and_two_exact_sentences_other_grade_no_hardcode(
    tmp_path, monkeypatch, kb, rag,
):
    monkeypatch.setattr(webdb, "DEFAULT_DB_PATH", tmp_path / "positive.sqlite")
    q = 'Từ "school" nghĩa là gì và phát âm thế nào? Lấy 2 câu lớp 5 có từ này.'
    with TestClient(app) as client:
        data = _post(client, q, kb, rag)
    text = data["answer_text"].casefold()
    assert data["error"] is None
    assert data["intent"] == "GET_WORD_MEANING_IPA_EXAMPLES"
    assert "trường học" in text  # image-checked Wordlist in another grade
    assert "lớp 5" in text
    assert "2/2" in text
    assert "chưa" in text and "ipa" in text
    if kb:
        sentences = [r for r in data["rows"]
                     if r.get("kind") == "usage_example"]
        assert len(sentences) == 2
        assert all(r["grade"] == "5" for r in sentences)
        assert all(re.search(r"\bschool\b", r["display_label"], re.I)
                   for r in sentences)
        assert any(r.get("kind") == "glossary_meaning_pdf_checked"
                   for r in data["rows"])
    else:
        assert data["evidence"]


def test_verified_ipa_and_missing_one_sentence_are_both_disclosed(
    tmp_path, monkeypatch,
):
    monkeypatch.setattr(webdb, "DEFAULT_DB_PATH", tmp_path / "japan.sqlite")
    q = 'Từ "Japan" phát âm và nghĩa là gì, lấy 2 câu lớp 4 có từ này?'
    with TestClient(app) as client:
        data = _post(client, q, True, False)
    text = data["answer_text"]
    assert data["error"] is None
    assert data["intent"] == "GET_WORD_MEANING_IPA_EXAMPLES"
    assert "/dʒəˈpæn/" in text
    assert "nước Nhật" in text
    assert "1/2" in text
    assert "Thiếu 1 câu" in text
    assert all(r["grade"] == "4" for r in data["rows"]
               if r["kind"] == "usage_example")


def test_rag_only_does_not_call_fuseki_qa_at_all(tmp_path, monkeypatch):
    monkeypatch.setattr(webdb, "DEFAULT_DB_PATH", tmp_path / "rag.sqlite")
    import src.web.routes_chat as routes_chat

    def fail(*args, **kwargs):
        raise AssertionError("RAG-only must not instantiate Fuseki KB QA")

    monkeypatch.setattr(routes_chat, "create_web_qa", fail)
    with TestClient(app) as client:
        data = _post(client, QUESTION, False, True)
    assert data["error"] is None
    assert data["source_mode"] == "rag_only"
    assert data["intent"] == "GET_WORD_MEANING_IPA_EXAMPLES"
    assert "0/2" in data["answer_text"]
    assert data["kb_telemetry"]["called"] is False
    assert data["qa_backend"] == "not_called"




def test_colour_wordlist_pdf_review_is_guarded_by_original_source_cells():
    import json
    from pathlib import Path
    from src.question_answering.source_glossary_v3 import (
        glossary_rows_for_term, _visually_checked_overrides,
    )
    sha = "0d20233d637d6d93be1103922ee5d6918746681c430af7e5f00d02d7707ab9a4"
    source = Path("data/datasets") / ("ds-" + sha[:16]) / "dataset.json"
    dataset = json.loads(source.read_text(encoding="utf-8"))
    rows = glossary_rows_for_term(dataset, "colour", grade=3, volume=1)
    assert len(rows) == 1
    row = rows[0]
    assert row.page == 78 and row.source_sha256 == sha
    assert row.meaning_ocr == "màu sc"
    assert row.ipa_ocr == "/'k^lə/"
    meaning, ipa, checked = _visually_checked_overrides(row)
    assert checked is True
    assert meaning == "màu sắc"
    assert ipa == "/ˈkʌlə/"


def test_kb_source_queries_are_real_fuseki_executions(tmp_path, monkeypatch):
    from src.kb.fuseki_client import FusekiClient

    monkeypatch.setattr(webdb, "DEFAULT_DB_PATH", tmp_path / "kb-trace.sqlite")
    query_original = FusekiClient.query
    actually_executed = []

    def record_query(self, sparql, *args, **kwargs):
        actually_executed.append(sparql)
        return query_original(self, sparql, *args, **kwargs)

    monkeypatch.setattr(FusekiClient, "query", record_query)
    with TestClient(app) as client:
        result = _post(client, QUESTION, True, False)
    source_queries = result["kb_telemetry"]["source_queries"]
    assert len(source_queries) == 2
    assert len(actually_executed) >= 3  # catalogue + Wordlist + grade-7 usage
    assert all(item["sparql"] in actually_executed for item in source_queries)
    assert source_queries[0]["facet"] == "wordlist"
    assert source_queries[1]["facet"] == "usage_examples"
    assert source_queries[1]["result_rows"] == 0
    assert source_queries[1]["grade"] == 7
    assert result["kb_telemetry"]["source_coverage"]["status"] == "partial_source_evidence"
    assert "màu sắc" in result["answer_text"]
    assert "/ˈkʌlə/" in result["answer_text"]


def test_chat_js_displays_fuseki_wordlist_and_example_queries():
    from pathlib import Path
    js = Path("src/web/static/js/chat.js").read_text(encoding="utf-8")
    assert "Xác minh KB / Fuseki" in js
    assert "SPARQL KB đã thực thi" in js
    assert "data-copy-facet" in js
    assert "OCR chưa duyệt" in js
    assert "Chỉ RAG: đọc Dataset KB, không gọi Fuseki." in js


def test_new_explicit_word_outweighs_earlier_word_batch(tmp_path, monkeypatch):
    monkeypatch.setattr(webdb, "DEFAULT_DB_PATH", tmp_path / "context.sqlite")
    with TestClient(app) as client:
        first = _post(client, 'Lấy 3 từ vựng lớp 3', True, False)
        second = _post(client, QUESTION, True, False, first["session_id"])
    assert second["intent"] == "GET_WORD_MEANING_IPA_EXAMPLES"
    assert "colour" in second["answer_text"].casefold()
    assert "Chưa có danh sách từ vựng" not in second["answer_text"]
