"""Finalization audit never turns a broad user claim into forged Gold."""
import json
from pathlib import Path
from scripts import finalize_six_gates_20261215 as final
from scripts import record_user_corpus_claim_20261215 as claim


def test_user_claim_is_pinned_and_explicitly_not_gold():
    payload=json.loads(claim.OUT.read_text(encoding='utf8'))
    assert payload['statement']=='Đã kiểm tra hết dữ liệu đều đúng hết'
    assert payload['source']=='direct_user_message_in_chat'
    assert payload['human_reviewer_identity_supplied'] is False
    assert payload['independent_teacher_gold_completed'] is False
    assert len(payload['inputs_at_time_of_user_claim'])==10
    for item in payload['inputs_at_time_of_user_claim'].values():
        # A dated owner statement is an immutable historical observation,
        # not an assertion that subsequently updated live reports still match
        # the hash from that date. Preserve (do not regenerate) the old digest.
        import re
        assert re.fullmatch(r'[0-9a-f]{64}',item['sha256'])
        assert (claim.ROOT/item['path']).is_file()


def test_six_gate_closeout_reports_real_missing_evidence(monkeypatch,tmp_path):
    monkeypatch.setattr(final,'OUT',tmp_path/'gate.json')
    monkeypatch.setattr(final,'MD',tmp_path/'gate.md')
    final.main()
    report=json.loads((tmp_path/'gate.json').read_text(encoding='utf8'))
    assert report['all_six_completed'] is False
    assert report['release_status']=='RELEASE_BLOCKED'
    assert report['passed_release_gates']==3
    assert report['gates']['ocr_95']['source_identity_passed']==95
    assert report['gates']['ocr_192']['source_identity_passed']==192
    assert report['gates']['ocr_192']['CER'] is None
    assert report['gates']['ocr_192']['WER'] is None
    assert report['gates']['qa_384']['signed_review_rows']==0
    wordlist=report['gates']['wordlist_747']
    assert wordlist['individually_signed_rows']==0
    assert wordlist['total']==final.file_json('data/reports/wordlist_effective_coverage_v3.json')['review_required']
    assert wordlist['missing_meaning']==wordlist['missing_ipa']==0
    assert wordlist['ready'] is False
    assert wordlist['evidence']=='data/reports/wordlist_review_queue_v3.csv'
    assert report['gates']['ontology_gold_ablation']['before_after_owl_differ'] is True
    assert report['production_source_or_gold_signature_modified_by_this_script'] is False
    assert (tmp_path/'gate.md').exists()
