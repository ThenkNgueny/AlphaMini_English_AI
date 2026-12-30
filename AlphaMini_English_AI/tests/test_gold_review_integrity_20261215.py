"""Gold review queue integrity: machine prep must never destroy human decisions."""
import csv
import json
from pathlib import Path
import pytest
from scripts import prepare_independent_qa_gold_review_v1 as workbench


def test_existing_qa_gold_queue_is_idempotent_and_never_overwrites_reviewer(monkeypatch,tmp_path):
    source = workbench.OUT
    original = source.read_bytes()
    scratch = tmp_path / 'review.csv'
    scratch.write_bytes(original)
    monkeypatch.setattr(workbench, 'OUT', scratch)
    monkeypatch.setattr(workbench, 'REPORT', tmp_path / 'status.json')
    status = workbench.run()
    assert scratch.read_bytes()==original
    assert status['candidate_count']==384
    assert status['gold_approved_count']==0
    with scratch.open(encoding='utf-8-sig',newline='') as stream:
        reader=csv.DictReader(stream)
        columns=reader.fieldnames
        rows=list(reader)
    rows[0]['review_status']='APPROVED_BY_INDEPENDENT_REVIEWER'
    rows[0]['reviewer']='Reviewer A'
    with scratch.open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=columns)
        writer.writeheader();writer.writerows(rows)
    changed=scratch.read_bytes()
    with pytest.raises(FileExistsError,match='PRESERVE_EXISTING'):
        workbench.run()
    assert scratch.read_bytes()==changed


def test_source_preflight_does_not_self_sign_gold():
    path=Path('data/reports/qa/source_evidence_preflight_20261215.json')
    report=json.loads(path.read_text(encoding='utf8'))
    assert report['pdfs_sha256_verified']==16
    assert [report[k]['rows'] for k in ('ocr_95','ocr_192','wordlist_missing_747')]==[95,192,747]
    assert all(report[k]['source_issues']=={} for k in ('ocr_95','ocr_192','wordlist_missing_747'))
    assert report['teacher_gold_approved'] is False
