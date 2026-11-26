"""Generic composed QA: source-checked IPA + verified Unit occurrence.

The parser must not hardcode specific headwords or treat raw all-text hit counts
as lesson Unit counts. Corpus tests use the actual 16 SHA-addressed source
books and read-only Fuseki; no production publish/delete.
"""
from __future__ import annotations

from pathlib import Path
import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from src.question_answering.source_word_pronunciation_units_v1 import (
    WordPronunciationUnitsRequest,
    parse_word_pronunciation_units,
    _pronunciation_lines,
)
from src.question_answering.source_unit_keyword_v3 import UnitKeywordRequest
from src.question_answering.source_glossary_v3 import (
    glossary_rows_for_term, _visually_checked_overrides,
)
from src.web.app import app
from src.web import db as webdb


@pytest.mark.parametrize("question,word,grade", [
    ("japan phát âm và xuất hiện ở các unit nào", "japan", None),
    ("Japan phát âm thế nào và có ở những Unit nào trong 12 lớp?", "japan", None),
    ("Từ Japan phát âm như thế nào và xuất hiện ở các Unit nào?", "japan", None),
    ('Từ "school" phát âm và xuất hiện ở những Unit nào?', "school", None),
    ("Từ Japan phát âm và xuất hiện trong Unit nào của lớp 4?", "japan", 4),
    ("Japan phát âm và nằm trong các Unit từ lớp 1 đến lớp 12", "japan", None),
    ("Teacher phát âm và xuất hiện ở những Unit nào?", "teacher", None),
])
def test_parser_combines_both_requested_facets(question, word, grade):
    request = parse_word_pronunciation_units(question)
    assert request is not None
    assert request.word == word
    assert request.units.word == word
    assert request.units.grade == grade
    assert request.units.all_units
    if "từ lớp 1 đến lớp 12" in question:
        assert request.units.grades == tuple(range(1, 13))


@pytest.mark.parametrize("question", [
    "Từ Japan phát âm thế nào?",
    "japan xuất hiện ở những unit nào",
    "Từ red xuất hiện ở các Unit nào trong 12 lớp",
    "Từ japan xuất hiện ở những trang PDF nào?",
    "Unit 7 lớp 4 phát âm từ japan ra sao?",
    '"At the lake" là unit mấy của sách lớp nào?',
    "Đưa cho tui 2 nhóm unit có tên giống trong 12 lớp",
    "List vocabulary in Unit 1 Grade 6",
    "Lớp 4 có bao nhiêu Unit?",
])
def test_one_facet_or_other_unit_intents_keep_existing_routes(question):
    assert parse_word_pronunciation_units(question) is None


def test_exact_source_image_check_for_japan_is_bound_to_source_cells():
    sha = "363b9c046091818d1b37cb20d058f6c68d963b0b5332182df8820f72c19f841d"
    path = Path("data/datasets") / ("ds-" + sha[:16]) / "dataset.json"
    dataset = json.loads(path.read_text("utf8"))
    rows = glossary_rows_for_term(dataset, "Japan", grade=4, volume=1)
    assert len(rows) == 1
    entry = rows[0]
    assert entry.page == 81
    assert entry.ipa_ocr == "/dzə′pæn/"
    meaning, ipa, checked = _visually_checked_overrides(entry)
    assert checked is True
    assert (meaning, ipa) == ("nước Nhật", "/dʒəˈpæn/")
    assert len(entry.parts) == 3


def test_ipa_composer_prefers_checked_source_and_retains_original_cell():
    graph = "urn:alphamini:kb-v3:source:" + ("a" * 64)
    block = "daaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-p0008-b0003"
    unverified = dict(
        kind="glossary_pronunciation", grade="4", volume="1", page="81",
        graph=graph, block=block, label="/bad-ocr/",
    )
    corrected = dict(
        unverified,
        kind="glossary_pronunciation_pdf_checked",
        label="/dʒəˈpæn/",
    )
    lines, evidence = _pronunciation_lines(
        SimpleNamespace(rows=[unverified, corrected]), "japan"
    )
    assert len(evidence) == 1
    assert evidence[0]["kind"] == "glossary_pronunciation_pdf_checked"
    assert "/dʒəˈpæn/" in "\n".join(lines)
    assert "/bad-ocr/" not in "\n".join(lines)
    assert "đã đối chiếu" in "\n".join(lines)


