"""Context-grounded model translations for words missing printed Wordlist glosses.

Only exact authentic SourceBlocks and context sentences from the same live
Unit profile are eligible. The *English evidence* is source-backed; Vietnamese
meaning is explicitly model-generated and NOT a publisher-printed Wordlist
meaning or independently approved Gold. Metadata never changes Canonical/RDF.
"""
from __future__ import annotations
from src.data_source import source_dataset_path, dataset_path as resolve_dataset_path, datasets_root

from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re

from .source_glossary_v3 import normalize_headword
from .unit_student_presentation_v5 import meaningful_gloss
from .unit_lexical_corroboration_v5 import ROOT,_book,_contains_headword,_SHA,_SOURCE

PATH=ROOT/"data/working/qa_contextual_english_vi_shadow_v7.json"


@lru_cache(maxsize=3)
def _rows(path:str,size:int,mtime_ns:int):
    try:
        data=json.loads(Path(path).read_text("utf8"))
    except (OSError,ValueError,TypeError):
        return {}
    if (data.get("schema_version")!=7
        or data.get("status")!="GPT6_CONTEXTUAL_SOURCE_ANCHORED_SHADOW_NOT_HUMAN_GOLD"
        or data.get("human_gold") is not False
        or data.get("production_modified") is not False):
        return {}
    bysha={}
    for row in data.get("items",[]):
        if (not isinstance(row,dict) or row.get("model_only") is not True
                or row.get("independent_human_gold") is not False
                or row.get("origin")!="GPT6_CONTEXTUAL_VI_MEANING_NOT_PRINTED_WORDLIST"):
            continue
        bysha.setdefault(row["source_sha256"],[]).append(row)
    return bysha


def contextual_source_meanings(profile:dict,selected:list[dict],
                                book_glosses:dict[str,dict])->dict[str,dict]:
    graph=str(profile.get("source_graph") or "")
    if not graph.startswith(_SOURCE) or not selected or not PATH.is_file():
        return {}
    sha=graph[len(_SOURCE):]
    if not _SHA.fullmatch(sha):
        return {}
    current=_book(sha)
    if current is None:
        return {}
    stat=PATH.stat()
    grouped=_rows(str(PATH),stat.st_size,stat.st_mtime_ns)
    rows=grouped.get(sha,[])
    if not rows:
        return {}
    from .unit_lexical_corroboration_v5 import _digest
    ds=source_dataset_path(sha)
    if not ds.is_file():
        return {}
    ds_stat=ds.stat()
    current_ds_sha=_digest(str(ds),ds_stat.st_size,ds_stat.st_mtime_ns)
    examples={str(x.get("text") or ""):x for x in profile.get("language_examples") or []
              if x.get("evidence")}
    by_word={}
    for item in rows:
        if (item.get("source_graph")!=graph
            or item.get("unit_content_sha256")!=profile.get("content_sha256")
            or item.get("source_dataset_sha256")!=current_ds_sha
            or (item.get("grade"),item.get("volume"),item.get("unit"))!=
                (profile.get("grade"),profile.get("volume"),profile.get("unit"))):
            continue
        word=normalize_headword(item.get("word") or "")
        if word:
            by_word.setdefault(word,[]).append(item)
    answers={}
    for term in selected:
        word=str(term.get("word") or "").strip()
        key=normalize_headword(word)
        # Any same-book printed Wordlist sense takes precedence over a
        # machine-only contextual translation, even when OCR is imperfect.
        if book_glosses.get(key,{}).get("meaning_vi"):
            continue
        p=term.get("source") or (term.get("evidence") or [None])[0] or {}
        try:
            page=int(p["page"])
            block=str(p["block"])
        except (KeyError,ValueError,TypeError):
            continue
        if p.get("graph")!=graph or not _contains_headword(current.get((page,block),""),word):
            continue
        candidates=[]
        for item in by_word.get(key,[]):
            if (int(item["source_page"]),item["source_block"])!=(page,block):
                continue
            sentence=item.get("context_sentence") or ""
            example=examples.get(sentence)
            if not example:
                continue
            if hashlib.sha256(sentence.encode("utf8")).hexdigest()!=item.get("context_sentence_sha256"):
                continue
            if not _contains_headword(sentence,word):
                continue
            meaning=meaningful_gloss(item.get("meaning_vi"))
            if meaning:
                candidates.append((item,meaning))
        if len(candidates)!=1:
            continue
        item,meaning=candidates[0]
        answers[key]={
            "meaning_vi":meaning,
            "status":"MODEL_CONTEXTUAL_TRANSLATION_NOT_IN_PRINTED_WORDLIST",
            "source_sha256":sha,"source_page":page,"source_block":block,
            "human_gold":False,
        }
    return answers
