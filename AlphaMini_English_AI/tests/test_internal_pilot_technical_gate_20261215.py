"""Separate internal engineering checks from strict human research Gold gates."""
import json
from pathlib import Path
from scripts import internal_pilot_technical_gate_20261215 as gate


def test_internal_validation_cannot_invent_gold_or_production_approval():
    report=gate.assess(probe_web=False)
    assert report['total']==8
    assert report['passed']==8
    assert report['status']=='INTERNAL_TECHNICAL_CHECKS_PASS_NOT_GOLD_CERTIFIED'
    assert report['human_gold_release_status']=='RELEASE_BLOCKED'
    assert report['human_gold_release_passed']==3
    assert report['human_gold_release_total']==10
    assert report['production_release_authorized'] is False
    assert report['teacher_gold_certified'] is False
    assert report['measured_gold_CER'] is None and report['measured_gold_WER'] is None


def test_internal_validation_fails_closed_on_missing_source(monkeypatch):
    real=gate.sha
    def corrupt_one_pdf(path):
        if str(path).endswith('original.pdf'): return '0'*64
        return real(path)
    monkeypatch.setattr(gate,'sha',corrupt_one_pdf)
    report=gate.assess(probe_web=False)
    assert report['status']=='INTERNAL_TECHNICAL_CHECKS_BLOCKED'
    assert report['checks']['source_registry_16_pdf_sha256_intact'] is False
    assert report['production_release_authorized'] is False


def test_internal_validation_fails_closed_on_silver_regression(monkeypatch):
    real=gate.read
    def tamper_report(path):
        report=real(path)
        if path=='data/reports/qa/qa_acceptance_20261214_results.json':
            report['modes']['hybrid']['passed']=49
        return report
    monkeypatch.setattr(gate,'read',tamper_report)
    report=gate.assess(probe_web=False)
    assert report['checks']['hybrid_silver_51_tests_pass'] is False
    assert report['status']=='INTERNAL_TECHNICAL_CHECKS_BLOCKED'
