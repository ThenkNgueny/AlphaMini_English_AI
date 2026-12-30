"""Holdout validations do not use Chat output or machine approval as human Gold."""
from pathlib import Path
import csv,json
import pytest
from src.rag.kb_adapter import KBDataReader
ROOT=Path(__file__).resolve().parents[1]
FILE=ROOT/'data/reports/qa/kb_independent_visual_holdout_verified_20261221.csv'
def holdout():
    with FILE.open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))
def check(record,book):
    return (record['source_sha256']==book.source_sha256
            and record['original_pdf_sha256']==book.source_sha256
            and record['source_block'].startswith('d'+book.source_sha256[:24]+'-p')
            and int(record['pdf_page'])>=1)
def test_72_independent_model_visual_holdout_source_not_chat_output():
    a=holdout()
    assert len(a)==72
    assert all(x['source_review_level']=='MODEL_VISUAL_SOURCE_COMPARE_NOT_TEACHER_GOLD' for x in a)
    assert all(x['teacher_gold']=='False' and x['source_identity_valid']=='True' for x in a)
    assert sum(x['word_ocr_matches']=='False' for x in a)==1
@pytest.mark.parametrize('grade',[3,4,5,7,12])
def test_suspicious_gold_source_keys_rejected_in_independent_holdout(grade):
    sample=next(x for x in holdout() if int(x['grade'])==grade)
    book=KBDataReader().registered_source(grade,int(sample['volume']))
    assert check(sample,book)
    assert not check(dict(sample,source_sha256='f'*64),book)
    assert not check(dict(sample,original_pdf_sha256='f'*64),book)
    assert not check(dict(sample,source_block='fake-b0001'),book)
def test_one_ocr_headword_mismatch_not_silently_declared_gold():
    mismatch=[x for x in holdout() if x['word_ocr_matches']=='False']
    assert len(mismatch)==1
    x=mismatch[0]
    assert x['expected_meaning_vi'] and x['expected_ipa']
    assert x['review_status']!='HUMAN_GOLD_APPROVED'
