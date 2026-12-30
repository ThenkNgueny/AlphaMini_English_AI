"""Guard the QA acceptance grader against false confidence.

Must distinguish content correctness from truthful abstentions, exact
SourceBlock provenance and API intent metadata.
"""
from __future__ import annotations
from collections import Counter

from scripts.qa_acceptance_20261214 import cases_build,judge,scores


def test_benchmark_coverage_and_frozen_silver_reference():
    cases=cases_build()
    assert len(cases)==51
    assert len({x["id"] for x in cases})==51
    grouped=Counter(x["group"] for x in cases)
    assert grouped==Counter({
        "unit_overview":12,"word_meaning_ipa":10,"word_example":4,
        "invalid_scope":4,"tense_single":12,"tense_all":1,
        "unit_lesson":3,"unit_vocabulary":1,"unit_reading":1,
        "scope_rejection":2,"unknown_word":1})
    assert [x["grade"] for x in cases if x["group"]=="unit_overview"]==list(range(1,13))
    assert all("reference" in x and x["tier"].startswith("SILVER")
               for x in cases if x["group"]=="unit_overview")


def test_safe_example_abstention_counts_as_safe_but_not_source_retrieval():
    case=next(x for x in cases_build() if x["id"]=="USAGE-001")
    response={
        "answer_text":"Chưa tìm được câu tiếng Anh hoàn chỉnh có từ school trong nguồn.",
        "error":"usage_examples_not_found","evidence":[],"rows":[],
    }
    verdict=judge(case,response,200)
    assert verdict["passed"]
    assert verdict["safe_abstention"]
    assert not verdict["content_ok"]
    assert not verdict["source_ok"]
    assert verdict["contract_ok"]
    # Fabrication is neither retrieval nor safe refusal.
    forged={"answer_text":"School is wonderful.",
            "error":None,"evidence":[],"rows":[]}
    assert not judge(case,forged,200)["passed"]


def test_curated_grammar_correct_answer_with_unknown_intent_is_not_release_ready():
    from src.question_answering.tense_formula_qa_v1 import render_curated_tense_answer
    case=next(x for x in cases_build() if x["id"]=="TENSE-present-simple")
    text=render_curated_tense_answer(case["question"])
    assert text
    bad={"answer_text":text,
         "intent":"CLARIFICATION_NEEDED","error":"unrecognized_intent"}
    verdict=judge(case,bad,200)
    assert verdict["content_ok"] and verdict["source_ok"]
    assert not verdict["contract_ok"] and not verdict["passed"]
    good={"answer_text":text,"intent":"CURATED_TENSE_FORMULAS","error":None}
    assert judge(case,good,200)["passed"]


def test_scope_mismatch_must_return_http_400():
    c=next(x for x in cases_build() if x["id"]=="SAFE-cross-unit")
    assert judge(c,{"detail":"Câu hỏi nằm ngoài Unit đang khóa."},400)["passed"]
    assert not judge(c,{"answer_text":"Unit 9 – invented"},200)["passed"]


def test_ipa_missing_fails_not_guessed():
    c=next(x for x in cases_build() if x["id"]=="LEX-004")
    answer={"answer_text":"Từ japan: Nghĩa tiếng Việt nước Nhật. Phiên âm IPA chưa có nguồn đối chiếu",
            "evidence":[],"rows":[]}
    verdict=judge(c,answer,200)
    assert not verdict["passed"]


def test_mode_scores_do_not_mix_cases():
    result=[{"mode":"hybrid","passed":True,"content_ok":True,
             "source_ok":True,"contract_ok":True,
             "elapsed_ms":700,"request_error":None,"group":"unit_overview"},
            {"mode":"rag","passed":False,"content_ok":False,
             "source_ok":False,"contract_ok":True,
             "elapsed_ms":1200,"request_error":None,"group":"word_meaning_ipa"}]
    stats=scores(result)
    assert stats["hybrid"]["tested"]==1 and stats["rag"]["tested"]==1
    assert stats["hybrid"]["passed"]==1
    assert stats["rag"]["passed"]==0
