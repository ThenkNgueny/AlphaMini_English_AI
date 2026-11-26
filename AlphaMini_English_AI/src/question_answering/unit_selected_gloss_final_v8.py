"""Fail-closed source-pinned machine gloss fallback for QA-selected words.

All 139 previously untranslated displayed source terms are ledgered with
actual original PDF SHA, Dataset hash, Unit content SHA and original text
block. No Unit or headword cases hardcoded here; candidate Vietnamese and
optional OCR spelling-display correction are declared only in a separate
reviewable model ledger. This is NOT independently approved Gold.
"""
from __future__ import annotations
from functools import lru_cache
import hashlib
import json
from pathlib import Path

from .unit_lexical_corroboration_v5 import (
    ROOT,_SOURCE,_SHA,_book,_contains_headword,
)
from .unit_student_presentation_v5 import meaningful_gloss
from .source_glossary_v3 import normalize_headword

LEDGER=ROOT/"data/working/qa_selected_100pct_source_pinned_v8.json"
IMGROOT=(ROOT/"data/reports/qa/qa_ocr_headword_visual_v8").resolve()


@lru_cache(maxsize=4)
def _ledger(path:str,size:int,mtime:int):
    try:
        report=json.loads(Path(path).read_text("utf8"))
    except (OSError,ValueError,TypeError):
        return {}
    if (report.get("schema_version")!=8
            or report.get("status")!="QA_SELECTED_GLOSS_COVERAGE_SOURCE_BOUNDED_MACHINE_ONLY"
            or report.get("human_gold") is not False
            or report.get("source_files_modified") is not False):
        return {}
    records={}
    for entry in report.get("items") or []:
        if (not isinstance(entry,dict)
            or entry.get("origin")!="MODEL_SUGGESTED_LEXICAL_GLOSS_AND_ORIGINAL_PDF_ANCHORED_NOT_GOLD"
            or entry.get("independent_human_gold") is not False
            or entry.get("model_only") is not True):
            continue
        key=(entry.get("source_graph"),entry.get("grade"),entry.get("volume"),
             entry.get("unit"),normalize_headword(entry.get("word") or ""))
        records.setdefault(key,[]).append(entry)
    return records


def selected_source_bound_glosses(profile:dict,
                                  selected:list[dict],
                                  book_glosses:dict[str,dict])->dict[str,dict]:
    graph=str(profile.get("source_graph") or "")
    if not graph.startswith(_SOURCE) or not LEDGER.is_file():
        return {}
    sha=graph[len(_SOURCE):]
    if not _SHA.fullmatch(sha):
        return {}
    stat=LEDGER.stat()
    index=_ledger(str(LEDGER),stat.st_size,stat.st_mtime_ns)
    if not index:
        return {}
    result={}
    try:
        grade=int(profile["grade"]);vol=int(profile["volume"])
        unit=int(profile["unit"])
        pages=profile.get("pdf_pages") or {}
        first=int(pages["start"]);end=int(pages["exclusive_end"])
    except (TypeError,ValueError,KeyError):
        return {}
    for term in selected:
        word=str(term.get("word") or "").strip()
        headword=normalize_headword(word)
        if not word or headword in result:
            continue
        key=(graph,grade,vol,unit,headword)
        matches=index.get(key) or []
        if len(matches)!=1:
            continue
        row=matches[0]
        if (row.get("source_sha256")!=sha
            or row.get("unit_content_sha256")!=profile.get("content_sha256")):
            continue
        # Forbid stale/faked PDF and Dataset snapshots. Both are hashed
        # by _book; file metadata invalidates memoized cache automatically.
        blocks=_book(sha,row.get("dataset_snapshot_sha256"))
        if blocks is None:
            continue
        try:
            p=int(row["source_page"]);b=str(row["source_block"])
        except (KeyError,TypeError,ValueError):
            continue
        if not (first<=p<end):
            # Wordlist rows can appear in an appendix beyond the lesson's
            # physical page interval. If the same Unit lexical selector
            # explicitly marked this word as an authentic printed Wordlist
            # item, and page/block/source graph match the current Dataset,
            # do not require its noisy OCR meaning to be parsed separately.
            book=book_glosses.get(headword) or {}
            confirmed=(book.get("wordlist_page")==p
                       and book.get("wordlist_block")==b)
            printed=(term.get("source_status")=="printed_unit_wordlist_ocr"
                     and term.get("wordlist_page")==p
                     and (term.get("source") or {}).get("block")==b)
            if not (confirmed or printed):
                continue
        if not _contains_headword(blocks.get((p,b),""),word):
            continue
        source=term.get("source") or (term.get("evidence") or [None])[0] or {}
        if source.get("graph")!=graph:
            continue
        current_block=source.get("block")
        if current_block:
            if current_block!=b:
                continue
            # Physical page can differ from legacy start-page metadata;
            # the immutable SourceBlock ID plus actual Dataset position wins.
            if int(source.get("page") or -1)!=p:
                if not b.endswith(f"-p{p:04d}-b{b.rsplit('-b',1)[-1]}"):
                    continue
        else:
            # Some upper-grade candidates had only a Unit start page; we
            # rebuilt the physical source from an authentic example's evidence.
            if not any(
                _contains_headword(ex.get("text") or "",word)
                and any(e.get("graph")==graph
                        and e.get("page")==p
                        and e.get("block")==b for e in ex.get("evidence") or [])
                for ex in profile.get("language_examples") or []
            ):
                continue
        context=str(row.get("context_sentence") or "")
        if context:
            if (hashlib.sha256(context.encode("utf8")).hexdigest()
                    !=row.get("context_sentence_sha256")):
                continue
            if not any(ex.get("text")==context and ex.get("evidence")
                       for ex in profile.get("language_examples") or []):
                continue
            if not _contains_headword(context,word):
                continue
        meaning=meaningful_gloss(row.get("meaning_vi"))
        if not meaning:
            continue
        label=str(row.get("display_word") or word).strip()
        if label.casefold()!=word.casefold():
            # OCR machine correction is allowed only with saved proof
            # that can be opened side-by-side with the original PDF.
            if row.get("headword_ocr_correction") is not True:
                continue
            path=(ROOT/str(row.get("photo_evidence_path") or "")).resolve()
            if not (path.is_relative_to(IMGROOT)
                    and path.is_file()):
                continue
            from .unit_lexical_corroboration_v5 import _digest
            st=path.stat()
            if (_digest(str(path),st.st_size,st.st_mtime_ns)
                    !=row.get("photo_evidence_sha256")):
                continue
        elif row.get("headword_ocr_correction") is not False:
            continue
        result[headword]={
            "meaning_vi":meaning,"display_word":label,
            "status":"MODEL_GLOSS_SOURCE_BOUND_NOT_HUMAN_GOLD",
            "source_sha256":sha,"source_page":p,"source_block":b,
            "model_generated":True,"independent_human_gold":False,
        }
    return result
