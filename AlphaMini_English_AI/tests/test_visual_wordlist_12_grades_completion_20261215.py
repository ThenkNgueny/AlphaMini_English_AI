"""Security and quality regression for image-reviewed 12-grade vocabulary sampling."""
from __future__ import annotations
from copy import deepcopy
import json
from pathlib import Path
from unittest.mock import patch
import pytest

from src.rag.kb_adapter import KBDataReader
from src.question_answering.source_glossary_v3 import glossary_rows_for_term, _visually_checked_overrides
from src.question_answering.vocabulary_sequence_v3 import _choose_glossary_sample, _word_row, VocabRequest
from src.question_answering.unit_wordlist_source_visual_bridge_20261215 import apply_visual_source_crosswalk

ROOT = Path(__file__).resolve().parents[1]
COUNTS = {3:12,4:12,5:17,7:17,12:14}

@pytest.mark.parametrize('grade,volume', [(3,1),(4,1),(5,1),(7,1),(12,1)])
def test_image_review_exact_source_identity_and_labeled_provenance(grade,volume):
    source=KBDataReader().registered_source(grade,volume)
    review=ROOT/'data/reviewed/unit_wordlist_image_checks'/f'{source.source_sha256}.json'
    payload=json.loads(review.read_text(encoding='utf8'))
    assert payload['human_gold'] is False
    assert payload['source_sha256']==source.source_sha256
    assert len(payload['items'])==COUNTS[grade]
    data=json.loads((ROOT/'data/datasets'/('ds-'+source.source_sha256[:16])/'dataset.json').read_text(encoding='utf8'))
    rows=glossary_rows_for_term(data,None,grade=grade,volume=volume)
    matched=0
    for item in payload['items']:
        assert item['source_sha256']==source.source_sha256
        assert item['review_level']=='MODEL_VISUAL_SOURCE_COMPARE_NOT_TEACHER_GOLD'
        match=[r for r in rows if r.page==item['page'] and any(p[1]==item['headword_block'] for p in r.parts)]
        assert len(match)==1
        row=match[0]
        assert row.word==item['raw_word'] and row.ipa_ocr==item['raw_ipa']
        assert row.meaning_ocr==item['raw_meaning']
        meaning,ipa,checked=_visually_checked_overrides(row)
        assert checked and meaning==item['meaning_vi'] and ipa==item['ipa']
        matched+=1
    assert matched>=10

@pytest.mark.parametrize('grade,volume', [(3,1),(4,1),(5,1),(7,1),(12,1)])
def test_scoped_sample_has_ten_complete_items(grade,volume):
    reader=KBDataReader()
    source=reader.registered_source(grade,volume)
    data=json.loads((ROOT/'data/datasets'/('ds-'+source.source_sha256[:16])/'dataset.json').read_text(encoding='utf8'))
    rows=glossary_rows_for_term(data,None,grade=grade,volume=volume)
    graph='urn:alphamini:kb-v3:source:'+source.source_sha256
    chosen=_choose_glossary_sample(rows,[(graph,grade,volume)],VocabRequest('sample',10,'entry',grade=grade),set())
    assert len(chosen)==10
    rendered=[_word_row(x) for x in chosen]
    assert all(x['grade']==str(grade) and x['volume']==str(volume) for x in rendered)
    assert len({x['word'] for x in rendered})==10
    assert all(x['meaning'] and x['pronunciation'] for x in rendered)


def test_crosswalk_rejects_foreign_source_graph_and_does_not_promote_gold():
    reader=KBDataReader()
    source=reader.registered_source(12,1)
    graph='urn:alphamini:kb-v3:source:'+source.source_sha256
    profile={'grade':12,'volume':1,'source_graph':graph}
    exact_block='d'+source.source_sha256[:24]+'-p0148-b0020'
    original={'word':'admire','source':{'graph':graph,'page':148,'block':exact_block},
              'meaning_vi':None,'ipa':None}
    rows=apply_visual_source_crosswalk(profile,[original])
    assert rows[0]['meaning_vi']=='ngắm nhìn, chiêm ngưỡng'
    assert rows[0]['source_visual_review']['review_level']=='MODEL_VISUAL_SOURCE_COMPARE_NOT_TEACHER_GOLD'
    wrong=deepcopy(original);wrong['source']['block']='wrong-anchor'
    assert apply_visual_source_crosswalk(profile,[wrong])==[wrong]
    foreign=deepcopy(original);foreign['source']['graph']='urn:alphamini:kb-v3:source:'+'a'*64
    unchanged=apply_visual_source_crosswalk(profile,[foreign])
    assert unchanged==[foreign]
    forged=dict(profile, source_graph='urn:alphamini:kb-v3:source:'+'a'*64)
    assert apply_visual_source_crosswalk(forged,[original])==[original]


def test_primary_source_number_hint_is_not_part_of_vietnamese_meaning():
    from src.question_answering.unit_wordlist_source_visual_bridge_20261215 import apply_visual_source_crosswalk
    reader=KBDataReader()
    source=reader.registered_source(1,1)
    graph='urn:alphamini:kb-v3:source:'+source.source_sha256
    profile=json.loads((reader.profiles_root/source.source_sha256/'unit-09.json').read_text(encoding='utf8'))
    from src.question_answering.unit_lexical_facets_v1 import unit_wordlist_terms
    item=next(row for row in unit_wordlist_terms(profile,maximum=250) if row['word']=='five')
    as_ocr=dict(item,meaning_vi='năm (5)',display_meaning_origin='printed_wordlist_ocr')
    corrected=apply_visual_source_crosswalk(profile,[as_ocr])[0]
    assert corrected['meaning_vi']=='năm'
    assert corrected['display_meaning_origin']=='same_book_source_image_compared_not_human_gold'
    assert corrected['source_visual_review']['source_graph']==graph
