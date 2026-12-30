"""Review-queue integrity and adversarial source-Gold safety regression."""
import csv,json,random
from pathlib import Path
import pytest
from src.rag.kb_adapter import KBDataReader

ROOT=Path(__file__).resolve().parents[1]
QA=ROOT/'data/reports/qa'

def rows(path):
    with (QA/path).open(encoding='utf-8-sig',newline='') as f:
        return list(csv.DictReader(f))


def is_registered_source(item,source):
    return (item['source_sha256']==source.source_sha256
        and item['source_graph']=='urn:alphamini:kb-v3:source:'+source.source_sha256
        and int(item['source_page'])>0
        and item['source_block'].startswith('d'+source.source_sha256[:24]+'-p'))


def test_machine_gold_candidate_ledger_is_2110_and_never_self_approved():
    data=rows('kb_gold_candidates_independent_20261221.csv')
    assert len(data)==2110
    assert {int(item['grade']) for item in data}==set(range(1,13))
    assert all(item['gold_review_status']=='PENDING_INDEPENDENT_REVIEW' for item in data)
    assert all(not item['reviewer'] and not item['reviewer_evidence_block'] for item in data)
    assert len({(x['source_graph'],x['unit'],x['word'],x['source_block']) for x in data})==len(data)


@pytest.mark.parametrize('grade',[1,2,3,4,5,6,7,8,9,10,11,12])
def test_gold_source_identity_per_grade_verified_and_forged_rejected(grade):
    data=[x for x in rows('kb_gold_candidates_independent_20261221.csv') if int(x['grade'])==grade]
    assert data
    reader=KBDataReader()
    sample=data[len(data)//2]
    source=reader.registered_source(grade,int(sample['volume']))
    assert is_registered_source(sample,source)
    tampered=dict(sample,source_sha256='f'*64)
    assert not is_registered_source(tampered,source)
    wrong_graph=dict(sample,source_graph='urn:alphamini:kb-v3:source:'+'f'*64)
    assert not is_registered_source(wrong_graph,source)
    wrong_block=dict(sample,source_block='unrelated')
    assert not is_registered_source(wrong_block,source)


def test_historical_spelling_and_missing_meaning_cases_all_have_disposition():
    dis=rows('kb_p0_remediation_disposition_20261221.csv')
    for name,count in [('INVALID_VI_OCR_UNICODE',20),
                       ('SIMPLE_DISPLAY_MISSING_MEANING',16)]:
        cases=[x for x in dis if x['category']==name]
        assert len(cases)==count
        assert all(x['source_graph'].startswith('urn:alphamini:kb-v3:source:') for x in cases)
        assert all(x['effective_learner_value'] for x in cases)
        assert all(x['review_status']=='PENDING_INDEPENDENT_REVIEW' for x in cases)
        assert all(x['action']=='SOURCE_BOUND_OVERLAY_READY_REVIEW_PENDING' for x in cases)


def test_effective_ipa_unverified_158_never_claims_approval():
    dis=rows('kb_p0_remediation_disposition_20261221.csv')
    missing=[x for x in dis if x['category']=='EFFECTIVE_IPA_UNVERIFIED']
    assert len(missing)==158
    assert all(x['action']=='QUARANTINE_OR_KEEP_MISSING_AND_REVIEW_PDF' for x in missing)
    assert all(x['teacher_gold']=='False' for x in missing)


def test_no_silent_gold_approval_or_release_green_without_review():
    status=json.loads((QA/'kb_gold_candidates_summary_20261221.json').read_text('utf8'))
    release=json.loads((QA/'kb_deep_quality_gate_20261220.json').read_text('utf8'))
    assert status['independent_gold_approved']==0
    assert status['independent_gold_pending']==2110
    assert status['data_policy']=='CANDIDATE_ONLY_NOT_HUMAN_GOLD_NO_RDF_WRITES'
    assert release['status']=='BLOCKED_RELEASE'


def test_all_19_source_bound_supplements_are_in_review_queue():
    extra=rows('kb_source_bound_not_published_20261220.csv')
    assert len(extra)==19
    all_rows=rows('kb_gold_candidates_independent_20261221.csv')
    present={(x['grade'],x['volume'],x['unit'],x['word'].casefold()) for x in all_rows}
    assert all((x['grade'],x['volume'],x['unit'],x['word'].casefold()) in present for x in extra)
