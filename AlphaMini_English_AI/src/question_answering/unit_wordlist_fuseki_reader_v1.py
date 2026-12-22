"""Single authoritative Fuseki Wordlist lookup shared by Unit and word QA.

Values are always read from the same published RDF assertions. Source-scoped
queries never fall back to unchecked OCR IPA or model-generated pronunciations.
"""
from __future__ import annotations
import re
from src.kb.fuseki_client import FusekiClient

GRAPH = "urn:alphamini:kb-v3:wordlist-enrichment:v1"
VOC = "urn:alphamini:vocab:v1:"
SOURCE = re.compile(r"urn:alphamini:kb-v3:source:[0-9a-f]{64}\Z")


def _rows(result,source_graph):
    entries=[]
    for binding in result.get("results",{}).get("bindings",[]):
        field=lambda name:(binding.get(name) or {}).get("value")
        entries.append({
            "word":field("word"),"meaning_vi":field("meaning"),
            "ipa":field("ipa"),
            "source":{
                "graph":source_graph,"page":int(field("page")),
                "block":field("block")
            },
            "lexical_origin":field("origin"),
            "meaning_origin":field("meaningOrigin"),
            "verification_status":field("verification"),
            "lexical_complete":str(field("complete")).lower()=="true",
        })
        entry=entries[-1]
        if str(field("ipaRequired")).lower()=="false" or entry["lexical_origin"]=="not_required_proper_noun":
            entry["ipa_required"]=False
            entry["ipa"]=None
            entry["display_ipa_origin"]="not_required_proper_noun"
            entry["pronunciation_status"]="not_required_proper_noun"
        if entry["lexical_origin"]=="ai_draft_not_gold":
            entry["display_ipa_origin"]="ai_suggested_not_verified"
        if entry["meaning_origin"]=="ai_draft_not_gold":
            entry["display_meaning_origin"]="ai_suggested_not_verified"
        elif entry["meaning_origin"] in (
            "pdf_visual_model_transcription_not_human_approved",
            "source_crossbook_same_sense_not_human_approved",
            "pdf_glossary_visual_source_not_teacher_approved",
            "same_book_wordlist_visual_source_not_teacher_approved",
        ):
            entry["display_meaning_origin"]=entry["meaning_origin"]
        if (field("originalOcrHeadword") and
                field("headwordSourceStatus")=="SOURCE_PDF_BOOKMAP_VISUALLY_CHECKED"):
            entry["display_pdf_verified_split"]=True
            entry["display_merged_word"]=field("originalOcrHeadword")
        if (field("originalOcrHeadword") and
                field("headwordSourceStatus")==
                "PDF_PRINTED_GLOSSARY_OCR_SPELLING_REPAIRED_NOT_GOLD"):
            # Preserve the immutable original OCR term for joining into
            # source-scoped QA; the public headword remains PDF-corrected.
            entry["original_ocr_headword"]=field("originalOcrHeadword")
            entry["headword_source_status"]=field("headwordSourceStatus")
    return entries


def _query(*,source_graph:str,grade:int,volume:int,unit:int|None=None,
           word:str|None=None,client=None):
    if not SOURCE.fullmatch(source_graph):
        return []
    if not (1<=grade<=12 and 1<=volume<=2 and
            (unit is None or 1<=unit<=30)):
        return []
    if word is not None:
        word=" ".join(word.casefold().split())
        if not re.fullmatch(r"[a-z][a-z '-]{0,75}",word):
            return []
    constraints=(f"v:unit {unit} ;" if unit is not None else "")
    # Escaped using JSON to avoid injecting a quoted literal into SPARQL.
    import json
    word_condition=(
        f"FILTER(LCASE(STR(?word)) = {json.dumps(word,ensure_ascii=True)})"
        if word is not None else ""
    )
    query=f"""PREFIX v: <{VOC}>
SELECT ?word ?meaning ?ipa ?page ?block ?complete ?origin ?meaningOrigin ?originalOcrHeadword ?headwordSourceStatus ?ipaRequired ?verification WHERE {{
 GRAPH <{GRAPH}> {{
  ?entry a v:WordlistEntry ;
         v:word ?word ;
         v:grade {grade} ;
         v:volume {volume} ;
         {constraints}
         v:sourceGraph "{source_graph}" ;
         v:sourcePage ?page ;
         v:sourceBlockId ?block ;
         v:hasCompletePair ?complete ;
         v:ipaOrigin ?origin ;
         v:verificationStatus ?verification .
  OPTIONAL {{ ?entry v:meaningVi ?meaning }}
  OPTIONAL {{ ?entry v:ipa ?ipa }}
  OPTIONAL {{ ?entry v:meaningOrigin ?meaningOrigin }}
  OPTIONAL {{ ?entry v:originalOcrHeadword ?originalOcrHeadword }}
  OPTIONAL {{ ?entry v:headwordSourceStatus ?headwordSourceStatus }}
  OPTIONAL {{ ?entry v:ipaRequired ?ipaRequired }}
  {word_condition}
 }}
}} ORDER BY ?page ?block ?word LIMIT 1000"""
    result=(client or FusekiClient(timeout=15,max_attempts=1)).query(query)
    return _rows(result,source_graph)


def fetch_unit_words(profile:dict,*,client=None):
    try:
        grade,volume,unit=(int(profile[k]) for k in ("grade","volume","unit"))
    except (ValueError,TypeError,KeyError):
        return []
    return _query(source_graph=str(profile.get("source_graph") or ""),
                  grade=grade,volume=volume,unit=unit,client=client)


def fetch_word_entries(*,source_graph:str,grade:int,volume:int,
                       word:str,unit:int|None=None,client=None):
    """Exact text and book, optional exact Unit; no OCR or cross-grade fallback."""
    return _query(source_graph=source_graph,grade=grade,volume=volume,
                  unit=unit,word=word,client=client)
