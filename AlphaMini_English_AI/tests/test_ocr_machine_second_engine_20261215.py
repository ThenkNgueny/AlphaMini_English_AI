"""Machine-only audit regression and reproducibility checks."""
import csv,json
from pathlib import Path
from scripts import audit_independent_ocr_qa_evidence_20261215 as x
from scripts import prioritize_p2_p3_p4_machine_ocr_20261215 as p


def test_second_ocr_crosscheck_covers_all_gold_and_qa():
    report=json.loads(x.OUT.read_text('utf8'))
    assert report['independent_engine_readings']==89088
    assert report['qa_384']['cases']==384
    assert report['qa_384']['cases_with_non_exact_machine_agreement']==94
    assert report['population_checks']['p2_95']['total']==95
    assert report['population_checks']['p4_192']['total']==192
    assert report['CER'] is None and report['WER'] is None
    assert report['independent_human_gold_signatures_created']==0


def test_all_flagged_sourceblocks_have_machine_risk_priority():
    report=json.loads(p.SUMMARY.read_text('utf8'))
    assert report['distinct_flagged_sourceblocks']==25487
    assert report['sources']==16
    assert report['human_reviews_approved']==0
    with p.OUT.open(encoding='utf-8-sig',newline='') as f:
        rows=list(csv.DictReader(f))
    assert len(rows)==25487
    assert len({(r['source_sha256'],r['page'],r['block_id']) for r in rows})==25487
    assert all(r['human_checked']==r['reviewer']==r['decision']=='' for r in rows)
    assert sum(int(r['linked_qa_gold_case_count'])>0 for r in rows)==35


def test_prioritization_is_idempotent():
    before=p.OUT.read_bytes()
    p.run()
    assert p.OUT.read_bytes()==before
