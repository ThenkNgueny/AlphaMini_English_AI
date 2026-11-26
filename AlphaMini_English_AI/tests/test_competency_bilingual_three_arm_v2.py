"""Benchmark v2 must remain bilingual, source pinned and non-fabricated."""
from __future__ import annotations

import copy
import json
from collections import Counter

import pytest

from scripts.competency_gold_v1 import CANDIDATES, select_bilingual_cases
from scripts.freeze_silver_benchmark_v2 import check as check_three_arms


def _sample():
    fixture = json.loads(CANDIDATES.read_text("utf8"))
    return select_bilingual_cases(fixture["cases"], 28)


def test_balanced_28_questions_cover_all_14_natural_language_competencies():
    cases = _sample()
    assert len(cases) == 28
    assert Counter(c["language"] for c in cases) == {"vi": 14, "en": 14}
    assert {c["grade"] for c in cases} == set(range(1, 13))
    assert {c["cq_id"] for c in cases} == {
        f"CQ{i:02d}" for i in range(1, 17) if i not in (14, 15)
    }
    for i in range(0, 28, 2):
        vi, en = cases[i:i + 2]
        assert vi["language"] == "vi" and en["language"] == "en"
        assert vi["id"].rsplit("-", 1)[0] == en["id"].rsplit("-", 1)[0]
        assert vi["expected"] == en["expected"]


def _three_arms():
    from hashlib import sha256
    fixture = json.loads(CANDIDATES.read_text("utf8"))
    sample = select_bilingual_cases(fixture["cases"], 28)
    # Capture mock pinned tests once, never fetch real QA or mutate Fuseki.
    from scripts.competency_gold_v1 import ROOT
    from src.kb.source_coverage_v1 import build_source_coverage
    inv = build_source_coverage()
    sample_sha = sha256(json.dumps(
        [(c["id"], c["evidence_signature"]) for c in sample],
        ensure_ascii=False, sort_keys=True).encode("utf8")).hexdigest()
    src_sha = sha256(json.dumps(sorted(
        (s["source_sha256"], s["dataset_sha256"])
        for s in inv["slots"] if s["registered"]),
        separators=(",", ":")).encode("utf8")).hexdigest()
    from scripts.competency_rubrics_v2 import RUBRIC_VERSION
    from src.ingestion.grade_collections import ALL_VOLUMES
    policy_sha = sha256(json.dumps(
        sorted((int(g), list(v)) for g, v in ALL_VOLUMES.items()),
        separators=(",", ":")).encode("utf8")).hexdigest()
    common = {
        "status": "SILVER_MACHINE_ONLY_NOT_GOLD",
        "fixture_sha256": sha256(CANDIDATES.read_bytes()).hexdigest(),
        "coverage_inventory_sha256": inv["inventory_sha256"],
        "source_inventory": fixture["source_inventory"],
        "ontology_sha256": sha256((ROOT / "ontology/education.ttl").read_bytes()).hexdigest(),
        "rubric_version": RUBRIC_VERSION,
        "configured_grade_volume_policy_sha256": policy_sha,
        "rubric_code_sha256": sha256(
            (ROOT / "scripts/competency_rubrics_v2.py").read_bytes()).hexdigest(),
        "sample_strategy": "stratified_balanced",
        "selected_cases_sha256": sample_sha,
        "local_source_dataset_snapshot_sha256": src_sha,
        "ollama_enabled": False,
        "executed": 28,
        "cases": [
            {"id": c["id"], "cq_id": c["cq_id"], "grade": c["grade"],
             "language": c["language"], "evidence_signature": c["evidence_signature"],
             "verdict": "FAIL"} for c in sample
        ],
    }
    return {mode: {**copy.deepcopy(common), "mode": mode}
            for mode in ("kb", "rag", "hybrid")}


def test_three_arm_silver_lock_rejects_rubric_change_or_case_set_change():
    mock = _three_arms()
    assert check_three_arms(mock)["status"] == (
        "OBSERVATIONAL_SOURCE_CONTRACT_SILVER_LOCKED_NOT_GOLD")
    mock["rag"]["cases"][0]["evidence_signature"] = "tampered"
    with pytest.raises(ValueError, match="DIFFERENT_CASE_OR_SIGNATURE"):
        check_three_arms(mock)
    mock = _three_arms()
    mock["hybrid"]["rubric_code_sha256"] = "tampered"
    with pytest.raises(ValueError, match="INCONSISTENT_THREE_ARM_FIELD"):
        check_three_arms(mock)


def test_three_arm_lock_does_not_certify_ontology_causal_effect():
    artifact = check_three_arms(_three_arms())
    assert artifact["ontology_effect_inferred"] is False
    assert artifact["human_approved_gold_cases"] == 0
    assert artifact["isolated_fuseki_graph_revision_verified"] is False
