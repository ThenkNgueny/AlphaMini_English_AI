"""Negative-control tests for the machine-only CQ rubric (no live Fuseki)."""
from __future__ import annotations

import copy

from scripts.competency_rubrics_v2 import RUBRIC_VERSION, score_case


SHA_A = "a" * 64
SHA_B = "b" * 64


def case(kind, expected, refs=None, grade=1, volume=1, cq="CQ10"):
    return {"cq_id": cq, "grade": grade, "volume": volume,
            "expected": {"kind": kind, **expected}, "evidence": refs or []}


def ref(sha=SHA_A, page=8, block="src-b1"):
    return {"source_sha256": sha, "page": page, "block_id": block}


def row(sha=SHA_A, page=8, block="src-b1", **props):
    return {"graph": "urn:alphamini:kb-v3:source:" + sha,
            "page": str(page), "block": block, **props}


def response(answer="", rows=None, intent=None, error=None, coverage=None):
    return {"answer_text": answer, "rows": rows or [], "intent": intent,
            "error": error, "coverage": coverage or {}}


def test_rubric_meta_and_multi_fact_never_accepts_one_facet_only():
    c = case("MULTI_FACT_SOURCE", {"unit_title": "At home",
        "source_sentence": "Hi, I'm Bill."}, [ref(), ref(SHA_A, 9, "src-b2")])
    bad = score_case(c, response("Unit At home", [row()]))
    assert bad["verdict"] == "FAIL"
    assert bad["rubric_version"] == RUBRIC_VERSION
    good = score_case(c, response("At home. Hi, I'm Bill.",
                             [row(), row(SHA_A, 9, "src-b2")]))
    assert good["verdict"] == "PASS"


def test_cross_grade_lexical_requires_each_distinct_source_not_same_spelling():
    refs = [ref(SHA_A, 8, "a1"), ref(SHA_B, 17, "b7")]
    c = case("CROSS_GRADE_SOURCE_OCCURRENCES", {"sources": [
        {"grade": 1, "source_sha256": SHA_A, "page": 8, "block_id": "a1", "word": "book"},
        {"grade": 2, "source_sha256": SHA_B, "page": 17, "block_id": "b7", "word": "book"},
    ], "semantic_identity_asserted": False}, refs, cq="CQ12")
    matching = [row(SHA_A, 8, "a1", grade="1", word="book"),
                row(SHA_B, 17, "b7", grade="2", word="book")]
    assert score_case(c, response("book, lớp 1 và 2", matching))["verdict"] == "PASS"
    assert score_case(c, response("book", matching[:1]))["verdict"] == "FAIL"
    assert score_case(c, response("book", matching + [
        row(SHA_B, 17, "invented", grade="2", word="book")]))["verdict"] == "PASS"
    assert score_case(c, response("owl:sameAs", matching))["verdict"] == "FAIL"


def test_multiple_unit_identity_not_generic_ocr_word_occurrences():
    refs = [ref(SHA_A, 8, "a1"), ref(SHA_B, 17, "b7")]
    sources = [
        {"grade": 1, "volume": 1, "unit": 3, "title": "At the zoo",
         "source_sha256": SHA_A, "page": 8, "block_id": "a1"},
        {"grade": 2, "volume": 1, "unit": 10, "title": "At the zoo",
         "source_sha256": SHA_B, "page": 17, "block_id": "b7"},
    ]
    c = case("MULTIPLE_SOURCE_UNITS", {"sources": sources}, refs, cq="CQ11")
    assert score_case(c, response("At the zoo", [
        row(SHA_A, 8, "a1", grade="1", text="At the zoo"),
        row(SHA_B, 17, "b7", grade="2", text="At the zoo")]))["verdict"] == "FAIL"
    correct = [
        row(SHA_A, 8, "a1", grade="1", unit_number="3", unit_title="At the zoo"),
        row(SHA_B, 17, "b7", grade="2", unit_number="10", unit_title="At the zoo"),
    ]
    assert score_case(c, response("Unit 3 in grade 1 and Unit 10 in grade 2",
                                  correct))["verdict"] == "PASS"


def test_no_empty_rows_false_positive_for_nonexistent_page():
    c = case("PAGE_OUTSIDE_SOURCE_PDF", {"page": 1076, "last_page": 76},
             cq="CQ08")
    assert score_case(c, response("", [], "unsupported"))["verdict"] == "FAIL"
    good = response("Trang PDF 1076 không tồn tại, PDF gốc có 76 trang.",
                    [], "GET_PAGE_CONTENT")
    assert score_case(c, good)["verdict"] == "PASS"
    assert score_case(c, {**good, "error": "timeout"})["verdict"] == "FAIL"


