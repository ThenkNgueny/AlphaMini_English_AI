"""No Gold approval is inferred from 100% machine inventory coverage."""
import csv,json
from pathlib import Path
from scripts import build_full_p4_qa_machine_draft_20261215 as p
from scripts import complete_missing_wordlist_machine_draft_20261215 as w
from scripts import competency_gold_review_import_v1 as qa


def load_csv(path):
    with path.open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))


def test_full_machine_p4_qa_drafts_are_complete_in_identity_not_gold():
    manifest=json.loads(p.OUT_SUMMARY.read_text('utf8'))
    assert manifest['p4_total']==192
    assert manifest['p4_documented_review_rows']==192
    assert manifest['p4_nonempty_machine_candidate_texts']==145
    assert manifest['p4_empty_machine_candidates_including_nontext']==47
    assert manifest['qa_total']==manifest['qa_machine_cases_documented']==384
    assert manifest['qa_ocr_risk_counts']['OCR_SOURCE_CONFLICT_OR_UNOBSERVED']==94
    assert manifest['human_gold_approvals_added']==0
    assert manifest['CER'] is None and manifest['WER'] is None
    p4=load_csv(p.OUT_P4)
    assert len(p4)==192
    assert all(x['independent_human_review_decision']=='PENDING' for x in p4)
    assert all(x['cannot_be_used_as_gold']=='true' for x in p4)
    assert len({(x['source_sha256'],x['pdf_page'],x['source_block_id']) for x in p4})==192
    q=load_csv(p.OUT_QA)
    assert len(q)==384
    assert all(x['human_answer_and_citation_judgment']=='PENDING' for x in q)
    assert all(x['independent_gold_approved']=='false' for x in q)


def test_747_wordlist_draft_does_not_authorize_unverified_entries():
    report=json.loads(w.REPORT.read_text('utf8'))
    assert report['rows']==747
    assert report['machine_candidate_pairs_present']==682
    assert report['still_without_complete_candidate_pair']==65
    assert report['local_llm_checkpoint_entries']==0
    assert report['llm_drafting_disabled_by_default'] is True
    assert report['human_gold_approved']==0
    rows=load_csv(w.OUT)
    assert len(rows)==747
    assert all(x['human_review_status']=='PENDING' and x['approved_teacher_gold']=='false' for x in rows)
    assert sum(bool(x['candidate_meaning_vi']) and bool(x['candidate_ipa']) for x in rows)==682


def test_gold_qa_384_have_verifiable_source_integrity_without_fake_reviewer():
    fixture=qa.read_fixture(qa.CANDIDATES)
    assert len(fixture['cases'])==384
    assert all(x.get('human_gold') is False for x in fixture['cases'])
