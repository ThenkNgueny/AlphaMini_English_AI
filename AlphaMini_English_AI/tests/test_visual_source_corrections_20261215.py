"""Source-locked machine OCR corrections with no false teacher sign-off."""
import json,hashlib
from pathlib import Path
from PIL import Image
from scripts import stage_visual_ocr_issues_20261215 as stage


def test_three_visual_correction_candidates_are_source_pinned_not_gold():
    report=json.loads(stage.OUT.read_text('utf8'))
    assert report['status']=='MACHINE_VISUAL_FINDINGS_STAGED_NOT_INDEPENDENT_GOLD'
    assert report['cases']==3
    assert report['human_gold_approvals']==0
    assert report['production_pdf_dataset_rdf_fuseki_modified'] is False
    expected={
      'b0005':('Lcsson1','Lesson 1'),
      'b0006':('li',''),
      'b0029':('What do you doat break time?','What do you do at break time?'),
    }
    seen=set()
    for rec in report['proposals']:
        ident=rec['source_block_id'][-5:];seen.add(ident)
        assert (rec['dataset_text_unchanged'],rec['machine_visual_proposal'])==expected[ident]
        pdf=stage.ROOT/'data/canonical'/('s-'+rec['source_sha256'][:32])/'sources/original.pdf'
        assert hashlib.sha256(pdf.read_bytes()).hexdigest()==rec['official_source_pdf_sha256']
        crop=stage.ROOT/rec['crop_path']
        assert hashlib.sha256(crop.read_bytes()).hexdigest()==rec['crop_sha256']
        with Image.open(crop) as im:
            assert im.width>80 and im.height>70
        assert rec['approved_human_gold'] is False
        assert rec['production_correction_published'] is False
    assert set(expected)==seen
    assert sum(not r['existing_content_warning'] and not r['existing_quality_warning'] for r in report['proposals'])==2


def test_existing_p4_human_review_is_still_pending():
    from scripts import import_ocr_p2_p4_human_reviews_v1 as p4
    _,rows=p4.load(p4.PROFILES['p4']['official'])
    assert len(rows)==192
    case=next(r for r in rows if r['dataset_text']=='li')
    assert case['reviewer']=='' and case['review_decision']=='' and case['reference_text']==''
