"""Allow independently reviewed OCR false-positive non-text blocks in CER/WER.

No automatic approval: tests use synthetic reviewer metadata only in memory.
"""
from scripts import import_ocr_p2_p4_human_reviews_v1 as importer
from scripts.execute_ocr_gold_audit_v3 import reviewed_cer_wer,truth_is_reviewed
from scripts.score_ocr_gold_review_v1 import evaluate
import pytest


def test_p4_false_positive_empty_reference_is_valid_only_with_real_review_fields():
    _,official=importer.load(importer.PROFILES['p4']['official'])
    form=importer.export_rows('p4',official)
    target=next(i for i,r in enumerate(form) if r['dataset_text']=='li')
    form[target].update(review_decision='APPROVED_NON_TEXT_FALSE_POSITIVE',
      reference_text='',pdf_checked='True',reviewer='Example Reviewer',
      review_note='Original PDF picture contains curtain hooks, not letters.')
    updated,summary=importer.validate('p4',official,form)
    assert summary['newly_signed_rows']==1
    assert truth_is_reviewed(updated[target]) is True
    assert updated[target]['reference_text']==''
    measured=reviewed_cer_wer([updated[target]])
    assert measured['reviewed_samples']==1
    assert measured['reviewed_non_text_false_positives']==1
    assert measured['character_errors']==2
    assert measured['word_errors']==1
    assert measured['reference_characters']==0
    assert measured['CER'] is None and measured['WER'] is None


def test_p4_false_positive_requires_blank_reference_and_original_ocr():
    _,official=importer.load(importer.PROFILES['p4']['official'])
    form=importer.export_rows('p4',official)
    form[0].update(review_decision='APPROVED_NON_TEXT_FALSE_POSITIVE',
      reference_text='faked transcript',pdf_checked='True',reviewer='Example Reviewer',
      review_note='A long source note to simulate a typed review.')
    with pytest.raises(ValueError,match='NON_TEXT_FALSE_POSITIVE_REQUIRES'):
        importer.validate('p4',official,form)
    form[0]['reference_text']=''
    form[0]['pdf_checked']=''
    with pytest.raises(ValueError,match='MISSING_INDEPENDENT_REVIEWER'):
        importer.validate('p4',official,form)


def test_signed_non_text_and_signed_text_both_count_in_error_rate():
    rows=[
      {'dataset_text':'li','reference_text':'','pdf_checked':'True',
       'review_decision':'APPROVED_NON_TEXT_FALSE_POSITIVE','reviewer':'Example Reviewer',
       'review_note':'Original page decoration has no printed letters.', 'source_sha256':'a'*64},
      {'dataset_text':'cake','reference_text':'cake','pdf_checked':'True',
       'review_decision':'APPROVED_MATCH','reviewer':'Example Reviewer',
       'review_note':'The original page clearly prints the word cake.', 'source_sha256':'a'*64},
    ]
    report=reviewed_cer_wer(rows)
    assert report['reviewed_samples']==2
    assert report['reference_characters']==4
    assert report['character_errors']==2
    assert report['CER']==0.5
    assert report['word_errors']==1
    assert report['reference_words']==1
    assert report['WER']==1.0