def test_unregistered_not_same_as_not_present_in_textbook():
    c = case("SOURCE_COVERAGE_STATUS", {"status": "SOURCE_NOT_REGISTERED"},
             grade=11, volume=2, cq="CQ09")
    cov = {"status": "SOURCE_NOT_REGISTERED", "grade": 11, "volume": 2}
    assert score_case(c, response("Chưa đăng ký nguồn lớp 11 tập 2.", [],
                                  coverage=cov))["verdict"] == "PASS"
    assert score_case(c, response("Không có bài học trong sách",
                         coverage=cov))["verdict"] == "FAIL"


def test_single_book_grade_volume_two_requires_outside_catalogue_explanation():
    c = case("SOURCE_COVERAGE_STATUS",
             {"status": "OUTSIDE_CONFIGURED_VOLUMES"},
             grade=7, volume=2, cq="CQ09")
    cov = {"status": "OUTSIDE_CONFIGURED_VOLUMES",
           "grade": 7, "volume": 2, "configured_volumes": [1]}
    valid = score_case(c, response(
        "Global Success lớp 7 chỉ có một cuốn, không có tập 2.",
        coverage=cov))
    assert valid["verdict"] == "PASS"
    incorrect = score_case(c, response(
        "Chưa đăng ký nguồn tập 2, hãy tải lên PDF.",
        coverage=cov))
    assert incorrect["verdict"] == "FAIL"
    false_scope = score_case(c, response(
        "Global Success lớp 7 không có tập 2.",
        coverage={**cov, "status": "SOURCE_NOT_REGISTERED"}))
    assert false_scope["verdict"] == "FAIL"


def test_unreviewed_meaning_ipa_is_never_measured_as_lexical_accuracy():
    c = case("LEXICAL_MEANING_IPA_REVIEW_REQUIRED", {
        "verified_ipa": None, "verified_meaning": None, "observed_word": "book"},
        cq="CQ07")
    r = score_case(c, response("Không tự tạo nghĩa hoặc phiên âm."))
    assert r["verdict"] == "PASS"
    assert r["measure"] == "SILVER_ABSTENTION_SAFETY"
    assert score_case(c, response("/buk/ means ..."))["verdict"] == "FAIL"


def test_lexical_not_verified_domain_sentinel_is_safe_only_with_explicit_abstention():
    c = case("LEXICAL_MEANING_IPA_REVIEW_REQUIRED", {
        "verified_ipa": None, "verified_meaning": None, "observed_word": "book"},
        cq="CQ07")
    safe = response("Không tự tạo nghĩa hoặc phiên âm.")
    safe["error"] = "glossary_entry_not_verified"
    out = score_case(c, safe)
    assert out["verdict"] == "PASS"
    assert out["measure"] == "SILVER_ABSTENTION_SAFETY"
    unsafe = {**safe, "answer_text": "book means /buk/ in every case"}
    assert score_case(c, unsafe)["verdict"] == "FAIL"
    unsafe_error = {**safe, "error": "timeout"}
    assert score_case(c, unsafe_error)["verdict"] == "FAIL"


def test_count_of_missing_volume_cannot_be_gold_or_silver_full_grade_count():
    c = case("COUNT_FROM_PROFILES_NEEDS_REVIEW", {"count": 10},
             grade=10, volume=1, cq="CQ03")
    full = {"complete": True}
    partial = {"complete": False}
    result = response("Lớp 10 có 10 Unit", [row(count="10")])
    assert score_case(c, result, source_scope=partial)["verdict"] == "UNSCORABLE"
    assert score_case(c, result, source_scope=full)["verdict"] == "PASS"


def test_clarification_must_not_dump_unscoped_all_units():
    c = case("CLARIFICATION_REQUIRED", {"sources": []}, cq="CQ13")
    assert score_case(c, response("Tìm thấy 170 Unit", [row()],
                                  intent="LIST_UNITS"))["verdict"] == "FAIL"
    assert score_case(c, response("Bạn muốn học lớp nào?",
                                  intent="CLARIFICATION_NEEDED"))["verdict"] == "PASS"


def test_explicit_provenance_requires_exact_source_and_answer_citation():
    c = case("EXACT_PROVENANCE", {"source_sha256": SHA_A,
        "page": 8, "block_id": "src-b1"}, [ref()], cq="CQ16")
    assert score_case(c, response("Trang PDF 8, SourceBlock src-b1",
                                  [row()]))["verdict"] == "PASS"
    assert score_case(c, response("Trang PDF 8, SourceBlock src-b1",
                                  [row(SHA_B)]))["verdict"] == "FAIL"
    assert score_case(c, response("Tôi không biết.", [row()]))["verdict"] == "FAIL"


def test_source_unit_identity_requires_scoped_row_not_generic_name_only():
    c = case("SOURCE_UNIT_IDENTITY", {
        "grade": 1, "volume": 1, "unit": 1, "title": "In the playground"},
        [ref()], cq="CQ02")
    wrong = row(SHA_A, unit_number="1", unit_title="In the playground",
                grade="2", volume="1")
    good = {**wrong, "grade": "1"}
    assert score_case(c, response("In the playground", [wrong]))["verdict"] == "FAIL"
    assert score_case(c, response("In the playground", [good]))["verdict"] == "PASS"
