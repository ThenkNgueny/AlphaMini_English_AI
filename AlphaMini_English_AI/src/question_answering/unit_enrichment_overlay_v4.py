"""Read validated machine Vietnamese annotations for any Global Success Unit.

All values are proposals; no value here becomes a canonical triple, OCR Gold,
publisher's Wordlist meaning or a verified dictionary entry. The original
source graph, physical PDF SHA, Unit fingerprint and SourceBlock ID are
rechecked before showing even a caution-labelled translation.
"""
from __future__ import annotations

from functools import lru_cache
import json
import hashlib
from pathlib import Path
import re

from .unit_language_validation_v1 import accepted_ai_word_meaning, accepted_word_meaning
from .unit_source_glossary_v2 import _cached_verified_pdf

ROOT=Path(__file__).resolve().parents[2]
SOURCE="urn:alphamini:kb-v3:source:"
SHA=re.compile(r"^[0-9a-f]{64}$")
ALLOWED={
    "AI_VISUAL_PDF_WORDLIST_CHECKED_NOT_GOLD",
    "CROSSBOOK_WORDLIST_SUPPORTED_AI_DRAFT",
}


@lru_cache(maxsize=32)
def _read(path:str,size:int,mtime_ns:int)->dict:
    try:
        data=json.loads(Path(path).read_text("utf8"))
    except (OSError,ValueError,TypeError):
        return {}
    return data if isinstance(data,dict) else {}


def source_bound_machine_meanings(profile:dict, selected:list[dict],
                                  book_glosses:dict[str,dict]) -> dict[str,dict]:
    graph=str(profile.get("source_graph") or "")
    if not graph.startswith(SOURCE):return {}
    sha=graph[len(SOURCE):]
    if not SHA.fullmatch(sha):return {}
    book=ROOT/"data/working/vi_vocab_enrichment_v4/books"/(sha+".json")
    pdf=ROOT/"data/canonical"/("s-"+sha[:32])/"sources/original.pdf"
    if not book.is_file() or not pdf.is_file():return {}
    pdfstat=pdf.stat()
    if _cached_verified_pdf(str(pdf),pdfstat.st_size,pdfstat.st_mtime_ns)!=sha:
        return {}
    stat=book.stat()
    bundle=_read(str(book),stat.st_size,stat.st_mtime_ns)
    if bundle.get("source_sha256")!=sha or bundle.get("status")!="LLM_VI_LEXICAL_SHADOW_NOT_GOLD":
        return {}
    units={}
    for word in selected:
        proof=word.get("source") or (word.get("evidence") or [None])[0] or {}
        if proof.get("graph")!=graph or not proof.get("block"):continue
        units[str(word.get("word") or "").casefold()]=(word,proof)
    answers={}
    for candidate in bundle.get("items",[]):
        if not isinstance(candidate,dict):continue
        if (candidate.get("source_sha256")!=sha or candidate.get("source_graph")!=graph
                or candidate.get("decision") not in ALLOWED
                or candidate.get("review_status")!="AI_UNREVIEWED"
                or candidate.get("human_gold") is not False):
            continue
        key=str(candidate.get("word") or "").casefold()
        terms=units.get(key)
        if terms is None or key in answers:continue
        word,proof=terms
        occurrence=next((
            x for x in candidate.get("occurrences",[])
            if (x.get("grade")==profile.get("grade")
                and x.get("volume")==profile.get("volume")
                and x.get("unit")==profile.get("unit")
                and x.get("unit_content_sha256")==profile.get("content_sha256")
                and x.get("source_page")==proof.get("page")
                and x.get("source_block")==proof.get("block"))
        ),None)
        if not occurrence:continue
        meaning=str(candidate.get("meaning_vi") or "").strip()
        kind=candidate.get("kind")
        source=book_glosses.get(key) or {}
        if kind=="ocr":
            if (source.get("status")!="unreviewed_wordlist_ocr"
                    or candidate.get("raw_meaning_ocr")!=source.get("meaning_vi")
                    or candidate.get("wordlist_page")!=source.get("wordlist_page")
                    or candidate.get("wordlist_block")!=source.get("wordlist_block")
                    or candidate.get("decision")!="AI_VISUAL_PDF_WORDLIST_CHECKED_NOT_GOLD"):
                continue
            # A literal image-reread can correct larger OCR omissions. Require
            # the exact pinned page image SHA and restrict the path to our
            # review gallery rather than accepting machine-only string edits.
            image_base=(ROOT/"data/reports/qa/vi_ocr_batch_v4_pdf_visual").resolve()
            relative=str(candidate.get("pdf_visual_evidence") or "")
            review_image=(ROOT/relative).resolve()
            if not (review_image.is_relative_to(image_base) and review_image.is_file()
                    and hashlib.sha256(review_image.read_bytes()).hexdigest() ==
                    candidate.get("pdf_visual_sha256")):
                continue
            approved=accepted_ai_word_meaning(word["word"],meaning)
            label="AI đối chiếu ảnh Wordlist PDF gốc; chưa Gold độc lập"
        elif kind=="missing":
            if (source.get("meaning_vi")
                    or candidate.get("decision")!="CROSSBOOK_WORDLIST_SUPPORTED_AI_DRAFT"
                    or not candidate.get("crossbook_evidence")):
                continue
            approved=accepted_ai_word_meaning(word["word"],meaning)
            label="AI dịch, đã đối chiếu Wordlist PDF sách khác; chưa duyệt"
        else:
            continue
        if approved:
            answers[key]={
                "meaning_vi":approved,
                "label":label,
                "origin":candidate["decision"],
                "confidence_heuristic":float(candidate.get("confidence") or 0),
                "wordlist_page":source.get("wordlist_page"),
                "source_sha256":sha,
                "source_page":proof["page"],"source_block":proof["block"],
                "human_approved":False,
            }
    return answers
