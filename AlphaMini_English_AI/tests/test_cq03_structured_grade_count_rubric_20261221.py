"""CQ03: grade counts must cover every registered volume, with valid unit links."""
from copy import deepcopy
import pytest

from scripts.competency_rubrics_v2 import score_case
from src.kb.source_coverage_v1 import coverage_scope


def _registered_scope():
    return coverage_scope({"slots": [
        {"grade": 4, "volume": i, "status": "SOURCE_DATASET_COMPLETE",
         "registered": True, "source_sha256": k*64, "total_pages": 90}
        for i, k in ((1, "a"), (2, "b"))
    ]}, grade=4)


def _row(i, k, *, start=1):
    graph = "urn:alphamini:kb-v3:source:" + k*64
    sources = [{"unit": str(start+j), "page": str(8+j),
                "block": f"d{k*24}-p{8+j:04d}-b0003", "graph": graph}
               for j in range(2)]
    return {"grade": "4", "volume": str(i), "count": "2", "unit_count": "2",
            "graph": graph, "kind": "verified_unit_count",
            "page": sources[0]["page"], "block": sources[0]["block"],
            "source_type": "verified_source_pdf_unit_header", "unit_sources": sources}


def _score(rows, scope=None, *, count=4, answer="Lớp 4 có 4 Unit."):
    return score_case(
        {"cq_id": "CQ03", "grade": 4, "expected": {"kind": "COUNT_FROM_PROFILES_NEEDS_REVIEW", "count": count}},
        {"intent": "COUNT", "rows": rows, "answer_text": answer},
        source_scope=_registered_scope() if scope is None else scope,
    )


def test_grade_total_is_sum_of_verified_book_counts():
    result = _score([_row(1, "a"), _row(2, "b", start=3)])
    assert result["verdict"] == "PASS"
    assert result["facet_results"] == {"expected_count_displayed": True, "structured_count_matches": True}


def test_count_requires_complete_registered_scope():
    assert _score([_row(1, "a")], {"complete": False})["verdict"] == "UNSCORABLE"
    assert _score([_row(1, "a")], count=2, answer="2 Unit")["verdict"] == "FAIL"


def test_single_registered_volume():
    scope = coverage_scope({"slots": [
        {"grade": 9, "volume": 1, "status": "SOURCE_DATASET_COMPLETE",
         "registered": True, "source_sha256": "a"*64, "total_pages": 90}
    ]}, grade=9)
    assert score_case(
        {"cq_id": "CQ03", "grade": 9, "expected": {"kind": "COUNT_FROM_PROFILES_NEEDS_REVIEW", "count": 2}},
        {"intent": "COUNT", "rows": [dict(_row(1, "a"), grade="9")], "answer_text": "Grade 9 has 2 Units."},
        source_scope=scope,
    )["verdict"] == "PASS"


def test_identical_unit_numbers_across_volumes_are_distinct_books():
    assert _score([_row(1, "a"), _row(2, "b")])["verdict"] == "PASS"


@pytest.mark.parametrize("defect", [
    "duplicate_volume", "wrong_grade", "wrong_book", "untyped_row", "duplicate_unit",
    "duplicate_anchor", "wrong_child_graph", "wrong_parent_anchor", "wrong_block_page",
    "out_of_bounds", "unstructured", "mismatched_counts", "wrong_prose",
])
def test_malformed_or_wrong_scope_not_counted(defect):
    a, b = _row(1, "a"), _row(2, "b")
    answer = "Lớp 4 có 4 Unit."
    if defect == "duplicate_volume":
        b = deepcopy(a)
    elif defect == "wrong_grade":
        b["grade"] = 5
    elif defect == "wrong_book":
        b = _row(2, "c")
    elif defect == "untyped_row":
        b["kind"] = "unknown"
    elif defect == "duplicate_unit":
        b["unit_sources"][1]["unit"] = b["unit_sources"][0]["unit"]
    elif defect == "duplicate_anchor":
        b["unit_sources"][1]["page"] = b["unit_sources"][0]["page"]
        b["unit_sources"][1]["block"] = b["unit_sources"][0]["block"]
    elif defect == "wrong_child_graph":
        b["unit_sources"][1]["graph"] = a["graph"]
    elif defect == "wrong_parent_anchor":
        b["block"] = a["block"]
    elif defect == "wrong_block_page":
        b["unit_sources"][1]["page"] = "12"
    elif defect == "out_of_bounds":
        b["unit_sources"][1].update(page="91", block=f"d{'b'*24}-p0091-b0003")
    elif defect == "unstructured":
        b.pop("unit_sources")
    elif defect == "mismatched_counts":
        b["count"] = "3"
    elif defect == "wrong_prose":
        answer = "Lớp này có 2 Unit."
    assert _score([a, b], answer=answer)["verdict"] == "FAIL"
