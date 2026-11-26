"""Multi-grade Unit title intent: do not confuse group count with grade ID."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.question_answering import source_multigrade_unit_titles_v3 as uut


@pytest.mark.parametrize("question,unit,grades,group", [
    ("tên của các unit 7 của 12 lớp", 7, (), 12),
    ("Liệt kê tên Unit 7 của tất cả 12 lớp", 7, (), 12),
    ("List the names of Unit 7 across 12 grades", 7, (), 12),
    ("Tên Unit 7 từ lớp 1 đến lớp 12", 7, tuple(range(1, 13)), None),
    ("Tên các Unit 7 lớp 3 - lớp 6", 7, (3, 4, 5, 6), None),
    ("Tên Unit 5 của mỗi lớp", 5, (), None),
    ("Tên Unit 7 của lớp 12 là gì?", 7, (12,), None),
    ("Tên Unit 7 lớp 1 tập 1", 7, (1,), None),
    ("Names of Unit 3 Grade 2 and Grade 4", 3, (2, 4), None),
    ("Tên các Unit 7 của các lớp 3 và lớp 4", 7, (3, 4), None),
    ("Tên Unit 7 là gì?", 7, (), None),
    ("Liệt kê Unit 7 của 12 lớp", 7, (), 12),
    ("List Unit 7 across all grades", 7, (), None),
])
def test_parse_cross_grade_unit_number(question, unit, grades, group):
    request = uut.parse_multigrade_unit_titles(question)
    assert request is not None
    assert request.unit_number == unit
    assert request.grades == grades
    assert request.declared_groups == group


@pytest.mark.parametrize("question", [
    "Cho 7 Unit của lớp 12.",
    "Lớp 7 có bao nhiêu Unit?",
    "Từ vựng Unit 7 của lớp 3 tập 1",
    "Unit 7 dạy những gì?",
    "Cho ví dụ Unit 7 lớp 3 tập 1",
    "Liệt kê 12 Unit trong lớp 7",
    "Unit 7 có nghĩa là gì?",
    "List the vocabulary in Unit 1 Grade 4 Volume 1.",
    "List the vocabulary in Unit 1 Grade 6 Volume 1.",
    "List the vocabulary in Unit 1 Grade 8 Volume 1.",
    "List the vocabulary in Unit 1 Grade 10 Volume 1.",
    "List the vocabulary in Unit 1 Grade 12 Volume 1.",
    "Liệt kê từ vựng Unit 7 của tất cả 12 lớp",
    "List Unit 7 grammar across all 12 grades",
    "List the examples in Unit 4 Grade 2",
    "List Unit 7 on PDF page 53",
])
def test_single_grade_or_different_intent_does_not_route(question):
    assert uut.parse_multigrade_unit_titles(question) is None


def _make_service():
    idx = SimpleNamespace(dataset_graphs=[], dataset_books={})
    rows = []
    for grade in range(1, 13):
        graph = f"urn:alphamini:kb-v3:source:{grade:064x}"
        idx.dataset_graphs.append(graph)
        idx.dataset_books[graph] = [
            SimpleNamespace(grade=grade, volume=2 if grade == 6 else 1)]
        rows.append({
            "graph": graph, "grade": str(grade), "volume": "2" if grade == 6 else "1",
            "unit_number": "7", "unit_title": f"Topic grade {grade}",
            "page": "31", "block": f"d{grade:024x}-p0031-b0007",
        })
    fake_service = SimpleNamespace(
        _graph_index=lambda: idx, context=None)
    return fake_service, rows


def test_full_twelve_titles_provenance_from_source_catalogue(monkeypatch):
    from src.question_answering import source_unit_catalogue_v3 as cat
    service, rows = _make_service()
    calls = []

    def catalogue(_service, question, *, entities, intent):
        calls.append((question, entities.all_requested, intent.intent))
        return SimpleNamespace(
            rows=rows, error=None, sparql_query="SELECT ?g WHERE { GRAPH ?g {} }",
        )
    monkeypatch.setattr(cat, "answer_source_unit_catalogue", catalogue)
    question = "tên của các unit 7 của 12 lớp"
    request = uut.parse_multigrade_unit_titles(question)
    result = uut.answer_multigrade_unit_titles(service, question, request)
    assert result.error is None
    assert result.intent.intent == "LIST_UNITS"
    assert len(result.rows) == len(result.graphs) == 12
    assert "12 lớp" in result.answer_text
    assert result.rows[5]["grade"] == "6"
    assert result.rows[5]["volume"] == "2"
    assert all(row.get("page") and row.get("block") and row.get("graph")
               for row in result.rows)
    assert all(f"Lớp {grade}" in result.answer_text
               for grade in range(1, 13))
    assert calls == [("liệt kê tất cả các Unit", True, "LIST_UNITS")]


def test_source_mismatch_and_partial_grade_are_not_fabricated(monkeypatch):
    from src.question_answering import source_unit_catalogue_v3 as cat
    service, rows = _make_service()
    rows[3] = dict(rows[3], block="")
    rows[5] = dict(rows[5], graph=rows[0]["graph"])
    monkeypatch.setattr(
        cat, "answer_source_unit_catalogue",
        lambda *_args, **_kwargs: SimpleNamespace(
            rows=rows, error=None, sparql_query="SELECT"),
    )
    question = "Tên của các Unit 7 của 12 lớp"
    result = uut.answer_multigrade_unit_titles(
        service, question, uut.parse_multigrade_unit_titles(question))
    assert len(result.rows) == 10
    assert "Chưa xác minh nguồn ở lớp" in result.answer_text
    assert "4, 6" in result.answer_text
    assert not any(row["grade"] in ("4", "6") for row in result.rows)


def test_ambiguous_count_of_grade_groups_requests_clarification():
    service, _rows = _make_service()
    question = "Tên các Unit 7 của 5 lớp"
    req = uut.parse_multigrade_unit_titles(question)
    assert req.declared_groups == 5
    result = uut.answer_multigrade_unit_titles(service, question, req)
    assert result.error == "ambiguous_grade_group_scope"
    assert "những lớp nào" in result.answer_text
    assert not result.rows


def test_unscoped_unit_title_asks_for_grade_instead_of_falsely_missing():
    service, _rows = _make_service()
    question = "Tên Unit 7 là gì?"
    request = uut.parse_multigrade_unit_titles(question)
    result = uut.answer_multigrade_unit_titles(service, question, request)
    assert result.error == "missing_multigrade_scope"
    assert "Bạn muốn xem lớp nào?" in result.answer_text
    assert not result.rows


def test_volume_must_match_published_unit_source(monkeypatch):
    from src.question_answering import source_unit_catalogue_v3 as cat
    service, rows = _make_service()
    monkeypatch.setattr(
        cat, "answer_source_unit_catalogue",
        lambda *_args, **_kwargs: SimpleNamespace(
            rows=rows, error=None, sparql_query="SELECT"),
    )
    correct = "Tên Unit 7 lớp 6 tập 2"
    request = uut.parse_multigrade_unit_titles(correct)
    assert request.volume == 2 and request.grades == (6,)
    result = uut.answer_multigrade_unit_titles(service, correct, request)
    assert result.error is None and len(result.rows) == 1
    assert result.rows[0]["volume"] == "2"
    wrong = "Tên Unit 7 lớp 6 tập 1"
    request = uut.parse_multigrade_unit_titles(wrong)
    assert request.volume == 1 and request.grades == (6,)
    result = uut.answer_multigrade_unit_titles(service, wrong, request)
    assert result.error == "source_unit_titles_not_verified"
    assert not result.rows
