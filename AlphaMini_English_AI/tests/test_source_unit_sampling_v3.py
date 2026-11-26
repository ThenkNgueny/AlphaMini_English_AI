"""Per-grade random Unit sampling and contextual scope-correction regressions."""
from random import Random
from types import SimpleNamespace

import pytest

from src.question_answering.entity_linker import EntityLinkingResult
from src.question_answering.intent_classifier import IntentDecision
from src.question_answering.service import ConversationContext, QAResult
from src.question_answering.source_unit_sampling_v3 import (
    UnitSampleRequest, parse_unit_sample_request, answer_unit_sample,
)


def _catalogue_stub(monkeypatch, missing_grade=None):
    rows = []
    for grade in range(1, 6):
        if grade == missing_grade:
            continue
        volumes = (1, 2) if grade >= 3 else (1,)
        for volume in volumes:
            for number in range(1, 5):
                graph = "urn:alphamini:kb-v3:source:" + f"{grade}{volume}".zfill(64)
                block = "d" + f"{grade}{volume}{number}".zfill(12) + "-p0008-b0001"
                rows.append({
                    "kind": "source_unit_catalogue",
                    "unit": f"Unit {number} – Topic {grade}-{volume}-{number}",
                    "label": f"Unit {number} – Topic {grade}-{volume}-{number}",
                    "unit_number": str(number),
                    "unit_title": f"Topic {grade}-{volume}-{number}",
                    "grade": str(grade), "volume": str(volume),
                    "page": str(8 + number), "graph": graph, "block": block,
                    "source_type": "source_pdf_unit_header",
                })

    calls = []

    def fake_catalogue(service, question, *, entities, intent):
        calls.append((question, entities.all_requested, list(entities.grades),
                      list(entities.volumes)))
        return QAResult(
            question=question, intent=intent, entities=entities,
            planned=None, sparql_query="SELECT ?g ?u WHERE {...}",
            rows=rows, graphs=sorted({r["graph"] for r in rows}),
            answer_text="Verified catalogue", error=None, context=service.context,
        )

    monkeypatch.setattr(
        "src.question_answering.source_unit_catalogue_v3.answer_source_unit_catalogue",
        fake_catalogue,
    )
    monkeypatch.setattr(
        "src.question_answering.source_unit_sampling_v3.secrets.SystemRandom",
        lambda: Random(1234),
    )
    index = SimpleNamespace(dataset_graphs=[], dataset_books={})
    for grade in range(1, 6):
        for volume in ((1, 2) if grade >= 3 else (1,)):
            graph = "urn:alphamini:kb-v3:source:" + f"{grade}{volume}".zfill(64)
            index.dataset_graphs.append(graph)
            index.dataset_books[graph] = [
                SimpleNamespace(grade=grade, volume=volume)
            ]
    service = SimpleNamespace(
        context=ConversationContext(grade=3, volume=1),
        _graph_index=lambda: index,
    )
    return service, rows, calls


@pytest.mark.parametrize("question,count", [
    ("Lấy mỗi lớp 3 unit ngẫu nhiên", 3),
    ("Mỗi lớp lấy 3 Unit random", 3),
    ("Lấy 3 Unit ngẫu nhiên mỗi lớp", 3),
    ("Select 3 random Units per grade", 3),
    ("Lấy mỗi lớp 3 Unit ngẫu nhiên từ lớp 1 đến lớp 5", 3),
    ("Lấy mỗi lớp 20 Unit ngẫu nhiên", 20),
])
def test_parse_three_units_per_grade_not_grade_three(question, count):
    request = parse_unit_sample_request(question)
    assert request is not None
    assert request.count == count
    assert request.per_grade is True
    if "từ lớp 1" in question:
        assert request.grades == (1, 2, 3, 4, 5)
    else:
        assert request.grades == ()


def test_specific_grade_request_remains_three_total_from_grade_three():
    request = parse_unit_sample_request("Lấy 3 Unit ngẫu nhiên ở lớp 3")
    assert request is not None
    assert request.count == 3
    assert request.per_grade is False
    assert request.grades == (3,)


