"""Gold PDF render regression: exact SHA-pinned source and PNG existence."""
import hashlib
import json
from pathlib import Path
from PIL import Image
import pytest
from scripts import render_missing_gold_pdf_pages_20261215 as gold
from scripts import import_ocr_p3_human_review_v1 as p3


def test_all_source_images_exist_and_have_real_png_pixel_dimensions():
    manifest=json.loads(gold.REPORT.read_text('utf8'))
    assert manifest['expected_visual_pages']==238
    assert manifest['rendered_images_verified']==238
    assert manifest['registered_pdf_sha256_verified']==16
    assert len({r['path'] for r in manifest['pages']})==238
    for entry in manifest['pages']:
        image=gold.ROOT/entry['path']
        assert image.is_file()
        assert gold.hash_file(image)==entry['image_sha256']
        with Image.open(image) as source:
            assert source.format=='PNG'
            assert source.width>=1000 and source.height>=1000
    assert manifest['no_original_pdf_dataset_rdf_fuseki_or_gold_mutation'] is True


def test_pdf_preview_registry_exactly_covers_both_ocr_gold_queues():
    jobs=gold.plan()
    assert len(jobs)==238
    from collections import Counter
    groups=Counter(group for r in jobs for group in r['groups'])
    assert groups['p2']>=1 and groups['p4']>=1
    for rec in jobs:
        assert (gold.ROOT/rec['path']).is_file()
        assert rec['path'].startswith('data/reports/ocr_acceptance_v1/pdf_pages/')


def test_p3_import_can_resume_after_previous_review_and_preserve_it():
    _,merged=p3.read_csv(p3.MERGED)
    _,content=p3.read_csv(p3.CONTENT)
    _,quality=p3.read_csv(p3.QUALITY)
    row=p3.export_rows(merged)[0]
    k=p3.key(row)
    originals={'content':[dict(x) for x in content],
               'quality':[dict(x) for x in quality]}
    for r in originals.values():
        for item in r:
            if p3.key(item)==k:
                item.update(decision='HUMAN_CONFIRMED_OCR_TEXT',
                  corrected_text='',reviewer='Example Reviewer',
                  review_note='Unit-test existing PDF checked decision; do not publish.')
    # An empty whole-form row MUST NOT fail or strip an earlier reviewer.
    out,result=p3.validate(merged,[row],originals,allow_subset=True)
    assert out==originals and result['reviewed_sourceblocks']==0
    # An identical review may be replayed without altering earlier signoff.
    row.update(pdf_checked='True',review_decision='HUMAN_CONFIRMED_OCR_TEXT',
               reviewer='Example Reviewer',
               review_note='Unit-test existing PDF checked decision; do not publish.')
    out,result=p3.validate(merged,[row],originals,allow_subset=True)
    assert out==originals and result['reviewed_sourceblocks']==0
    # A conflicting review must be rejected.
    row['review_note']='Conflicting new reviewer note is forbidden.'
    with pytest.raises(ValueError,match='PREVIOUSLY_REVIEWED_CANNOT_REPLACE'):
        p3.validate(merged,[row],originals,allow_subset=True)
