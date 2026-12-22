"""Crosswalk source-image-reviewed printed Wordlist to exact same-book RDF words.

The appendix SourceBlock can differ from the lesson SourceBlock. No cross-book
joins, no fuzzy spelling, no unapproved OCR, and no Gold self-approval.
"""
from __future__ import annotations
from functools import lru_cache
from pathlib import Path
import json
import re

from .source_glossary_v3 import glossary_rows_for_term, _visually_checked_overrides
from src.data_source import datasets_root
from .unit_vocab_display_v1 import valid_ipa
from .unit_student_presentation_v5 import meaningful_gloss

_SHA = re.compile(r"[0-9a-f]{64}\Z")
_POS = re.compile(r"\s*\((?:n|v|adj|adv|pre|pro|det|con|np|n\s*,\s*v|v\s*,\s*n)\)\s*$",re.I)
_REVIEW = Path('data/reviewed/unit_wordlist_image_checks')
_BAD_ORIGINS = frozenset({'ai_suggested_not_verified','printed_wordlist_ocr','source_wordlist_ocr'})
_PROVENANCE = 'same_book_source_image_compared_not_human_gold'


def _clean(s):
    return ' '.join(str(s or '').casefold().split())


@lru_cache(maxsize=16)
def _index(sha: str, review_size: int, review_mtime_ns: int, dataset_size: int, dataset_mtime_ns: int,
           grade: int, volume: int):
    review_path = _REVIEW/(sha+'.json')
    registry_path = datasets_root()/('ds-'+sha[:16])/'dataset.json'
    try:
        review=json.loads(review_path.read_text(encoding='utf8'))
        dataset=json.loads(registry_path.read_text(encoding='utf8'))
    except (OSError,ValueError,TypeError):
        return {}
    if (review.get('source_sha256')!=sha or review.get('grade')!=grade
            or review.get('volume')!=volume or review.get('human_gold') is not False
            or review.get('review_level')!='MODEL_VISUAL_SOURCE_COMPARE_NOT_TEACHER_GOLD'
            or dataset.get('source_sha256')!=sha
            or dataset.get('dataset_id')!='ds-'+sha[:16]):
        return {}
    checked={}
    physical_rows={}
    for row in glossary_rows_for_term(dataset,None,grade=grade,volume=volume):
        # External image corrections are independently validated against raw
        # SourceBlock cell IDs by the existing _visually_checked_overrides.
        from .unit_lexical_facets_v1 import _verified_extra
        meaning,ipa,head,rejected=_verified_extra(row)
        word = _clean(head or row.word)
        anchors = tuple(bid for field,bid,_ in row.parts if field=="headword")
        if not anchors or not re.fullmatch(r"[a-z][a-z' -]{1,70}",word):
            continue
        # Unreviewed occurrences count for ambiguity too. A reviewed sense
        # on another glossary page must not overwrite the already anchored row.
        physical_rows.setdefault(word,set()).add((int(row.page),anchors[0]))
        if (rejected or not meaningful_gloss(meaning) or not valid_ipa(ipa)):
            continue
        unit_tag=re.fullmatch(r"Unit\s*(\d{1,2})",str(row.unit_text or ""),re.I)
        value={'meaning_vi':meaning,'ipa':ipa,'glossary_page':int(row.page),
               'glossary_source_block':anchors[0],
               'unit':int(unit_tag.group(1)) if unit_tag else None}
        for bid in anchors:
            checked.setdefault((word,int(row.page),bid),[]).append(value)
    result={}
    for key,values in checked.items():
        first=values[0]
        if all(v==first for v in values):
            result[key]=first
    for word,anchors in physical_rows.items():
        if len(anchors)==1:
            page,bid=next(iter(anchors))
            if (word,page,bid) in result:
                result[word]=result[(word,page,bid)]
    return result