def test_ipa_composer_never_guesses_when_no_wordlist_source():
    no_source = SimpleNamespace(rows=[])
    lines, evidence = _pronunciation_lines(no_source, "orchid")
    assert evidence == []
    assert "Không tự đoán IPA" in "\n".join(lines)
    graph = "urn:alphamini:kb-v3:source:" + ("b" * 64)
    row = dict(
        kind="glossary_pronunciation", grade="3", volume="1", page="12",
        graph=graph, block="dbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb-p0012-b0001",
        label="/unverified/",
    )
    lines, evidence = _pronunciation_lines(
        SimpleNamespace(rows=[row]), "orchid"
    )
    assert evidence == [row]
    assert "OCR, chưa xác minh" in "\n".join(lines)


def test_composed_query_api_returns_japan_ipa_and_units_not_all_text_hits(
        tmp_path, monkeypatch):
    monkeypatch.setenv(
        "ALPHAMINI_SOURCE_PDF_ROOT", str(tmp_path / "removed-TaiLieu")
    )
    monkeypatch.setattr(webdb, "DEFAULT_DB_PATH", tmp_path / "chat.sqlite")
    with TestClient(app) as client:
        response = client.post("/api/chat", json={
            "question": "japan phát âm và xuất hiện ở các unit nào",
            "kb_enabled": True, "rag_enabled": True, "ollama_enabled": False,
        })
        assert response.status_code == 200
        answer = response.json()
        assert answer["error"] is None
        assert answer["intent"] == "GET_WORD_PRONUNCIATION_AND_UNITS"
        assert answer["source_mode"] == "kb_rag"
        units = [r for r in answer["rows"]
                 if r.get("kind") == "source_unit_keyword"]
        ipa = [r for r in answer["rows"]
               if r.get("kind") == "glossary_pronunciation_pdf_checked"]
        assert len(units) == 13
        assert len(ipa) == 1
        assert ipa[0]["label"] == "/dʒəˈpæn/"
        assert len({(r["graph"], r["unit_number"]) for r in units}) == 13
        assert {int(r["grade"]) for r in units} == {
            4, 5, 6, 8, 9, 10, 11, 12
        }
        assert len({r["graph"] for r in units}) == 8
        assert all(r["graph"] and r["block"] and r["page"] for r in units)
        assert "13 Unit" in answer["answer_text"]
        assert "/dʒəˈpæn/" in answer["answer_text"]
        assert "32 lần xuất hiện" not in answer["answer_text"]


def test_grade_filter_keeps_wordlist_pron_and_selects_only_that_grade(
        tmp_path, monkeypatch):
    monkeypatch.setattr(webdb, "DEFAULT_DB_PATH", tmp_path / "grade4.sqlite")
    with TestClient(app) as client:
        resp = client.post("/api/chat", json={
            "question": "Japan phát âm và xuất hiện ở những Unit nào của lớp 4?",
            "kb_enabled": True, "rag_enabled": False, "ollama_enabled": False,
        })
        assert resp.status_code == 200
        data = resp.json()
        assert data["intent"] == "GET_WORD_PRONUNCIATION_AND_UNITS"
        assert data["error"] is None
        unit_rows = [row for row in data["rows"]
                     if row.get("kind") == "source_unit_keyword"]
        assert len(unit_rows) == 1
        assert unit_rows[0]["grade"] == "4"
        assert unit_rows[0]["unit_number"] == "1"
        assert "/dʒəˈpæn/" in data["answer_text"]
