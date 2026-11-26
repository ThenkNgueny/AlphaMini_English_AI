"""Regression: Grade11 Unit1 source PDF page125 printed IPA, meaning, false OCR headword.

The textbook glossary has nine authentic selected headwords and three physical
columns (word / IPA / Vietnamese gloss). The OCR erroneously indexed the
Vietnamese gloss 'cat giam' as English and corrupted most IPA glyphs.

This test uses the actual PDF SHA + immutable Dataset anchors; no source graph,
Canonical, dataset, or Ollama model output may be mutated or guessed.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.question_answering.source_glossary_v3 import glossary_rows_for_term
from src.question_answering.unit_lexical_facets_v1 import (
    _verified_extra, unit_vocabulary_candidates, unit_wordlist_terms,
)
from src.question_answering.unit_understanding_v1 import (
    _clean_teaching_word, render_unit_profile_compact,
)


def _paths():
    manifest=json.loads(Path('data/collections/official_sources.json').read_text('utf8'))['sources']
    source=next(s for s in manifest if (s['grade'],s['volume'])==(11,1))
    sha=source['source_sha256']
    base=Path('data/canonical')/('s-'+sha[:32])
    reviewed=Path('data/reviewed/unit_wordlist_image_checks')/(sha+'.json')
    profile=Path('data/working/unit_profiles_v1')/sha/'unit-01.json'
    dataset=Path('data/datasets')/source['dataset_id']/'dataset.json'
    return sha,base,reviewed,profile,dataset


def _profile():
    return json.loads(_paths()[3].read_text('utf8'))


def test_grade11_original_sha_visual_review_and_nine_real_wordlist_rows():
    sha,base,review_path,_,dataset_path=_paths()
    assert hashlib.sha256((base/'sources/original.pdf').read_bytes()).hexdigest()==sha
    ledger=json.loads(review_path.read_text('utf8'))
    assert ledger['source_pdf_sha256']==sha
    assert ledger['page']==125 and ledger['printed_page_number']==124
    assert ledger['accepted_transcribed_headwords']==9
    assert ledger['rejected_mislabeled_vietnamese_meaning_cells']==1
    assert len(ledger['items'])==10
    assert ledger['independent_human_reference_approved'] is False
    assert ledger['status']=='SOURCE_PDF_MODEL_VISUAL_TRANSCRIPTION_NOT_INDEPENDENT_HUMAN_GOLD'
    visual=Path(ledger['page_visual'])
    assert hashlib.sha256(visual.read_bytes()).hexdigest()==ledger['page_visual_sha256']
    d=json.loads(dataset_path.read_text('utf8'))
    page=next(p for p in d['pages'] if p['page_number']==125)
    block_index={b['block_id']:b for b in page['blocks']}
    for item in ledger['items']:
        assert item['source_sha256']==sha
        assert item['source_pdf_sha256_verified'] is True
        assert block_index[item['headword_block']]['normalized_text']==item['raw_word']
        assert set(item['all_source_block_ids']).issubset(block_index)
        if not item['reject_as_headword']:
            assert item['ipa'].startswith('/') and item['ipa'].endswith('/')
            assert item['meaning_vi']


def test_grade11_all_nine_selected_words_have_source_checked_ipa_and_gloss():
    words=unit_vocabulary_candidates(_profile(),maximum=9)
    assert len(words)==9
    assert [i['word'] for i in words]==[
        'organism','antibiotic','press-up','bacteria','balanced',
        'cut down on','recipe','regular','disease',
    ]
    assert all(i['source_status']=='pdf_image_checked' for i in words)
    assert all(i['ipa'] and i['meaning_vi'] and i['wordlist_page']==125 for i in words)
    assert all(i['source']['page']==125 and i['source']['block'] for i in words)
    assert len({i['source']['block'] for i in words})==9


def test_false_vietnamese_meaning_cell_is_excluded_without_deleting_sourceblock():
    sha,_,_,_,path=_paths()
    data=json.loads(path.read_text('utf8'))
    raw=glossary_rows_for_term(data,None,grade=11,volume=1)
    false=next(r for r in raw if r.word=='cat giam' and r.page==125)
    assert _verified_extra(false)[-1] is True
    assert all(w['word']!='cat giam' for w in unit_wordlist_terms(_profile(),maximum=35))
    # The OCR remains available as original evidence and was NOT overwritten.
    page=next(p for p in data['pages'] if p['page_number']==125)
    assert any(b['normalized_text']=='cat giam' for b in page['blocks'])


def test_review_fails_closed_when_raw_ocr_identity_changed():
    sha,_,_,_,path=_paths()
    data=json.loads(path.read_text('utf8'))
    item=next(r for r in glossary_rows_for_term(data,None,grade=11,volume=1)
              if r.page==125 and r.word=='organism (n)')
    altered=SimpleNamespace(**{**item.__dict__,'ipa_ocr':'unexpected tampered IPA'})
    assert _verified_extra(altered)==(None,None,None,False)


def test_three_word_printed_phrasal_verb_is_kept_but_arbitrary_ocr_is_not():
    assert _clean_teaching_word('cut down on')=='cut down on'
    assert _clean_teaching_word('  cut down on!')=='cut down on'
    assert _clean_teaching_word('cat giam another') is None
    assert _clean_teaching_word('random unvalidated textual fragments here') is None


def test_unit_profile_prints_nine_ipa_and_meanings_without_false_pending_notice():
    answer,evidence=render_unit_profile_compact(_profile(),use_model=False)
    section=answer.split('**Từ vựng trong Unit:**',1)[1].split('**Mẫu câu trong Unit:**',1)[0]
    assert section.count('\n- **')==9
    for term in ('organism','antibiotic','press-up','bacteria',
                 'balanced','cut down on','recipe','regular','disease'):
        assert '**'+term+'**' in section
    assert '**cat giam**' not in section
    assert 'Các phiên âm còn thiếu đang chờ đối chiếu nguồn PDF.' not in answer
    assert '**cut down on** — cắt giảm — /ˌkʌt ˈdaʊn ɒn/' in section
    assert 'Wordlist trang 125' in answer
