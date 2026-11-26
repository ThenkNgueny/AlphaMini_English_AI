"""Tests cho response_builder — convert QueryResult → NL Việt.

Pure unit tests, không cần Fuseki. Chỉ verify template formatting.
"""
from __future__ import annotations

import pytest

from src.kb.query_engine import QueryResult
from src.kb.response_builder import build_response, examples, suggest_next_questions


# --- Helpers ---

def _qr(pattern: str, rows: list[dict], cols: list[str] | None = None) -> QueryResult:
    return QueryResult(
        query="SELECT ...",
        columns=cols or (list(rows[0].keys()) if rows else []),
        rows=rows,
        count=len(rows),
        pattern=pattern,
    )


# --- Error / empty cases ---

def test_empty_query():
    r = _qr("empty", [])
    out = build_response(r)
    assert "câu hỏi" in out.lower()


def test_nomatch_pattern_returns_hint():
    r = _qr("nomatch", [])
    out = build_response(r)
    assert "từ vựng" in out.lower() or "vocabulary" in out.lower()
    assert "topic" in out.lower() or "chủ đề" in out.lower()


def test_error_pattern_returns_error():
    r = _qr("vocab_grade:error:network", [])
    out = build_response(r)
    assert "lỗi" in out.lower() or "error" in out.lower()
    assert "vocab_grade" in out


def test_unknown_pattern_returns_fallback():
    r = _qr("future_pattern", rows=[{"col": "val"}], cols=["col"])
    out = build_response(r)
    # Pattern không có trong _DISPATCH → fallback sang _response_nomatch (hợp lý)
    assert isinstance(out, str)
    assert len(out) > 10
    assert "thử" in out.lower() or "mẫu" in out.lower()


# --- list_grades ---

def test_list_grades_success():
    r = _qr("list_grades", [
        {"grade": "https://alphamini.edu.vn/GS-G1", "label": "Lớp 1"},
        {"grade": "https://alphamini.edu.vn/GS-G3", "label": "Lớp 3"},
    ])
    out = build_response(r)
    assert "lớp 1" in out.lower()
    assert "lớp 3" in out.lower()
    # phải có số rows (=2)
    assert "2" in out


def test_list_grades_empty():
    r = _qr("list_grades", [])
    out = build_response(r)
    assert "KB" in out or "ingest" in out.lower()


# --- vocab_grade ---

def test_vocab_grade_with_results():
    r = _qr("vocab_grade", [
        {"vocab": "https://.../v1", "lemma": "apple", "pos": "noun", "ipa": "ˈæp.əl", "unit": "https://.../u1"},
        {"vocab": "https://.../v2", "lemma": "banana", "pos": "noun", "ipa": "bəˈnæn.ə", "unit": "https://.../u1"},
    ])
    out = build_response(r)
    assert "apple" in out
    assert "banana" in out
    assert "2" in out  # count


def test_vocab_grade_with_truncation_flag():
    # 50 rows → code phải mention "rút gọn" hoặc "chi tiết"
    r = _qr("vocab_grade", [
        {"vocab": f"https://.../v{i}", "lemma": f"word{i:02d}", "pos": "noun", "ipa": "", "unit": "https://.../u{i%5}"}
        for i in range(50)
    ])
    out = build_response(r)
    assert "rút gọn" in out.lower() or "chi tiết" in out.lower()


def test_vocab_grade_empty():
    r = _qr("vocab_grade", [])
    out = build_response(r)
    assert "chưa có" in out.lower() or "0 từ" in out.lower()


# --- list_units_grade ---

def test_list_units_grade():
    r = _qr("list_units_grade", [
        {"unit": "https://.../u1", "unitNumber": "1", "title": "Hello", "book": "https://.../b1"},
        {"unit": "https://.../u2", "unitNumber": "2", "title": "Friends", "book": "https://.../b1"},
    ])
    out = build_response(r)
    assert "2" in out
    assert "đơn vị" in out.lower() or "unit" in out.lower()
    assert "Hello" in out or "Unit 1" in out


