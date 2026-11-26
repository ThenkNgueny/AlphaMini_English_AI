"""Generic inverse Unit-title understanding, no memorized book/title answers.

Route is tested against negative neighboring intents, repeated headings,
Vietnamese/English variants, and OCR spacing. Test data can be swapped with
unseen titles/grades without modifying production source code.
"""
from __future__ import annotations

from dataclasses import replace

import pytest

from src.question_answering.source_unit_reverse_title_v3 import (
    ReverseUnitTitleRequest,
    parse_reverse_unit_title_request,
    _title_matches,
)


@pytest.mark.parametrize("question", [
    "At the lake là unit nào và nằm ở sách lớp mấy",
    '"At the lake" là unit mấy của sách lớp nào',
    "Unit nào có tên là At the lake?",
    "Unit có tên Environmental Protection thuộc lớp nào?",
    "Which Unit is 'At the lake' from and which grade?",
    "Which grade and unit is Traffic in?",
    'Cho biết lớp và unit của "In the garden"',
    "At the lake thuộc lớp mấy?",
    "Unit nào có tên là Our timetables?",
    "Which unit is At the lake in?",
    "Bài The world of mass media thuộc lớp nào?",
    "Unit nào có tiêu đề là Our school?",
    "Unit nào tên là My friends?",
    "Tựa đề My Home thuộc lớp nào?",
    "Tên Unit At the lake thuộc lớp nào?",
    "Tựa đề của bài At the lake ở lớp nào?",
    "Bài tên At the lake là Unit mấy?",
    "Sách Global Success lớp mấy có Unit tên At the lake?",
    "At the lake nằm trong sách lớp nào?",
    "At the lake là bài số mấy lớp 1?",
    "Which unit has the title At the lake?",
])
def test_inverse_title_is_recognized(question):
    assert parse_reverse_unit_title_request(question) is not None


@pytest.mark.parametrize("question", [
    "Đưa cho tui tất cả các Unit của lớp 1",
    "Cho tất cả các Unit lớp 4",
    "Tên Unit 7 lớp 3 là gì?",
    "Unit 7 có nội dung gì",
    'Từ "lake" xuất hiện ở các Unit nào?',
    "Unit nào chứa từ lake?",
    "Lớp 1 có bao nhiêu Unit?",
    "Từ vựng Unit 2 lớp 3 có gì?",
    "Unit 1 trang mấy lớp 1?",
    "Nghĩa từ 'At the lake' là gì?",
    "What does lake mean?",
    "Which units teach about weather?",
    "Which units include the word school?",
    "Cho xem ví dụ Unit 1 lớp 6",
])
def test_other_tasks_are_not_stolen(question):
    assert parse_reverse_unit_title_request(question) is None


def _row(grade, volume, unit, title):
    return {
        "grade": str(grade), "volume": str(volume),
        "unit_number": str(unit), "unit_title": title,
        "graph": f"urn:alphamini:kb-v3:source:{grade:064x}",
        "block": f"d{grade:032x}-p0020-b0001", "page": "20",
    }


def test_matcher_does_not_depend_on_known_titles_or_numeric_unit_ids():
    rows = [
        _row(3, 1, 4, "Planet Explorers"),
        _row(9, 1, 10, "The City of Stars"),
        _row(12, 1, 6, "My New Adventures"),
        _row(8, 1, 4, "PLANETEXPLORERS"),
    ]
    for row in rows:
        title = row["unit_title"]
        question = f'"{title}" là Unit mấy của lớp nào?'
        req = parse_reverse_unit_title_request(question)
        assert req is not None
        found = _title_matches(question, req, rows)
        assert row in found
    # Case/spacing-only OCR joining must be accepted, but different titles
    # and word subsets must not be treated as equal.
    req = parse_reverse_unit_title_request(
        'Unit có tên "Planet Explorers" thuộc lớp nào?'
    )
    match = _title_matches("Planet Explorers", req, rows)
    assert {(r["grade"], r["unit_number"]) for r in match} == {
        ("3", "4"), ("8", "4")
    }
    q = '"Planet Exp" là Unit mấy lớp nào?'
    assert _title_matches(q, parse_reverse_unit_title_request(q), rows) == []


