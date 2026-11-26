"""Matched Silver diagnosis refuses mismatched runs and avoids fake Gold."""
import copy
import pytest
from scripts.diagnose_competency_three_arm_v3 import classify, diagnose

def sample():
    from tests.test_competency_bilingual_three_arm_v2 import _three_arms
    return _three_arms()

def test_failure_classification_is_grounded():
    assert classify({"verdict":"FAIL","returned_rows":0})=="ZERO_SOURCE_RESULTS"
    assert classify({"verdict":"FAIL","error":"timeout"})=="EXECUTION_ERROR"
    assert classify({"verdict":"FAIL","returned_rows":1,"answer_text_coverage_proxy":False})=="SOURCE_TEXT_PROXY_MISS"

def test_matched_mock_reports_remain_machine_only():
    reports=sample()
    output=diagnose(reports)
    assert output["status"]=="MATCHED_SILVER_DIAGNOSTICS_NOT_GOLD"
    assert output["case_count"]==28
    assert all(output["summary"][m]["total"]==28 for m in ("kb","rag","hybrid"))
    assert output["production_changed"] is False
    assert output["review_queue"]

def test_rejects_changed_case_identity():
    reports=sample()
    reports["rag"]["cases"][0]["evidence_signature"]="tampered"
    with pytest.raises(ValueError):
        diagnose(reports)
