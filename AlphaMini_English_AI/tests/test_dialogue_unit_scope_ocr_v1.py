"""Grade/Unit conversations must never leak from a different Unit."""
from src.question_answering.source_dialogue_v3 import (
    _has_suspect_ocr_spacing, _parse_turn, _in_dialogue_page_scope,
)
from src.question_answering.question_understanding_v3 import analyze_question
from tests.test_source_dialogue_per_grade_v3 import _qa, _source_row, GRAPHS


def test_original_grade8_ocr_fragment_rejected_not_fabricated():
    assert _has_suspect_ocr_spacing("Ican run 15kilometres an hour.")
    assert _parse_turn("B:Ican run 15kilometres an hour.") is None
    assert _parse_turn("B: I can run 15 kilometres an hour.") == (
        "B", "I can run 15 kilometres an hour.",
    )


def test_unit_scope_excludes_wrong_source_pdf_page():
    graph = GRAPHS[4]
    spans = [(graph, 73, 83)]
    assert not _in_dialogue_page_scope(_source_row(4, 23, 54, "A: Are you okay?"), spans, [])
    assert _in_dialogue_page_scope(_source_row(4, 73, 54, "A: Are you okay?"), spans, [])
    assert not _in_dialogue_page_scope(_source_row(4, 83, 54, "A: Are you okay?"), spans, [])
    assert not _in_dialogue_page_scope(_source_row(4, 74, 54, "A: Are you okay?"), spans, [23])


def test_requested_unit_does_not_return_wrong_unit_dialogue(monkeypatch):
    from src.question_answering import source_dialogue_v3
    rows = [
        _source_row(4, 23, 1, "A: What do you want?"),
        _source_row(4, 23, 2, "B: I want water."),
        _source_row(4, 74, 1, "A: Where are you going?"),
        _source_row(4, 74, 2, "B: I am going to school."),
    ]
    qa, fake = _qa(source_rows=rows)
    monkeypatch.setattr(source_dialogue_v3, '_dialogue_unit_page_ranges',
                        lambda svc, graphs, entities: [(GRAPHS[4], 73, 83)])
    result = qa.ask("Lấy một đoạn hội thoại Unit 7 lớp 4")
    assert result.intent.intent == "GET_DIALOGUE"
    assert len(result.rows) == 2
    assert {r["page"] for r in result.rows} == {"74"}
    assert "trang PDF" not in result.answer_text.lower() or "74" in result.answer_text
    assert "23" not in result.answer_text
    assert "SourceBlock:" not in result.answer_text
    assert all(row["block"] not in result.answer_text for row in result.rows)
    assert "A: Where are you going?" in result.answer_text


def test_missing_unit_scope_fails_closed(monkeypatch):
    from src.question_answering import source_dialogue_v3
    qa, fake = _qa(source_rows=[
        _source_row(4, 23, 1, "A: What do you want?"),
        _source_row(4, 23, 2, "B: I want water."),
    ])
    monkeypatch.setattr(source_dialogue_v3, '_dialogue_unit_page_ranges',
                        lambda svc, graphs, entities: [])
    result = qa.ask("Lấy một đoạn hội thoại Unit 7 lớp 4")
    assert result.error == "dialogue_unit_scope_missing"
    assert result.rows == []
    assert "What do you want" not in result.answer_text
    assert not fake.queries
