"""Regression tests: a benchmark may never self-certify unreviewed QA answers."""
import pytest

from scripts.qa_gold_acceptance_v3 import _test_case_schema, _clean


def test_no_review_is_rejected_even_when_answer_matches():
    sha="a"*64
    from pathlib import Path
    missing=Path("missing")
    case={
        "id":"qa-001","question":"What is on page 1 in grade 1?",
        "intent":"GET_PAGE_CONTENT","grade":1,"volume":1,"page":1,
        "source_sha256":sha,
        "expected_text":["apple"],"source_block_ids":["a"],
        "review_status":"PENDING","reviewer":"automated",
    }
    problems=_test_case_schema(case,{sha:(1,1,missing)})
    assert "NOT_INDEPENDENTLY_APPROVED" in problems
    assert "MISSING_HUMAN_REVIEWER" in problems


def test_wrong_source_sha_and_grade_fail_closed():
    case={"id":"qa-001","review_status":"APPROVED","reviewer":"teacher A",
          "question":"What is on page 1 in grade 2?","intent":"GET_PAGE_CONTENT",
          "source_sha256":"b"*64,"grade":2,"volume":1,"page":1,
          "expected_text":["apple"],"source_block_ids":["block"]}
    problems=_test_case_schema(case,{})
    assert "UNKNOWN_SOURCE_SHA" in problems


def test_reviewed_out_of_pdf_page_is_valid_no_answer_gold(tmp_path):
    import json
    sha="a"*64
    folder=tmp_path/"ds-demo"
    folder.mkdir()
    (folder/"dataset.json").write_text(json.dumps({
        "total_pages":77,"pages":[{"page_number":1,"blocks":[]}]
    }),encoding="utf-8")
    case={
        "id":"qa-negative","question":"What is on page 999 in grade 2 volume 1?",
        "intent":"GET_PAGE_CONTENT","language":"en",
        "review_status":"APPROVED","reviewer":"English teacher",
        "source_sha256":sha,"grade":2,"volume":1,"page":999,
        "source_block_ids":[],"expected_text":[],"expected_empty":True,
        "no_answer_basis":"PAGE_OUTSIDE_PDF",
    }
    assert _test_case_schema(case,{sha:(2,1,folder)})==[]
    case["page"]=2
    assert "UNPROCESSED_PAGE" in _test_case_schema(case,{sha:(2,1,folder)})


def test_english_vietnamese_casefold_whitespace_normalization():
    assert _clean("  HỌC  SINH ")==_clean("học sinh")
