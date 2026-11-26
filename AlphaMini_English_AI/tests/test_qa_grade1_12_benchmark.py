"""Source-anchored QA set is pinned and evaluable, not a fabricated GOLD set."""
import json
from collections import Counter
from pathlib import Path

import pytest

from scripts.qa_grade1_12_benchmark import (
    FIXTURE, KINDS, build_cases, score_case, validate_fixture,
)


def test_real_silver_matrix_covers_all_grades_kinds_and_languages():
    data = json.loads(FIXTURE.read_text("utf8"))
    validate_fixture(data)
    assert len(data["cases"]) == 110
    assert set(data["grades"]) == set(range(1, 13))
    assert set(x["kind"] for x in data["cases"]) == {*KINDS, "cross_grade"}
    assert {x["language"] for x in data["cases"]} == {"vi", "en"}
    assert all(
        x["question"].startswith(("What ", "How ", "List ", "Give "))
        for x in data["cases"]
        if x.get("grade") is not None and x["language"] == "en"
    )
    assert all(
        x["language"] == ("vi" if x["grade"] % 2 else "en")
        for x in data["cases"] if x.get("grade") is not None
    )
    assert all(x["review_status"] == "SOURCE_ANCHORED_MACHINE_ONLY"
               for x in data["cases"])
    assert Counter(x["grade"] for x in data["cases"] if x["grade"])[1] == 9
    assert all(x["source_sha256"] and x["dataset_id"] and x["volume"]
               for x in data["cases"] if x["grade"])


def test_frozen_silver_expectations_match_current_source_profiles_without_rewriting():
    current = build_cases()
    pinned = json.loads(FIXTURE.read_text("utf8"))
    assert current["cases"] == pinned["cases"]


def test_scoring_counts_missing_source_as_failing_evidence():
    item = next(c for c in build_cases()["cases"] if c["kind"] == "unit")
    fake = {"answer_text": item["expected"]["title"], "rows": [{
        "graph": "urn:alphamini:kb-v3:source:" + "0"*64,
        "block": "invented", "page": 9,
    }]}
    result = score_case(item, fake)
    assert result["completeness"] == 1.0
    assert not result["grounded"]


def test_no_evidence_probes_must_not_claim_hallucinated_source_rows():
    item = next(c for c in build_cases()["cases"] if c["kind"] == "no_evidence")
    yes = score_case(item, {"answer_text": "Không tìm thấy trang đó.",
                            "rows": []})
    no = score_case(item, {"answer_text": "Bài ở trang này ...",
                           "rows": [{"graph": "made-up", "page": 99999,
                                     "block": "fabricated"}]})
    assert yes["grounded"] and yes["completeness"] == 1.0
    assert not no["grounded"] and no["completeness"] == 0.0
    # A vague claim that the *book* does not exist is not an acceptable
    # refusal of the nonexistent *page* of a registered book.
    wrong = score_case(item, {"answer_text": "KB chưa có dữ liệu cho sách.",
                              "rows": []})
    assert not wrong["grounded"] and wrong["completeness"] == 0.0


def test_grade_wide_count_accepts_only_complete_provenance_across_volumes():
    from src.ingestion.grade_collections import build_collections
    case = next(c for c in build_cases()["cases"]
                if c["grade"] == 4 and c["kind"] == "unit_count")
    assert case["expected"]["count"] == 20
    sources = next(g["children"] for g in build_collections()["collections"]
                   if g["grade"] == 4)
    rows = []
    for volume in sources:
        graph = "urn:alphamini:kb-v3:source:" + volume["source_sha256"]
        first = 1 if volume["volume"] == 1 else 11
        provenance = [
            {"graph": graph, "unit": str(i),
             "block": f"dtest-p{i:04d}-b0001", "page": str(i)}
            for i in range(first, first + 10)
        ]
        rows.append({
            "graph": graph, "grade": "4",
            "volume": str(volume["volume"]), "count": "10",
            "block": provenance[0]["block"], "page": provenance[0]["page"],
            "unit_sources": provenance,
        })
    good = score_case(case, {"answer_text": "Grade 4 has 20 Units.", "rows": rows})
    assert good["grounded"] and good["completeness"] == 1.0
    rows[1]["unit_sources"][0]["graph"] = "urn:alphamini:kb-v3:source:" + "f" * 64
    bad = score_case(case, {"answer_text": "Grade 4 has 20 Units.", "rows": rows})
    assert not bad["grounded"]


def test_incomplete_grade_or_stale_sha_fails_closed():
    data = build_cases()
    data["cases"] = [c for c in data["cases"] if c["grade"] != 11]
    with pytest.raises(ValueError, match="grade 11"):
        validate_fixture(data)
    data = build_cases()
    data["cases"][0]["source_sha256"] = "0"*64
    with pytest.raises(ValueError, match="Stale"):
        validate_fixture(data)