def test_group_count_is_not_misread_as_grade_five():
    request = parse_unit_sample_request(
        "Lấy mỗi lớp 3 Unit ngẫu nhiên trong 5 lớp"
    )
    assert request is not None
    assert request.per_grade is True
    assert request.count == 3
    assert request.declared_groups == 5
    assert request.grades == ()


def test_scope_followup_inherits_previous_per_grade_sampling_request():
    ctx = ConversationContext(
        unit_sample_last=True, unit_sample_count=3,
        unit_sample_per_grade=True, unit_sample_grades=[3],
    )
    request = parse_unit_sample_request("Mỗi lớp tức 5 lớp", ctx)
    assert request == UnitSampleRequest(
        count=3, per_grade=True, grades=(), declared_groups=5, contextual=True,
    )


def test_scope_followup_requires_an_existing_sampling_referent():
    assert parse_unit_sample_request("Mỗi lớp tức 5 lớp", ConversationContext()) is None


def test_unrelated_random_exercise_and_unit_questions_are_not_hijacked():
    assert parse_unit_sample_request("Lấy 5 bài tập ngẫu nhiên từ trong 5 lớp") is None
    assert parse_unit_sample_request("Bao nhiêu Unit trong lớp 3?") is None
    assert parse_unit_sample_request("Unit 3 dạy về gì?") is None


def test_answer_returns_three_random_source_units_for_each_of_five_grades(monkeypatch):
    service, _, calls = _catalogue_stub(monkeypatch)
    question = "Lấy mỗi lớp 3 unit ngẫu nhiên"
    request = parse_unit_sample_request(question, service.context)
    result = answer_unit_sample(service, question, request)

    assert result.intent.intent == "SAMPLE_UNITS"
    assert result.error is None
    assert len(result.rows) == 15
    assert {g: sum(1 for row in result.rows if row["grade"] == g)
            for g in range(1, 6)} == {g: 3 for g in range(1, 6)}
    assert len({(r["grade"], r["volume"], r["unit_number"]) for r in result.rows}) == 15
    assert all(r["graph"] and r["block"] and r["page"] for r in result.rows)
    assert "3 Unit" in result.answer_text and "5 lớp" in result.answer_text
    assert "15 Unit" in result.answer_text
    assert calls == [("liệt kê tất cả các Unit", True, [], [])]
    assert service.context.unit_sample_last is True
    assert service.context.unit_sample_count == 3
    assert service.context.unit_sample_per_grade is True
    assert service.context.grade is None and service.context.volume is None


def test_scope_followup_resamples_all_five_grades_and_keeps_quota(monkeypatch):
    service, _, _ = _catalogue_stub(monkeypatch)
    first = "Lấy mỗi lớp 3 unit ngẫu nhiên"
    answer_unit_sample(service, first, parse_unit_sample_request(first))
    follow = "Mỗi lớp tức 5 lớp"
    request = parse_unit_sample_request(follow, service.context)
    result = answer_unit_sample(service, follow, request)
    assert result.error is None
    assert len(result.rows) == 15
    assert {g: sum(1 for row in result.rows if row["grade"] == g)
            for g in range(1, 6)} == {g: 3 for g in range(1, 6)}
    assert "5 lớp" in result.answer_text
    assert service.context.unit_sample_last is True


def test_specific_grade_random_sampling_is_not_per_grade(monkeypatch):
    service, _, _ = _catalogue_stub(monkeypatch)
    q = "Lấy 3 Unit ngẫu nhiên ở lớp 3"
    result = answer_unit_sample(service, q, parse_unit_sample_request(q))
    assert result.error is None
    assert len(result.rows) == 3
    assert {r["grade"] for r in result.rows} == {3}


