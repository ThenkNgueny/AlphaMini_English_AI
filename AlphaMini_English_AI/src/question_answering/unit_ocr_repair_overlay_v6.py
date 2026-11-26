"""Validated SHA-pinned OCR repair/missing-word overlay for all Unit readers.

Never mutates original OCR, Canonical/Dataset, RDF/Fuseki or Gold.
Every accepted meaning is machine-assisted, source Wordlist-correlated,
and tied to the exact original English Unit SourceBlock + content fingerprint.
"""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path

from .source_glossary_v3 import normalize_headword
from .unit_lexical_corroboration_v5 import ROOT, _book, _contains_headword, _SHA, _SOURCE
from .unit_student_presentation_v5 import meaningful_gloss

REPAIRED=ROOT/"data/working/qa_ocr_missing_repaired_v6.json"


@lru_cache(maxsize=3)
def _read(path:str,size:int,mtime_ns:int):
    try:
        data=json.loads(Path(path).read_text("utf8"))
    except (OSError,ValueError,TypeError):
        return {}
    if (data.get("schema_version")!=6
        or data.get("status")!="MODEL_OCR_AND_MISSING_SOURCE_CORROBORATED_QA_SHADOW_NOT_GOLD"
        or data.get("human_gold") is not False
        or data.get("production_modified") is not False):
        return {}
    grouped={}
    for row in data.get("items") or []:
        if not isinstance(row,dict):continue
        if row.get("human_gold") is not False or row.get("independent_human_approved") is not False:
            continue
        grouped.setdefault(str(row.get("source_sha256") or ""),[]).append(row)
    return grouped


def repaired_word_meanings(profile:dict, selected:list[dict],
                           book_glosses:dict[str,dict])->dict[str,dict]:
    graph=str(profile.get("source_graph") or "")
    if not graph.startswith(_SOURCE) or not selected or not REPAIRED.is_file():
        return {}
    sha=graph[len(_SOURCE):]
    if not _SHA.fullmatch(sha):
        return {}
    blocks=_book(sha)
    if blocks is None:
        return {}
    stat=REPAIRED.stat()
    rows=_read(str(REPAIRED),stat.st_size,stat.st_mtime_ns).get(sha,[])
    if not rows:
        return {}
    try:
        grade=int(profile["grade"])
        volume=int(profile["volume"])
        unit=int(profile["unit"])
        pages=profile["pdf_pages"]
        first=int(pages["start"])
        end=int(pages["exclusive_end"])
    except (ValueError,KeyError,TypeError):
        return {}
    candidate_by_word={}
    for record in rows:
        if (record.get("source_graph")!=graph
            or record.get("unit_content_sha256")!=profile.get("content_sha256")
            or (record.get("grade"),record.get("volume"),record.get("unit"))!=(grade,volume,unit)
            or record.get("origin") not in (
                "MODEL_ASSISTED_SAME_PDF_OCR_CORRECTION_NOT_GOLD",
                "MODEL_ASSISTED_PRINTED_REFERENCE_WORDLIST_NOT_GOLD",
            )):
            continue
        key=normalize_headword(record.get("word") or "")
        if key:
            candidate_by_word.setdefault(key,[]).append(record)
    results={}
    for term in selected:
        word=str(term.get("word") or "").strip()
        key=normalize_headword(word)
        proposals=candidate_by_word.get(key) or []
        if not proposals:continue
        proof=term.get("source") or (term.get("evidence") or [None])[0] or {}
        try:
            p=int(proof["page"])
            b=str(proof["block"])
        except (KeyError,TypeError,ValueError):
            continue
        if (proof.get("graph")!=graph
                or not _contains_headword(blocks.get((p,b),""),word)):
            continue
        book=book_glosses.get(key) or {}
        if not (first<=p<end or
                (book.get("wordlist_page")==p
                 and book.get("wordlist_block")==b)):
            continue
        valid=[]
        for row in proposals:
            if (row["source_page"],row["source_block"])!=(p,b):
                # A Unit may mention a word repeatedly in several real blocks:
                # accept only the explicitly anchored occurrences from inventory.
                occurrences=row.get("occurrences") or []
                if not any(
                    (int(o.get("source_page") or -1),o.get("source_block"))==(p,b)
                    and o.get("unit_content_sha256")==profile.get("content_sha256")
                    for o in occurrences
                ):
                    continue
            meaning=meaningful_gloss(row.get("meaning_vi"))
            if not meaning:continue
            evidence=row.get("source_wordlist_evidence") or []
            if not evidence:continue
            correct_evidence=True
            for printed in evidence:
                ref_sha=printed.get("source_sha256") or ""
                dataset_sha=printed.get("dataset_sha256") or ""
                source_blocks=_book(ref_sha,dataset_sha)
                try:
                    ep=int(printed["wordlist_page"])
                    eb=str(printed["wordlist_block"])
                except (KeyError,TypeError,ValueError):
                    correct_evidence=False
                    break
                if (source_blocks is None or not
                    _contains_headword(
                        source_blocks.get((ep,eb),""),
                        printed.get("wordlist_headword") or ""
                    )):
                    correct_evidence=False
                    break
            if not correct_evidence:continue
            if row["kind"]=="ocr":
                if (book.get("status")!="unreviewed_wordlist_ocr"
                    or book.get("wordlist_page")!=row.get("wordlist_page",row["source_wordlist_evidence"][0].get("wordlist_page"))
                    or book.get("wordlist_block")!=row.get("wordlist_block",row["source_wordlist_evidence"][0].get("wordlist_block"))
                    or book.get("meaning_vi")!=row.get("raw_meaning_ocr")):
                    # The OCR repair must refer to the actual Wordlist row
                    # in *this* book, not a coincidental cross-book headword.
                    continue
            elif row["kind"]=="missing" and book.get("meaning_vi"):
                # The current book already has a printed gloss; do not
                # substitute a potentially different sense from another book.
                continue
            else:
                if row["kind"] not in ("ocr","missing"):continue
            valid.append(row)
        if len(valid)!=1:continue
        row=valid[0]
        results[key]={
            "meaning_vi":row["meaning_vi"],
            "status":"MODEL_ASSISTED_SOURCE_WORDLIST_CORRELATED_NOT_GOLD",
            "source_sha256":sha,
            "source_page":p,"source_block":b,
            "confidence_heuristic":row.get("confidence_heuristic"),
        }
    return results
