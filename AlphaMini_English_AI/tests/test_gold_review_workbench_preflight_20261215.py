"""Regression tests for real-source OCR review workbench and Gold preflight."""
import json,re
from pathlib import Path
import pytest
from scripts import build_ocr_p4_p2_p3_offline_review_20261215 as wb
from scripts import gold_review_workflow_status_20261215 as preflight


def test_workbench_all_review_cases_link_original_pdf_without_signing():
    data=wb.load_data()
    assert data['counts']=={'p4':192,'p2':95,'p3':25487}
    assert data['second_ocr_coverage']==89088
    for group,items in data['groups'].items():
        assert all(r['_pdf_url'].endswith('#page='+str(r['page'])) for r in items)
        assert all(r['review_decision']==r['reviewer']==r['pdf_checked']=='' for r in items)
        assert all(r['_machine_status'] for r in items)
        from urllib.parse import unquote
        assert all((wb.OUT.parent / unquote(r['_pdf_url'].split('#')[0])).is_file() for r in items)
        assert all((wb.OUT.parent / unquote(r['_page_image_url'])).is_file() for r in items)
        assert set(data['headers'][group])==set(wb.read(wb.FILES[group])[0])


def test_generated_html_contains_no_fake_human_gold():
    html=wb.OUT.read_text(encoding='utf8')
    assert '<script id=\'data\' type=\'application/json\'>' in html
    assert 'Tôi đã trực tiếp kiểm tra PDF gốc' in html
    assert 'Không tự động cấp Gold' in html
    assert 'reviewer' in html and 'reference_text' in html
    assert len(html)>1000000


def test_gold_preflight_does_not_count_unreviewed_templates_as_gold():
    report=preflight.validate()
    assert report['status']=='REVIEW_FORMS_VALID_BUT_MISSING_INDEPENDENT_DECISIONS'
    assert report['human_decisions_complete'] is False
    assert report['gold_reference_verified'] is False
    assert report['ontology_gold_ablation_verified'] is False
    assert report['ocr_p4']['CER'] is None
    assert report['ocr_p4']['WER'] is None
    assert report['sections']['p4']['valid_submitted_decisions']==0
    assert report['sections']['p2']['valid_submitted_decisions']==0
    assert report['sections']['p3']['valid_submitted_decisions']==0
    assert report['sections']['qa']['valid_submitted_approvals']==0


def test_gold_preflight_refuses_corrupted_review_form(monkeypatch):
    original=preflight.p24.load
    def corrupted(path):
        cols,rows=original(path)
        if path==preflight.p24.PROFILES['p4']['form']:
            altered=[dict(x) for x in rows]
            altered[0]['source_sha256']='0'*64
            return cols,altered
        return cols,rows
    monkeypatch.setattr(preflight.p24,'load',corrupted)
    with pytest.raises(ValueError,match='SOURCE_ROW_SET_CHANGED'):
        preflight.validate()