# --- unit_grade ---

def test_unit_grade_with_results():
    r = _qr("unit_grade", [
        {"unit": "https://.../u1", "title": "Hello World", "book": "https://.../b1"},
    ])
    out = build_response(r)
    assert "hello world" in out.lower()


# --- book_grade ---

def test_book_grade():
    r = _qr("book_grade", [
        {"book": "https://.../b1", "slug": "gs-g1-b1"},
        {"book": "https://.../b2", "slug": "gs-g1-b2"},
    ])
    out = build_response(r)
    assert "gs-g1-b1" in out
    assert "gs-g1-b2" in out


# --- topic ---

def test_topic_with_results():
    r = _qr("topic", [
        {"topic": "https://.../t1", "label": "Family"},
    ])
    out = build_response(r)
    assert "family" in out.lower()


def test_topic_empty():
    r = _qr("topic", [])
    out = build_response(r)
    assert "không tìm thấy" in out.lower() or "chưa có" in out.lower()


# --- raw ---

def test_raw_passthrough():
    r = _qr("raw", [
        {"s": "https://alphamini.edu.vn/GS-G3", "p": "https://alphamini.edu.vn/ontology#label", "o": "Lớp 3"},
    ])
    out = build_response(r)
    # raw passthrough nên chỉ cần không rỗng + có rows count
    assert isinstance(out, str)
    assert "1" in out  # 1 row
    assert "lớp 3" in out.lower()


# --- PHASE 20: the QA pipeline answers (pattern "qa:<template>") ---

def test_qa_page_content_is_answered():
    """A QA answer must not crash the builder."""
    r = _qr("qa:PAGE_CONTENT", [
        {"kind": "Lesson", "label": "Lesson 1", "pageNum": "68"},
        {"kind": "SourceBlock", "label": "It's break time.", "pageNum": "68"},
    ])
    out = build_response(r)
    assert "68" in out
    assert "Lesson 1" in out


def test_qa_content_by_page_is_answered():
    """``CONTENT_BY_PAGE`` used to raise TypeError (missing ``scope``)."""
    r = _qr("qa:CONTENT_BY_PAGE", [
        {"kind": "Activity", "label": "Play chess", "pageNum": "68"},
    ])
    out = build_response(r)
    assert "Play chess" in out


def test_qa_content_by_unit_is_answered():
    r = _qr("qa:CONTENT_BY_UNIT", [
        {"kind": "VocabularyItem", "label": "play chess", "unitNum": "10"},
    ])
    out = build_response(r)
    assert "play chess" in out


def test_qa_unit_summary_is_answered():
    r = _qr("qa:UNIT_SUMMARY", [
        {"kind": "Unit", "label": "Unit 10", "unitNum": "10"},
    ])
    out = build_response(r)
    assert "Unit 10" in out


# --- Examples & suggestions ---

def test_examples_returns_list():
    e = examples()
    assert isinstance(e, list)
    assert len(e) >= 6
    assert all(isinstance(s, str) and len(s) > 5 for s in e)


def test_suggest_next_questions_basic():
    # list_grades → suggest vocab / unit questions
    sugg = suggest_next_questions("list grades", "list_grades")
    assert isinstance(sugg, list)
    assert all(isinstance(s, str) for s in sugg)


def test_suggest_next_questions_unknown():
    sugg = suggest_next_questions("blah blah", "nomatch")
    assert len(sugg) >= 2


def test_suggest_next_questions_truncates():
    r = _qr("vocab_grade", [
        {"vocab": "https://.../v1", "lemma": "x", "pos": "", "ipa": "", "unit": ""}
    ])
    sugg = suggest_next_questions("vocab grade 3", "vocab_grade", result=r)
    assert isinstance(sugg, list)
