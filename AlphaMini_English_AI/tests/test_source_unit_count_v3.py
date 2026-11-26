"""Regression suite: cross-grade counts and colloquial scope repair.

All numerical results in these tests are computed from SYNTHETIC source
headings, not copied from the actual 92-Unit Global Success corpus.
"""
from types import SimpleNamespace

import pytest

from src.question_answering.entity_linker import EntityLinkingResult
from src.question_answering.intent_classifier import IntentDecision
from src.question_answering.service import ConversationContext, QAResult
from src.question_answering.source_unit_count_v3 import (
    SourceUnitCountRequest, parse_source_unit_count, answer_source_unit_count,
)
from src.question_answering.question_understanding_v3 import analyze_question

def _stub_service(monkeypatch):
    # Two Units per physical volume; five distinct grades in eight volumes.
    books = [(1,1),(2,1),(3,1),(3,2),(4,1),(4,2),(5,1),(5,2)]
    rows = []
    for grade, volume in books:
        graph = "urn:alphamini:kb-v3:source:" + (f"{grade}{volume}"*32)
        for unit in (1,2):
            rows.append({
                "grade": str(grade), "volume": str(volume),
                "unit_number": str(unit), "unit_title": f"Topic {unit}",
                "graph": graph, "block": f"d{grade}{volume}1234567-p0012-b{unit:04d}",
                "page": str(8 + unit), "kind": "source_unit_catalogue",
            })
    # Same Unit number/source registration twice; must not double count.
    source_rows = [*rows, dict(rows[3])]
    recorded = []

    def fake_catalogue(service, question, *, entities, intent):
        recorded.append((question, list(entities.grades), list(entities.volumes)))
        return QAResult(question=question, intent=intent, entities=entities,
                        planned=None, sparql_query="SELECT ?u WHERE {...}",
                        rows=source_rows, graphs=sorted({r["graph"] for r in rows}),
                        answer_text="Source headings verified", error=None,
                        context=service.context)
    monkeypatch.setattr(
        "src.question_answering.source_unit_catalogue_v3.answer_source_unit_catalogue",
        fake_catalogue,
    )
    return SimpleNamespace(
        context=ConversationContext(grade=3, volume=1),
    ), recorded


@pytest.mark.parametrize("question,all_scope,group,book", [
    ("có tổng cộng tất cả bao nhiêu unit trong 5 cuốn sách", True, None, 5),
    ("có tất cả bao nhiêu Unit của 5 lớp?", True, 5, None),
    ("5 cuốn sách có bao nhiêu Unit?", True, None, 5),
    ("bao nhiêu Unit trong tất cả các lớp?", True, None, None),
    ("How many units in all grades?", True, None, None),
    ("Bao nhiêu Unit lớp 3?", False, None, None),
    ("bao nhiêu Unit trong lớp 3 tập 2?", False, None, None),
    ("bao nhiêu Unit từ lớp 1 đến lớp 5", False, None, None),
])
def test_parse_cardinality_not_grade_number(question,all_scope,group,book):
    request = parse_source_unit_count(question)
    assert request is not None
    assert request.all_grades == all_scope
    assert request.declared_groups == group
    assert request.declared_books == book


def test_read_all_grades_ignores_previous_selected_book(monkeypatch):
    svc, recorded = _stub_service(monkeypatch)
    question = "có tổng cộng tất cả bao nhiêu unit trong 5 cuốn sách"
    result = answer_source_unit_count(
        svc, question, parse_source_unit_count(question, svc.context),
    )
    # Synthetic corpus has 8 physical PDFs * 2 headings, NOT 92 Units.
    assert result.error is None
    assert "16 Unit" in result.answer_text
    assert "5 lớp" in result.answer_text
    assert "8 tập PDF" in result.answer_text
    assert "'5 cuốn sách'" in result.answer_text
    assert "Lớp 3: 4 Unit" in result.answer_text
    assert len(result.rows) == 8
    assert sum(int(row["count"]) for row in result.rows) == 16
    assert all(row["graph"] and row["block"] and row["page"]
               and row["unit_sources"] for row in result.rows)
    assert recorded == [("liệt kê tất cả các Unit", [], [])]
    assert svc.context.unit_count_last is True
    assert svc.context.grade is None and svc.context.volume is None