def test_multiple_identical_titles_keep_all_classes_instead_of_guessing():
    rows = [_row(2, 1, 7, "My school"), _row(5, 1, 12, "My school"),
            _row(8, 1, 6, "My family")]
    question = '"My school" thuộc Unit mấy, lớp nào?'
    found = _title_matches(question, parse_reverse_unit_title_request(question), rows)
    assert {(r["grade"], r["unit_number"]) for r in found} == {
        ("2", "7"), ("5", "12")
    }


def test_quoted_multiple_titles_can_return_all_verified_matches():
    question = 'Unit nào có tên "Moon Walk" và "Star Gazing"?'
    req = parse_reverse_unit_title_request(question)
    rows = [_row(1, 1, 8, "Moon Walk"),
            _row(11, 1, 2, "Star Gazing"),
            _row(12, 1, 3, "Sea Storm")]
    assert req is not None
    assert len(req.explicit_titles) == 2
    found = _title_matches(question, req, rows)
    assert len(found) == 2


@pytest.mark.parametrize('query', [
    'Tên Unit At the lake thuộc lớp nào?',
    'Tựa đề của bài At the lake ở lớp nào?',
    'Bài tên At the lake là Unit mấy?',
])
def test_unquoted_question_prefixes_do_not_pollute_the_title(query):
    rows = [_row(1, 1, 12, 'At the lake'), _row(1, 1, 11, 'At the bus stop')]
    req = parse_reverse_unit_title_request(query)
    assert req is not None
    found = _title_matches(query, req, rows)
    assert len(found) == 1 and found[0]['unit_number'] == '12'


def test_unquoted_ocr_join_after_question_prefix_is_exact():
    rows = [_row(8, 1, 7, 'ENVIRONMENTALPROTECTION')]
    query = 'Tên Unit Environmental Protection thuộc lớp nào?'
    req = parse_reverse_unit_title_request(query)
    assert req is not None
    assert _title_matches(query, req, rows) == rows


def test_ambiguous_source_headings_are_all_returned_with_provenance(monkeypatch):
    from types import SimpleNamespace
    from src.question_answering import source_unit_catalogue_v3 as cat
    from src.question_answering.source_unit_reverse_title_v3 import answer_reverse_unit_title

    rows = [_row(2, 1, 7, 'My school'), _row(5, 1, 12, 'My school')]
    graphs = [row['graph'] for row in rows]
    index = SimpleNamespace(
        dataset_graphs=graphs,
        dataset_books={
            row['graph']: [SimpleNamespace(
                grade=int(row['grade']), volume=int(row['volume'])
            )] for row in rows
        },
    )
    service = SimpleNamespace(_graph_index=lambda: index, context=None)
    monkeypatch.setattr(
        cat, 'answer_source_unit_catalogue',
        lambda *_args, **_kwargs: SimpleNamespace(
            rows=rows, error=None, sparql_query='SELECT ?unit WHERE {}',
        ),
    )
    question = '"My school" là Unit mấy của lớp nào?'
    answer = answer_reverse_unit_title(
        service, question, parse_reverse_unit_title_request(question),
    )
    assert answer.error is None and len(answer.rows) == 2
    assert len(answer.graphs) == 2
    assert all(row['block'] and row['page'] and row['graph'] for row in answer.rows)
    assert 'lớp 2' in answer.answer_text.casefold() and 'lớp 5' in answer.answer_text.casefold()
    assert answer.intent.intent == 'CLARIFICATION_NEEDED'
    scoped = '"My school" là Unit mấy của lớp 2?'
    answer = answer_reverse_unit_title(
        service, scoped, parse_reverse_unit_title_request(scoped),
    )
    assert answer.error is None and len(answer.rows) == 1
    assert answer.rows[0]['grade'] == '2'


def test_unquoted_title_is_full_match_not_random_source_keyword():
    rows = [_row(1, 1, 7, "In the park"),
            _row(2, 1, 7, "The park"),
            _row(8, 1, 2, "Forest Adventure")]
    question = "In the park thuộc Unit mấy lớp mấy?"
    req = parse_reverse_unit_title_request(question)
    found = _title_matches(question, req, rows)
    assert len(found) == 1
    assert found[0]["unit_title"] == "In the park"