def test_missing_grade_is_reported_without_borrowing_from_another_grade(monkeypatch):
    service, _, _ = _catalogue_stub(monkeypatch, missing_grade=2)
    q = "Lấy mỗi lớp 3 Unit ngẫu nhiên"
    result = answer_unit_sample(service, q, parse_unit_sample_request(q))
    assert result.error == "unit_sample_incomplete"
    assert len(result.rows) == 12
    assert {r["grade"] for r in result.rows} == {1, 3, 4, 5}


def test_chat_context_round_trip_persists_sample_operator_and_quota():
    from src.web.chat_context_v3 import context_to_metadata, restore_chat_context
    context = ConversationContext(
        unit_sample_last=True, unit_sample_count=3,
        unit_sample_per_grade=True, unit_sample_grades=[1, 2, 3, 4, 5],
        unit_sample_declared_groups=5,
    )
    state = context_to_metadata(context)
    restored = restore_chat_context([
        {"role": "user", "content": "Lấy mỗi lớp 3 Unit ngẫu nhiên"},
        {"role": "assistant", "meta": {"intent": "SAMPLE_UNITS",
         "qa_context_v3": state}},
    ])
    assert restored.unit_sample_last is True
    assert restored.unit_sample_count == 3
    assert restored.unit_sample_per_grade is True
    assert restored.unit_sample_grades == [1, 2, 3, 4, 5]
    assert parse_unit_sample_request("Mỗi lớp tức 5 lớp", restored).contextual


def test_legacy_wrong_list_answer_plus_clarification_recovers_original_sample_intent():
    from src.web.chat_context_v3 import context_to_metadata, restore_chat_context
    empty_state = context_to_metadata(ConversationContext())
    history = [
        {"role": "user", "content": "Lấy mỗi lớp 3 unit ngẫu nhiên"},
        {"role": "assistant", "content": "Tìm thấy 3 Unit trong lớp 3.",
         "meta": {"intent": "LIST_UNITS", "row_count": 3,
                  "dataset": "AlphaminiEnglishAi", "graph": None}},
        {"role": "user", "content": "Mỗi lớp tức 5 lớp"},
        {"role": "assistant", "content": "Chưa xác định loại câu hỏi.",
         "meta": {"intent": "CLARIFICATION_NEEDED", "row_count": 0,
                  "error": "unrecognized_intent", "dataset": "AlphaminiEnglishAi",
                  "graph": None, "qa_context_v3": empty_state}},
    ]
    restored = restore_chat_context(history)
    assert restored.unit_sample_last is True
    assert restored.unit_sample_count == 3
    assert restored.unit_sample_per_grade is True
    request = parse_unit_sample_request("Mỗi lớp tức 5 lớp", restored)
    assert request is not None and request.contextual
    assert request.declared_groups == 5


def test_malformed_sample_metadata_is_rejected():
    from src.web.chat_context_v3 import context_to_metadata, restore_chat_context
    state = context_to_metadata(ConversationContext())
    state.update({
        "unit_sample_last": True, "unit_sample_count": True,
        "unit_sample_per_grade": True, "unit_sample_grades": [1, 2, 9, 13, "3"],
        "unit_sample_declared_groups": 99,
    })
    restored = restore_chat_context([
        {"role": "assistant", "meta": {"qa_context_v3": state}},
    ])
    assert restored.unit_sample_last is True
    assert restored.unit_sample_count is None
    assert restored.unit_sample_grades == [1, 2, 9]
    assert restored.unit_sample_declared_groups is None


def test_unrelated_clarification_keeps_existing_unit_count_referent():
    from src.web.chat_context_v3 import context_to_metadata, restore_chat_context
    context = ConversationContext(unit_count_last=True, grade=None, volume=None)
    state = context_to_metadata(context)
    restored = restore_chat_context([
        {"role": "user", "content": "tất cả trong 5 lớp"},
        {"role": "assistant", "meta": {
            "intent": "CLARIFICATION_NEEDED", "qa_context_v3": state,
        }},
    ])
    assert restored.unit_count_last is True
