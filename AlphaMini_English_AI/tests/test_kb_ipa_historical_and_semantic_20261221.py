"""Historical 54 malformed IPA negative probes and sense-specific readback."""
import csv,json,re
from collections import defaultdict
from pathlib import Path
from src.question_answering.unit_wordlist_p4_source_guard_v1 import learner_ipa
ROOT=Path(__file__).resolve().parents[1]
QA=ROOT/'data/reports/qa'
def data(name):
    with (QA/name).open(encoding='utf-8-sig',newline='') as f:
        return list(csv.DictReader(f))
def test_all_54_original_ipa_ocr_anomalies_are_source_queued():
    q=data('kb_deep_lexical_review_queue_20261220.csv')
    historical=[r for r in q if r['issue']=='MALFORMED_IPA']
    assert len(historical)==54
    ledger=data('kb_p0_remediation_disposition_20261221.csv')
    source={(r['grade'],r['volume'],r['unit'],r['word'].casefold())
         for r in ledger if r['category']=='MALFORMED_PUBLISHED_OR_DISPLAY_IPA'}
    assert all((r['grade'],r['volume'],r['unit'],r['word'].casefold()) in source for r in historical)
def test_malformed_untrusted_ipa_is_never_assumed_teacher_gold():
    rows=data('kb_deep_lexical_rows_20261220.csv')
    malformed=data('kb_deep_lexical_review_queue_20261220.csv')
    badkeys={(r['grade'],r['volume'],r['unit'],r['word'])
             for r in malformed if r['issue']=='MALFORMED_IPA'}
    checked=0
    for row in rows:
        key=(row['grade'],row['volume'],row['unit'],row['word'])
        if key not in badkeys:continue
        ipa,status=learner_ipa({'ipa':row['ipa'],'word':row['word'],'display_ipa_origin':'printed_wordlist_ocr'})
        assert ipa is None
        assert status=='unverified_ocr_or_ai'
        checked+=1
    assert checked==54
def test_completed_ipa_display_remains_independently_unapproved():
    # The historical 158 uncertainties were resolved for display later; keep
    # the actual provenance/review gate rather than require obsolete missing data.
    rows=data('kb_gold_candidates_independent_context_v2_20261221.csv')
    assert len(rows)==2110
    assert all(r['ipa_review_needed']=='False' for r in rows)
    proper=[r for r in rows if r['ipa_status']=='not_required']
    assert len(proper)==25
    assert all(r['learner_ipa'] for r in rows if r['ipa_status']!='not_required')
    assert all(r['gold_review_status']=='PENDING_INDEPENDENT_REVIEW' and not r['reviewer'] for r in rows)
    assert all(r['source_block'] and r['context_evidence'] for r in rows)
def test_same_spelling_different_senses_have_distinct_physical_source():
    rows=data('kb_gold_candidates_independent_context_v2_20261221.csv')
    grade4=[r for r in rows if (r['grade'],r['unit'],r['word'])==('4','11','live')]
    grade6=[r for r in rows if (r['grade'],r['unit'],r['word'])==('6','7','live')]
    assert len(grade4)==len(grade6)==1
    a,b=grade4[0],grade6[0]
    assert a['source_sha256']!=b['source_sha256']
    assert a['learner_meaning']=='sống' and a['learner_ipa']=='/lɪv/'
    assert 'trực tiếp' in b['learner_meaning'] and b['learner_ipa']=='/laɪv/'
