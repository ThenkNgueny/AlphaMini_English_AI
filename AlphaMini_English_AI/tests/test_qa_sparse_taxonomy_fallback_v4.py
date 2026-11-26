"""QA sparse taxonomy recovery: source-grounded, book-agnostic, no hardcoded answers.

The source mapper can mark printed words and complete practice sentences as
"other" rather than "vocabulary"/"sentence_pattern". This regression ensures
fallback only returns live, correct-book/Unit SourceBlocks and explicitly marks
unreviewed headwords or examples (never inventing a rule/meaning/IPA).
"""
from __future__ import annotations

from src.question_answering.service import ConversationContext
from src.web.qa_backend_v3 import create_web_qa


def _qa():
    svc=create_web_qa(ConversationContext()).service
    svc.analysis_mode="kb_only"
    return svc


def _verified_book_and_raw(result, grade, volume, unit):
    assert result.error is None, result.answer_text
    assert result.rows
    assert len(result.graphs)==1
    assert {(int(row["grade"]),int(row["volume"])) for row in result.rows}=={
        (grade,volume)
    }
    assert all(row["graph"]==result.graphs[0] for row in result.rows)
    assert all(row["block"] and row["page"] for row in result.rows)
    # These rows are derived from actual indexed source graph and extracted
    # page range, not a fabricated Wordlist or Gold semantic assertion.
    assert "chưa phải" in result.answer_text or "từ OCR" in result.answer_text


def test_english_grade4_vocabulary_mislabeled_other_now_source_backed():
    result=_qa().ask("List the vocabulary in Unit 1 Grade 4 Volume 1.")
    assert result.intent.intent=="GET_VOCAB"
    _verified_book_and_raw(result,4,1,1)
    assert len(result.rows)>=4
    assert all(row["kind"]=="source_word_candidate_unreviewed"
               and row["review_status"]=="source_word_in_unit_not_glossary_approved"
               for row in result.rows)
    assert all(12<=int(row["page"])<18 for row in result.rows)
    assert "IPA" in result.answer_text


def test_vietnamese_grade1_grammar_candidates_remain_examples_not_rules():
    result=_qa().ask("Điểm ngữ pháp trong Unit 1 lớp 1 tập 1 là gì?")
    assert result.intent.intent=="GET_GRAMMAR"
    _verified_book_and_raw(result,1,1,1)
    assert 1<=len(result.rows)<=5
    assert all(row["kind"]=="source_sentence_candidate_unreviewed"
               and row["review_status"]=="source_sentence_not_grammar_rule_approved"
               for row in result.rows)
    assert all(6<=int(row["page"])<9 for row in result.rows)
    assert "chưa xác minh là quy tắc" in result.answer_text


def test_explicit_new_unit_scope_not_inherited_from_previous_question():
    svc=_qa()
    first=svc.ask("List the vocabulary in Unit 1 Grade 4 Volume 1.")
    assert first.error is None
    second=svc.ask("List the vocabulary in Unit 3 Grade 4 Volume 1.")
    assert second.intent.intent=="GET_VOCAB"
    assert not any(row["page"] in {"12","13","14","15","16","17"}
                   and row["kind"]=="source_word_candidate_unreviewed"
                   for row in second.rows)
    assert all(row["graph"]==first.graphs[0] for row in second.rows)


def test_unknown_scoped_unit_does_not_return_neighboring_source_blocks():
    result=_qa().ask("List vocabulary in Unit 99 Grade 4 Volume 1.")
    assert result.error is not None
    assert not result.rows
    assert "australia" not in result.answer_text.casefold()


def test_no_gold_approval_claim_on_fallback_rows():
    for query in (
        "List the vocabulary in Unit 1 Grade 4 Volume 1.",
        "Điểm ngữ pháp trong Unit 1 lớp 1 tập 1 là gì?",
    ):
        result=_qa().ask(query)
        assert result.error is None
        assert "đã duyệt Gold" not in result.answer_text
        assert not any(row.get("source_type")=="verified_teacher_gold"
                       for row in result.rows)