@lru_cache(maxsize=8)
def _primary_reviewed_wordlist(sha: str, size: int, mtime_ns: int, ds_size: int,
                               ds_mtime_ns: int, grade: int, volume: int) -> dict:
    """Read exact source-block visual Wordlist of grade 1–2, not raw OCR.

    Original source images have already been model-transcribed, but not
    teacher approved. Enforce the active dataset's immutable headword block,
    printed word, page and reviewed Unit to prevent cross-Unit assertions.
    """
    if grade not in (1,2) or volume!=1:
        return {}
    review=Path('data/reviewed/wordlist_visual_rows')/(sha+'.json')
    dataset_file=datasets_root()/('ds-'+sha[:16])/'dataset.json'
    try:
        payload=json.loads(review.read_text(encoding='utf8'))
        dataset=json.loads(dataset_file.read_text(encoding='utf8'))
    except (OSError,ValueError):
        return {}
    if (payload.get('source_sha256')!=sha or payload.get('grade')!=grade
            or payload.get('volume')!=volume or dataset.get('source_sha256')!=sha
            or not str(payload.get('review_status','')).startswith('model_visual_transcription_not_human_approved')):
        return {}
    physical={(str(block.get('block_id')),int(page['page_number'])): str(block.get('normalized_text') or '')
              for page in dataset.get('pages',[]) for block in page.get('blocks',[])}
    indexed={}
    duplicates=set()
    for item in payload.get('items',[]):
        try:
            word=_clean(item['word']);page=int(item['page']);unit=int(item['unit'])
            exact=[part for part in item['parts'] if part[0]=='headword']
            if len(exact)!=1 or page < 1 or unit < 1:
                continue
            _,bid,text=exact[0]
            # The printed primary Wordlist includes numeral hints such as
            # "năm (5)". The student-facing lexical meaning is "năm";
            # preserve the number/printed original in the immutable review.
            meaning=str(item.get('meaning_vi') or '').strip()
            display_meaning=re.sub(r'\s*\(\d{1,2}\)\s*$', '', meaning).strip()
            if (physical.get((bid,page))!=text or _clean(text)!=word
                    or not meaningful_gloss(display_meaning)
                    or not valid_ipa(item.get('ipa'))):
                continue
            key=(unit,word,page,bid)
            if key in indexed:
                duplicates.add(key)
            indexed[key]={'meaning_vi':display_meaning,'ipa':item['ipa'],
                          'glossary_page':page,'glossary_source_block':bid}
        except (ValueError,TypeError,KeyError,IndexError):
            continue
    for key in duplicates:
        indexed.pop(key,None)
    return indexed


def apply_visual_source_crosswalk(profile: dict, published: list[dict]) -> list[dict]:
    try:
        grade,volume=int(profile['grade']),int(profile['volume'])
        graph=str(profile['source_graph'])
        sha=graph.removeprefix('urn:alphamini:kb-v3:source:')
        if not _SHA.fullmatch(sha) or not 1<=grade<=12 or volume not in (1,2):
            return published
        from src.rag.kb_adapter import KBDataReader
        official=KBDataReader().registered_source(grade,volume)
        if official.source_sha256!=sha:
            return published
        dataset=datasets_root()/('ds-'+sha[:16])/'dataset.json'
        ds=dataset.stat()
        if grade in (1,2):
            review=Path('data/reviewed/wordlist_visual_rows')/(sha+'.json')
            rs=review.stat()
            matches=_primary_reviewed_wordlist(sha,rs.st_size,rs.st_mtime_ns,
                                                ds.st_size,ds.st_mtime_ns,grade,volume)
        else:
            review=_REVIEW/(sha+'.json')
            rs=review.stat()
            matches=_index(sha,rs.st_size,rs.st_mtime_ns,ds.st_size,ds.st_mtime_ns,grade,volume)
    except (OSError,ValueError,KeyError,TypeError):
        return published
    if not matches:return published
    answer=[]
    for record in published:
        row=dict(record)
        source=row.get('source') or {}
        if source.get('graph')!=graph:
            answer.append(row)
            continue
        word=_clean(row.get('word'))
        if grade in (1,2):
            try:
                key=(int(profile['unit']),word,int(source['page']),str(source['block']))
            except (ValueError,TypeError,KeyError):
                key=None
            checked=matches.get(key) if key else None
        else:
            try:
                anchor=(word,int(source["page"]),str(source["block"]))
            except (ValueError,TypeError,KeyError):
                answer.append(row)
                continue
            exact=matches.get(anchor)
            checked=exact or matches.get(word)
            if checked and checked.get("unit") is not None:
                selected_unit=profile.get("unit")
                if ((selected_unit is None and not exact)
                        or (selected_unit is not None and str(checked["unit"])!=str(selected_unit))):
                    checked=None
        if not checked:
            answer.append(row)
            continue
        mo=row.get('display_meaning_origin') or row.get('meaning_origin') or ''
        io=row.get('display_ipa_origin') or row.get('lexical_origin') or ''
        changed=False
        if mo in _BAD_ORIGINS or not meaningful_gloss(row.get('meaning_vi')):
            row['meaning_vi']=checked['meaning_vi']
            row['display_meaning_origin']=_PROVENANCE
            changed=True
        if io in _BAD_ORIGINS or not valid_ipa(row.get('ipa')):
            row['ipa']=checked['ipa']
            row['display_ipa_origin']=_PROVENANCE
            row.pop('display_ocr_needs_repair',None)
            changed=True
        if changed:
            row['source_visual_review']={'pdf_page':checked['glossary_page'],
                  'source_block':checked['glossary_source_block'],'source_graph':graph,
                  'review_level':'MODEL_VISUAL_SOURCE_COMPARE_NOT_TEACHER_GOLD'}
        answer.append(row)
    return answer
