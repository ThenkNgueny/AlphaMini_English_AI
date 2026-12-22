"""Image-checked Vietnamese Wordlist meanings for learner display only.

Separate, independently rendered original-PDF page images and exact physical
Glossary SourceBlock triples are required. Any mismatched SHA, Unit, word,
bookmap membership, page, block, OCR value or image checksum fails closed.
No writes to Fuseki, canonical PDF, OCR Dataset or Wordlist RDF.
This is machine/source-image transcription, NOT teacher-approved Gold.
"""
from __future__ import annotations

from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re

from .unit_student_presentation_v5 import meaningful_gloss
from .unit_vocab_display_v1 import valid_ipa
from .unit_source_glossary_v2 import ROOT, _cached_verified_pdf

DIR = ROOT / "data/reviewed/unit_wordlist_image_meanings_v1"
_GRAPH = "urn:alphamini:kb-v3:source:"
_SCHEMA = "alphamini-unit-wordlist-image-meaning-v1"
_REVIEW = "SOURCE_PDF_IMAGE_TRANSCRIPTION_NOT_TEACHER_GOLD"
_ORIGIN = "pdf_wordlist_visual_transcription_not_teacher_gold"
_WORD = re.compile(r"[a-z][a-z' -]{0,75}\Z", re.I)


@lru_cache(maxsize=32)
def _read_ledger(path: str, size: int, modified_ns: int):
    try:
        return json.loads(Path(path).read_text("utf8"))
    except (OSError, ValueError, TypeError):
        return {}


def _has_word(raw_text: str, word: str) -> bool:
    return bool(re.search(r"(?<![a-z])"+re.escape(word.casefold())+
                          r"(?![a-z])",str(raw_text or "").casefold()))


_PRINTED_POS = re.compile(
    r"\s*\((?:n|v|adj|adv|pre|prep|pro|pron|det|con|conj|np|phr v|n\s*,\s*v|v\s*,\s*n)\)\s*\Z",
    re.I,
)


def _glossary_headword(raw_word: str) -> str:
    # Compare the exact printed headword without only a recognized POS suffix.
    # The original OCR label still has to match the exact headword SourceBlock.
    return _PRINTED_POS.sub("", str(raw_word or "").strip()).casefold()


def _matches_printed_headword(printed: str, word: str) -> bool:
    if printed == word or (word.endswith("s") and word[:-1] == printed):
        return True
    # E.g. the appendix prints “go (to school)” and the lesson prints
    # “go to school”. Flatten only one English qualifier and require
    # literal equality; the caller still verifies both physical anchors.
    match = re.fullmatch(r"(\([a-z][a-z '-]*\) [a-z][a-z '-]*|[a-z][a-z '-]* \([a-z][a-z '-]*\))", printed)
    return bool(match and printed.replace("(", "").replace(")", "") == word)


def _source_record(profile, row, reference):
    """One printed Unit word backed by exact SourceBlock(s), including split OCR."""
    word=str(row.get("word") or "").strip().casefold()
    if word != reference.get("word") or not _WORD.fullmatch(word):
        return False
    anchor=row.get("source") or {}
    target=reference.get("source") or {}
    if (anchor.get("graph")!=profile.get("source_graph")
            or anchor.get("page")!=target.get("page")
            or anchor.get("block")!=target.get("block")):
        return False
    return True


