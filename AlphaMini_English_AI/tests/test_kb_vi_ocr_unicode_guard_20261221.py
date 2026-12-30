"""Do not teach damaged Vietnamese OCR as a verified glossary meaning."""
import pytest
from src.question_answering.unit_wordlist_p4_source_guard_v1 import learner_meaning,_reviewable_vietnamese_gloss


@pytest.mark.parametrize('value',['sőng','kho, tőt','mǔi','bánh mì kęp','dau rǎng'])
def test_corrupt_vietnamese_unicode_is_not_taught_as_fact(value):
    assert not _reviewable_vietnamese_gloss(value)
    result,status=learner_meaning({'word':'example','meaning_vi':value,'meaning_origin':'pdf_image_checked'})
    assert result is None
    assert status=='ocr_unicode_review_required'


@pytest.mark.parametrize('value',['sống','con đường, đường phố','khỏe, tốt',
                                    'giáo viên dạy Toán','bánh mì kẹp','xin chào'])
def test_normal_vietnamese_gloss_keeps_original_source(value):
    assert _reviewable_vietnamese_gloss(value)
    result,_=learner_meaning({'word':'example','meaning_vi':value,'meaning_origin':'pdf_image_checked'})
    assert result==value
