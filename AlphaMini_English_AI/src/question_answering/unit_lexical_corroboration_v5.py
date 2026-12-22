"""Reader-only source-corroborated model glossary, with no false Gold claims.

Stores machine-assisted candidate meanings in an isolated JSON overlay, never
writes RDF/production Canonical/Dataset. Evidence is tied to two distinct
original PDF SHAs, immutable Dataset checksums and actual printed Wordlist
headword SourceBlocks. At answer time the Unit SourceBlock and page must
still exist in the current verified source book.
"""
from __future__ import annotations
from src.data_source import source_dataset_path, dataset_path as resolve_dataset_path, datasets_root

from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re

from .unit_source_glossary_v2 import ROOT,_cached_verified_pdf
from .source_glossary_v3 import normalize_headword
from .unit_student_presentation_v5 import meaningful_gloss

PATH="data/working/qa_llm_source_correlated_v5.json"
_SOURCE="urn:alphamini:kb-v3:source:"
_SHA=re.compile(r"^[0-9a-f]{64}$")


@lru_cache(maxsize=48)
def _digest(path:str,size:int,mtime:int)->str:
    digest=hashlib.sha256()
    with open(path,"rb") as file:
        for buf in iter(lambda:file.read(1024*1024),b""):
            digest.update(buf)
    return digest.hexdigest()


@lru_cache(maxsize=48)
def _blocks(path:str,size:int,mtime:int):
    data=json.loads(Path(path).read_text("utf8"))
    output={}
    for page in data.get("pages") or []:
        num=page.get("page_number")
        for item in page.get("blocks") or []:
            if item.get("block_id"):
                output[(num,item["block_id"])]=str(
                    item.get("normalized_text") or item.get("text") or "")
    return data.get("source_sha256"),output


@lru_cache(maxsize=3)
def _overlay(path:str,size:int,mtime:int):
    data=json.loads(Path(path).read_text("utf8"))
    if (data.get("schema_version")!=5
        or data.get("status")!="LLM_SOURCE_CORROBORATED_NONPRODUCTION_QA_LEXICON"
        or data.get("human_gold") is not False):
        return {}
    return {x["word"].casefold():x for x in data.get("accepted") or []
            if isinstance(x,dict) and x.get("human_gold") is False
            and x.get("approval_status")=="LLM_SOURCE_CORROBORATED_NOT_INDEPENDENT_HUMAN_GOLD"}


def _book(sha:str, expected_ds_sha:str|None=None):
    """Return current trusted physical source blocks only if source & Dataset match."""
    if not _SHA.fullmatch(sha):
        return None
    pdf=ROOT/"data/canonical"/("s-"+sha[:32])/"sources/original.pdf"
    dataset=source_dataset_path(sha)
    if not pdf.is_file() or not dataset.is_file():
        return None
    st=pdf.stat()
    if _cached_verified_pdf(str(pdf),st.st_size,st.st_mtime_ns)!=sha:
        return None
    dsst=dataset.stat()
    if expected_ds_sha and _digest(str(dataset),dsst.st_size,dsst.st_mtime_ns)!=expected_ds_sha:
        return None
    try:
        actual_sha,blocks=_blocks(str(dataset),dsst.st_size,dsst.st_mtime_ns)
    except (OSError,ValueError,KeyError,TypeError):
        return None
    return blocks if actual_sha==sha else None


def _contains_headword(text:str,word:str)->bool:
    normalized=normalize_headword(word)
    if not normalized:return False
    return bool(re.search(r"(?<![a-z])"+re.escape(normalized)+r"(?![a-z])",
                          text.casefold()))


def source_correlated_model_meanings(profile:dict,selected:list[dict],
                                     book_glosses:dict[str,dict]) -> dict[str,dict]:
    graph=str(profile.get("source_graph") or "")
    if not graph.startswith(_SOURCE):
        return {}
    sha=graph[len(_SOURCE):]
    if not _SHA.fullmatch(sha):
        return {}
    current=_book(sha)
    overlay=ROOT/PATH
    if current is None or not overlay.is_file():
        return {}
    st=overlay.stat()
    try:
        entries=_overlay(str(overlay),st.st_size,st.st_mtime_ns)
        first=int((profile.get("pdf_pages") or {})["start"])
        last=int((profile.get("pdf_pages") or {})["exclusive_end"])
    except (OSError,ValueError,TypeError,KeyError):
        return {}
    out={}
    for item in selected:
        word=str(item.get("word") or "").strip()
        key=normalize_headword(word)
        record=entries.get(key)
        if not record or word.casefold() in out:
            continue
        proof=item.get("source") or (item.get("evidence") or [None])[0] or {}
        try:
            page=int(proof["page"])
            block=str(proof["block"])
        except (ValueError,TypeError,KeyError):
            continue
        if proof.get("graph")!=graph or not _contains_headword(current.get((page,block),""),word):
            continue
        same_book_wordlist=book_glosses.get(key) or {}
        if not (first<=page<last or (
            same_book_wordlist.get("wordlist_page")==page
            and same_book_wordlist.get("wordlist_block")==block)):
            continue
        sources=record.get("source_evidence") or []
        if len({x.get("source_sha256") for x in sources})<2:
            continue
        if not meaningful_gloss(record.get("meaning_vi")):
            continue
        verified=True
        for source in sources:
            origin_sha=source.get("source_sha256") or ""
            source_blocks=_book(origin_sha,source.get("dataset_sha256"))
            try:
                row=(int(source["wordlist_page"]),str(source["wordlist_block"]))
            except (ValueError,TypeError,KeyError):
                verified=False
                break
            if (source_blocks is None or not
                _contains_headword(source_blocks.get(row,""),source.get("headword") or "")):
                verified=False
                break
        if not verified:continue
        # If the same book has a directly extracted Wordlist row, the source
        # OCR cannot conflict with the profile's supplied Wordlist sense.
        if same_book_wordlist and same_book_wordlist.get("meaning_vi"):
            direct=str(same_book_wordlist["meaning_vi"]).strip(" ,;.")
            allowed={str(x.get("raw_wordlist_meaning") or "").strip(" ,;.")
                     for x in sources if x.get("source_sha256")==sha}
            if not allowed or direct not in allowed:
                # A different meaning printed in this particular book takes
                # priority over a generic lemma sense from other books.
                continue
        out[key]={
            "meaning_vi":record["meaning_vi"],
            "status":"LLM_SOURCE_CORROBORATED_NOT_HUMAN_GOLD",
            "supporting_original_pdf_count":len({x["source_sha256"] for x in sources}),
        }
    return out
