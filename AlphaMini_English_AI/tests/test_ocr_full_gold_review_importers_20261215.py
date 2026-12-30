"""Review import regression: source tampering, reviewer omissions, and dry-run safety."""
from pathlib import Path
import copy
import json
import pytest
from scripts import import_ocr_p3_human_review_v1 as p3
from scripts import import_ocr_p2_p4_human_reviews_v1 as p24


def test_p3_export_coverage_and_unsigned_dry_run():
    _,merged=p3.read_csv(p3.MERGED)
    assert len(merged)==25487
    assert len({x['batch_id'] for x in merged})==306
    forms=p3.export_rows(merged)
    _,content=p3.read_csv(p3.CONTENT)
    _,quality=p3.read_csv(p3.QUALITY)
    output,summary=p3.validate(merged,forms,{'content':content,'quality':quality})
    assert summary['reviewed_sourceblocks']==0
    assert summary['content_updates']==0 and summary['quality_updates']==0
    assert output['content']==content and output['quality']==quality


def test_p3_tampered_source_or_missing_signoff_fail_closed():
    _,merged=p3.read_csv(p3.MERGED)
    _,content=p3.read_csv(p3.CONTENT)
    _,quality=p3.read_csv(p3.QUALITY)
    orig={'content':content,'quality':quality}
    row=p3.export_rows(merged)[0]
    row['original_dataset_text']='silently altered'
    with pytest.raises(ValueError,match='SOURCE_IDENTITY'):
        p3.validate(merged,[row],orig,allow_subset=True)
    row=p3.export_rows(merged)[0]
    row['review_decision']='HUMAN_CONFIRMED_OCR_TEXT'
    with pytest.raises(ValueError,match='MISSING_REAL_REVIEWER'):
        p3.validate(merged,[row],orig,allow_subset=True)


@pytest.mark.parametrize('kind,expected', [('p2',95),('p4',192)])
def test_p2_p4_templates_and_unsigned_dry_run(kind,expected):
    _,original=p24.load(p24.PROFILES[kind]['official'])
    form=p24.export_rows(kind,original)
    assert len(form)==expected
    out,summary=p24.validate(kind,original,form)
    assert out==original and summary['newly_signed_rows']==0


@pytest.mark.parametrize('kind', ['p2','p4'])
def test_p2_p4_require_real_review_not_source_identity_alone(kind):
    _,original=p24.load(p24.PROFILES[kind]['official'])
    form=p24.export_rows(kind,original)
    form[0]['review_decision']='APPROVED_MATCH'
    with pytest.raises(ValueError,match='MISSING_INDEPENDENT'):
        p24.validate(kind,original,form)
    form=p24.export_rows(kind,original)
    form[0]['source_sha256']='0'*64
    with pytest.raises(ValueError,match='SOURCE_ROW_SET_CHANGED'):
        p24.validate(kind,original,form)


def test_p3_can_stage_one_explicit_review_in_memory_without_touching_authorities():
    _,merged=p3.read_csv(p3.MERGED)
    _,content=p3.read_csv(p3.CONTENT)
    _,quality=p3.read_csv(p3.QUALITY)
    before_c=p3.CONTENT.read_bytes()
    before_q=p3.QUALITY.read_bytes()
    row=p3.export_rows(merged)[0]
    row.update(pdf_checked='True',review_decision='HUMAN_CONFIRMED_OCR_TEXT',
               reviewer='Example Reviewer',review_note='Example explicit PDF comparison in a unit test only.')
    out,result=p3.validate(merged,[row],{'content':content,'quality':quality},allow_subset=True)
    assert result['reviewed_sourceblocks']==1
    assert result['content_updates']+result['quality_updates']>=1
    assert p3.CONTENT.read_bytes()==before_c
    assert p3.QUALITY.read_bytes()==before_q


@pytest.mark.parametrize('kind', ['p2','p4'])
def test_p2_p4_explicit_review_success_in_memory_only(kind):
    _,original=p24.load(p24.PROFILES[kind]['official'])
    source_bytes=p24.PROFILES[kind]['official'].read_bytes()
    form=p24.export_rows(kind,original)
    form[0].update(reference_text=original[0][p24.PROFILES[kind]['text']],
                   review_decision='APPROVED_MATCH',pdf_checked='True',
                   reviewer='Example Reviewer',
                   review_note='Example exact PDF review assertion in isolated unit test.')
    if kind=='p2':
        for field in p24.PROFILES[kind]['attest']:
            form[0][field]='True'
    updated,result=p24.validate(kind,original,form)
    assert result['newly_signed_rows']==1
    assert updated[0]['review_decision']=='APPROVED_MATCH'
    assert p24.PROFILES[kind]['official'].read_bytes()==source_bytes