def test_followup_all_five_grades_after_count(monkeypatch):
    svc,_ = _stub_service(monkeypatch)
    first = "bao nhiêu Unit lớp 3 tập 1?"
    answer_source_unit_count(svc, first, parse_source_unit_count(first))
    assert svc.context.grade == 3
    assert svc.context.volume == 1
    follow = "tất cả trong 5 lớp"
    request = parse_source_unit_count(follow, svc.context)
    assert request is not None and request.contextual
    assert request.declared_groups == 5 and not request.grades
    next_answer = answer_source_unit_count(svc, follow, request)
    assert "16 Unit" in next_answer.answer_text
    assert "8 tập PDF" in next_answer.answer_text
    assert "Lớp 5: 4 Unit" in next_answer.answer_text
    assert svc.context.grade is None and svc.context.volume is None


@pytest.mark.parametrize("question,total,volume_rows", [
    ("bao nhiêu Unit trong lớp 3?", 4, 2),
    ("bao nhiêu Unit lớp 3 tập 2?", 2, 1),
    ("bao nhiêu Unit lớp 5?", 4, 2),
    ("bao nhiêu Unit lớp 1?", 2, 1),
    ("bao nhiêu Unit từ lớp 3 đến lớp 5?", 12, 6),
])
def test_grade_scope_not_five_grades(monkeypatch,question,total,volume_rows):
    svc,_ = _stub_service(monkeypatch)
    result = answer_source_unit_count(
        svc, question, parse_source_unit_count(question),
    )
    assert result.error is None
    assert f"**{total} Unit**" in result.answer_text
    assert len(result.rows) == volume_rows


def test_bad_five_book_reference_is_explicit(monkeypatch):
    svc,_ = _stub_service(monkeypatch)
    q = "Tổng cộng bao nhiêu Unit trong 4 cuốn sách?"
    result = answer_source_unit_count(svc,q,parse_source_unit_count(q))
    assert result.error == "ambiguous_book_group_count"
    assert "4 cuốn sách" in result.answer_text
    assert not result.rows


def test_unrelated_question_does_not_trigger_unit_count():
    context = ConversationContext()
    context.unit_count_last = True
    assert parse_source_unit_count("tìm 10 unit có từ to",context) is None
    assert parse_source_unit_count("lấy cho tui 5 Unit",context) is None
    assert parse_source_unit_count("Unit 5 dạy về gì?",context) is None
    assert parse_source_unit_count("tất cả trong 5 lớp",ConversationContext()) is None


def test_short_followup_is_contextual_only():
    ctx = ConversationContext()
    ctx.unit_count_last = True
    request = parse_source_unit_count("tất cả trong 5 lớp",ctx)
    assert request is not None
    assert request.contextual is True
    assert request.declared_groups == 5


def test_chat_metadata_persists_count_referent_across_http_requests():
    from src.web.chat_context_v3 import (
        context_to_metadata, restore_chat_context,
    )
    previous = ConversationContext(grade=None, volume=None,
                                   unit_count_last=True)
    state = context_to_metadata(previous)
    assert state["unit_count_last"] is True
    restored = restore_chat_context([
        {"role": "user",
         "content": "có tổng cộng tất cả bao nhiêu unit trong 5 cuốn sách"},
        {"role": "assistant", "content": "ignored assistant prose",
         "meta": {"qa_context_v3": state, "intent": "COUNT"}},
    ])
    assert restored.unit_count_last is True
    assert restored.grade is None and restored.volume is None
    parsed = parse_source_unit_count("tất cả trong 5 lớp", restored)
    assert parsed is not None and parsed.contextual


def test_restored_metadata_accepts_only_real_boolean_unit_count():
    from src.web.chat_context_v3 import (
        context_to_metadata, restore_chat_context,
    )
    state = context_to_metadata(ConversationContext())
    state["unit_count_last"] = "true"
    restored = restore_chat_context([
        {"role": "assistant", "meta": {"qa_context_v3": state}},
    ])
    assert restored.unit_count_last is False


@pytest.mark.parametrize("question", [
    "có tổng cộng tất cả bao nhiêu unit trong 5 cuốn sách",
    "có tất cả bao nhiêu Unit của 5 lớp?",
    "How many units in all grades?",
    "bao nhiêu Unit trong lớp 3 tập 2?",
])
def test_rule_based_nlu_uses_source_verified_unit_count_route(question):
    understood = analyze_question(question)
    assert understood.issue is None
    assert understood.intent.intent == "COUNT"
    assert understood.route == "source_unit_count"
