"""Coverage must not convert an unregistered source to a closed-world negative."""
from __future__ import annotations
import copy
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.ingestion.grade_collections import ALL_VOLUMES, grade_volume, build_collections
from src.kb.source_coverage_v1 import (
    OFFICIAL, build_source_coverage, coverage_scope, current_coverage,
)
from src.web.app import app


@pytest.mark.parametrize("grade", range(7, 13))
def test_grades_7_to_12_are_single_book_and_reject_volume_two(grade):
    assert ALL_VOLUMES[grade] == (1,)
    assert grade_volume(f"Tieng-Anh-{grade}-Global-Success.pdf") == (grade, 1)
    assert grade_volume(f"Tieng-Anh-{grade}-Global-Success-Tap-1.pdf") == (grade, 1)
    assert grade_volume(f"Tieng-Anh-{grade}-Global-Success-Tap-2.pdf") is None


def test_grade_six_still_has_two_volumes():
    assert ALL_VOLUMES[6] == (1, 2)
    assert grade_volume("Tieng-Anh-6-Global-Success-Tap-2.pdf") == (6, 2)


def test_current_collection_has_16_complete_sources_and_no_missing_books():
    report = current_coverage()
    registered = [s for s in report["slots"] if s["registered"]]
    assert len(registered) == 16
    assert len(report["slots"]) == 16
    assert report["complete_source_datasets"] == 16
    assert report["unregistered_slots"] == 0
    assert report["total_ingested_pages"] == 1624
    assert report["human_gold_semantic_accuracy"] is None
    official = json.loads(OFFICIAL.read_text("utf8"))
    assert {s["source_sha256"] for s in registered} == {
        s["source_sha256"] for s in official["sources"]
    }
    assert all(s["status"] == "SOURCE_DATASET_COMPLETE" for s in registered)
    assert all(s["source_semantics"] != "TEACHER_APPROVED"
               for s in registered)


@pytest.mark.parametrize("grade,volume,expected", [
    (7, None, "REGISTERED_SCOPE_COMPLETE"),
    (7, 2, "OUTSIDE_CONFIGURED_VOLUMES"),
    (3, 2, "REGISTERED_SCOPE_COMPLETE"),
    (1, 1, "REGISTERED_SCOPE_COMPLETE"),
    (1, 2, "OUTSIDE_CONFIGURED_VOLUMES"),
    (20, None, "OUTSIDE_CONFIGURED_GRADES"),
    (None, None, "REGISTERED_SCOPE_COMPLETE"),
])
def test_coverage_scope_distinguishes_missing_registration_from_absence(
        grade, volume, expected):
    report = current_coverage()
    status = coverage_scope(report, grade=grade, volume=volume)
    assert status["status"] == expected
    if expected == "OUTSIDE_CONFIGURED_VOLUMES":
        assert status["configured_volumes"] == [1]
        assert status["source_qualifier"] == "UNSUPPORTED_BOOK_VARIANT_NOT_MISSING_SOURCE"


def test_out_of_range_page_is_a_proven_page_negative():
    report = current_coverage()
    slot = next(s for s in report["slots"]
                if s["grade"] == 3 and s["volume"] == 1)
    missing = coverage_scope(report, grade=3, volume=1,
                             page=slot["total_pages"] + 1)
    present = coverage_scope(report, grade=3, volume=1, page=1)
    assert missing["status"] == "PAGE_OUTSIDE_SOURCE_PDF"
    assert present["status"] == "PAGE_IN_REGISTERED_DATASET"


def test_fail_closed_on_registered_source_identity_tampering():
    catalog = copy.deepcopy(build_collections())
    catalog["collections"][0]["children"][0]["source_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="SHA"):
        build_source_coverage(catalogue=catalog)


def test_api_exposes_coverage_without_fuseki_or_models():
    with TestClient(app) as client:
        r = client.get("/api/chat/coverage", params={"grade": 7, "volume": 2})
    assert r.status_code == 200
    d = r.json()
    assert d["scope"]["status"] == "OUTSIDE_CONFIGURED_VOLUMES"
    assert d["complete_source_datasets"] == 16
    assert d["registered_sources"] == 16
    assert "not" in d["source_semantics"].lower() or "NOT_" in d["source_semantics"]


def test_coverage_registry_is_read_only_under_source_pdf_archive(monkeypatch, tmp_path):
    monkeypatch.setenv("ALPHAMINI_SOURCE_PDF_ROOT", str(tmp_path / "no_pdfs"))
    report = build_source_coverage()
    assert report["complete_source_datasets"] == 16
    assert report["total_ingested_pages"] == 1624