def apply_wordlist_image_meanings(profile: dict, rows: list[dict],
                                  *, reader=None) -> list[dict]:
    """Promote proven image-transcribed Vietnamese display glosses, nothing else.

    A visual image is not human Gold. A title-only or incidental sentence
    cannot establish a taught vocabulary membership. The EXACT unit_wordlist
    member, BookMap blocks and the original book Glossary triplet must agree.
    """
    if not rows:
        return rows
    graph=str(profile.get("source_graph") or "")
    if not graph.startswith(_GRAPH) or len(graph)!=len(_GRAPH)+64:
        return rows
    sha=graph[len(_GRAPH):]
    if not re.fullmatch("[a-f0-9]{64}",sha):
        return rows
    try:
        grade,volume,unit=(int(profile[x]) for x in ("grade","volume","unit"))
    except (KeyError,TypeError,ValueError):
        return rows
    ledger=DIR/sha/("unit-%02d.json"%unit)
    if not ledger.is_file():
        return rows
    stat=ledger.stat()
    doc=_read_ledger(str(ledger),stat.st_size,stat.st_mtime_ns)
    if (not isinstance(doc,dict) or doc.get("schema")!=_SCHEMA
            or doc.get("source_sha256")!=sha
            or doc.get("source_graph")!=graph
            or (doc.get("grade"),doc.get("volume"),doc.get("unit"))!=(grade,volume,unit)
            or doc.get("review_method")!=_REVIEW
            or doc.get("human_gold") is not False
            or not isinstance(doc.get("entries"),list)):
        return rows
    pdf=(ROOT/"data/canonical"/("s-"+sha[:32])/"sources/original.pdf")
    if not pdf.is_file():
        return rows
    pstat=pdf.stat()
    if _cached_verified_pdf(str(pdf),pstat.st_size,pstat.st_mtime_ns)!=sha:
        return rows

    from src.rag.kb_adapter import KBDataReader
    from .source_glossary_v3 import glossary_rows_for_term
    from .unit_lexical_facets_v1 import unit_wordlist_terms
    reader=reader or KBDataReader()
    try:
        registered=reader.registered_source(grade,volume)
        if registered.source_sha256!=sha:
            return rows
        data=reader._dataset(registered)
        unit_words=unit_wordlist_terms(profile,maximum=250)
        glossary_rows=glossary_rows_for_term(data,None,grade=grade,volume=volume)
    except (ValueError,TypeError,OSError,KeyError):
        return rows
    physical={
        (int(p["page_number"]),str(b.get("block_id"))):
        str(b.get("normalized_text") or "")
        for p in data.get("pages") or []
        for b in p.get("blocks") or []
    }
    members={}
    for item in unit_words:
        word=str(item.get("word") or "").casefold()
        if not word or word in members:
            continue
        src=item.get("source") or {}
        if src.get("graph")!=graph:
            continue
        members[word]=item
    selected={str(row.get("word") or "").casefold():row for row in rows}
    corrections={}
    for evidence in doc["entries"]:
        if not isinstance(evidence,dict):
            return rows
        word=str(evidence.get("word") or "").casefold()
        printed=str(evidence.get("printed_headword") or "").casefold()
        target=selected.get(word)
        member=members.get(word)
        if not target or not member or word in corrections:
            return rows
        if not _source_record(profile,target,member):
            return rows
        ref=target.get("source") or {}
        block_ids=member.get("source_block_ids") or [ref.get("block")]
        if not isinstance(block_ids,list):
            return rows
        bookmap_page=ref.get("page")
        if not all((bookmap_page,bid) in physical for bid in block_ids):
            return rows
        printed_text=" ".join(physical[(bookmap_page,bid)] for bid in block_ids)
        if not _has_word(printed_text,word):
            return rows
        if not _matches_printed_headword(printed, word):
            return rows
        matches=[g for g in glossary_rows
                 if _glossary_headword(g.word)==printed
                 and int(g.page)==evidence.get("glossary_page")]
        if len(matches)!=1:
            return rows
        exact=matches[0]
        src_parts={name:(bid,ocr) for name,bid,ocr in exact.parts}
        kinds=("headword","meaning","pronunciation") if "ipa" in evidence else ("headword","meaning")
        for kind in kinds:
            ident=evidence.get(kind+"_block")
            observed=evidence.get("raw_"+kind)
            if src_parts.get(kind)!=(ident,observed):
                return rows
            if physical.get((exact.page,ident))!=observed:
                return rows
        image_file=evidence.get("evidence_image")
        if (not isinstance(image_file,str)
                or Path(image_file).name!=image_file):
            return rows
        path=ledger.parent/image_file
        if (not path.is_file()
                or sha256(path.read_bytes()).hexdigest()!=evidence.get("evidence_image_sha256")):
            return rows
        meaning=meaningful_gloss(evidence.get("meaning_vi"))
        if not meaning:
            return rows
        ipa=valid_ipa(evidence.get("ipa")) if "ipa" in evidence else None
        if "ipa" in evidence and not ipa:
            return rows
        corrections[word]=(meaning,int(exact.page),ipa)
    result=[]
    from .unit_wordlist_p4_source_guard_v1 import learner_ipa, learner_meaning
    for row in rows:
        current=dict(row)
        word=str(current.get("word") or "").casefold()
        corrected=corrections.get(word)
        # Source-reviewed/teacher-reviewed meaning already wins.
        if corrected and learner_meaning(current)[0] is None:
            current["meaning_vi"]=corrected[0]
            current["display_meaning_origin"]=_ORIGIN
            current["reviewed_glossary_page"]=corrected[1]
            current["pdf_visual_review_source"]=True
        if corrected and corrected[2] and current.get("ipa_required") is not False:
            ipa_origin=(current.get("display_ipa_origin") or current.get("lexical_origin"))
            # Direct evidence for this printed sense outranks a dictionary
            # reference, but does not overwrite other checked PDF/Gold IPA.
            if (not learner_ipa(current)[0] or
                ipa_origin in {"attested_source_wordlist_dictionary",
                               "cmudict_0_7b_en_us_external_reference_not_gold",
                               "printed_wordlist_ocr","source_wordlist_ocr"}):
                current["ipa"]=corrected[2]
                current["display_ipa_origin"]=_ORIGIN
                current["reviewed_glossary_page"]=corrected[1]
                current["pdf_visual_review_source"]=True
                current.pop("display_ocr_needs_repair",None)
        result.append(current)
    return result
