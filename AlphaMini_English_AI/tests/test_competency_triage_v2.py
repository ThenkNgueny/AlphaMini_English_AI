"""Fail-closed, data-only follow-up from same 28-case Silver benchmark."""
from __future__ import annotations

import json
import copy
from pathlib import Path

import pytest

from scripts.triage_competency_remediation_v2 import generate


ROOT = Path(__file__).resolve().parents[1]


def _reports():
    lock = json.loads((ROOT / "data/reports/qa/competency_silver_three_arm_lock_v2.json")
                      .read_text("utf8"))
    cases = {arm: json.loads(
        (ROOT / f"data/reports/qa/competency_v2_final_{arm}_28.json").read_text("utf8"))
        for arm in ("kb", "rag", "hybrid")}
    return lock, cases


def test_risk_triage_never_claims_gold_or_publishes_rule():
    lock, runs = _reports()
    result = generate(lock, runs)
    assert result["status"] == "SILVER_EVALUATION_BACKLOG_NOT_GOLD_OR_ONTOLOGY_RULES"
    assert result["affected_cases"] > 0
    assert result["cases"]
    assert {r["priority"] for r in result["cases"]}.issubset({1, 2, 3})
    assert len({r["id"] for r in result["cases"]}) == len(result["cases"])
    assert all(r["hybrid"] in {"PASS", "FAIL", "UNSCORABLE"}
               for r in result["cases"])


def test_risk_triage_refuses_mismatched_locked_candidate_set():
    lock, runs = _reports()
    invalid = copy.deepcopy(runs)
    invalid["rag"]["selected_cases_sha256"] = "wrong"
    with pytest.raises(ValueError, match="MISMATCHED_LOCK_AND_RUN"):
        generate(lock, invalid)
