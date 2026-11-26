"""Build a *supplemental* QA glossary from source-correlated LLM suggestions.

This is not production Data Promotion. It never edits original PDF,
Canonical/Dataset, Fuseki, RAG index or human Gold. Each accepted candidate
must be a sensible LLM-supplied Vietnamese gloss corroborated by the same
headword and approximately the same printed OCR gloss from TWO independent
official original source PDFs (all SHA verified).
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime,timezone
from difflib import SequenceMatcher
import json
from pathlib import Path
import re
import unicodedata

from scripts.qa_ollama_source_concordance_v5 import ROOT,sha_file,PDF_GRAPH
from src.question_answering.source_glossary_v3 import glossary_rows_for_term,normalize_headword
from src.question_answering.unit_language_validation_v1 import fold_vi
from src.question_answering.unit_student_presentation_v5 import meaningful_gloss

CANDIDATES=ROOT/"data/working/qa_lexical_language_candidates_v5.json"
OUTPUT=ROOT/"data/working/qa_llm_source_correlated_v5.json"
MANIFEST=ROOT/"data/collections/official_sources.json"


def _strip_number_and_punctuation(value:str)->str:
    value=unicodedata.normalize("NFC",str(value or ""))
    value=re.sub(r"\s*\(\d{1,2}\)\s*$","",value)
    return value.strip(" ,;.")


def source_index():
    registry=json.loads(MANIFEST.read_text("utf8"))["sources"]
    index=defaultdict(list)
    for source in registry:
        sha=source["source_sha256"]
        dataset=ROOT/"data/datasets"/("ds-"+sha[:16])/"dataset.json"
        pdf=ROOT/"data/canonical"/("s-"+sha[:32])/"sources/original.pdf"
        if not pdf.is_file() or sha_file(pdf)!=sha:
            raise ValueError("Official PDF missing/mutated:"+sha[:16])
        if not dataset.is_file():
            raise ValueError("Official Dataset missing:"+sha[:16])
        data=json.loads(dataset.read_text("utf8"))
        if data.get("source_sha256")!=sha:
            raise ValueError("Official Dataset SHA mismatch:"+sha[:16])
        ds_hash=sha_file(dataset)
        for row in glossary_rows_for_term(data,None,grade=int(source["grade"]),volume=int(source["volume"])):
            word=normalize_headword(row.word)
            raw=_strip_number_and_punctuation(row.meaning_ocr)
            if not word or not raw:continue
            block=next((b for kind,b,_ in row.parts if kind=="headword"),None)
            if not block:continue
            index[word].append({
                "source_sha256":sha,"dataset_sha256":ds_hash,
                "source_graph":PDF_GRAPH+sha,
                "wordlist_page":int(row.page),"wordlist_block":block,
                "raw_wordlist_meaning":str(row.meaning_ocr),
                "headword":str(row.word),
                "raw_clean":raw,
            })
    return index,len(registry)


def make_overlay() -> dict:
    data=json.loads(CANDIDATES.read_text("utf8"))
    if data.get("review_mode")!="LLM_ASSISTED_LANGUAGE_CORRECTION_NOT_HUMAN_GOLD" or data.get("independent_human_gold") is not False:
        raise ValueError("Candidate ledger type mismatch")
    index,num_books=source_index()
    accepted=[];rejected=[]
    seen=set()
    for candidate in data.get("entries",[]):
        word=normalize_headword(str(candidate.get("word") or ""))
        proposal=meaningful_gloss(candidate.get("meaning_vi"))
        if not word or word in seen:
            rejected.append({"word":word,"reason":"duplicate_or_missing_word"})
            continue
        seen.add(word)
        if (not proposal or candidate.get("independent_human_gold") is not False
                or candidate.get("reviewed_by_model")!="GPT-6"):
            rejected.append({"word":word,"reason":"invalid_model_candidate"})
            continue
        groups=defaultdict(list)
        for row in index.get(word,[]):
            groups[unicodedata.normalize("NFC",row["raw_clean"]).casefold()].append(row)
        viable=[]
        for raw,refs in groups.items():
            independent={row["source_sha256"] for row in refs}
            if len(independent)<2:continue
            similarity=SequenceMatcher(None,fold_vi(raw),fold_vi(proposal)).ratio()
            # Substantial OCR semantic changes must NOT be accepted as exact
            # textbook meaning. They stay in the independent review queue.
            if similarity<.70:continue
            viable.append((raw,refs,similarity))
        # One source spelling only; two independent books show the same
        # physical OCR gloss. Conflicting multi-book senses are excluded.
        if len(viable)!=1:
            rejected.append({"word":word,"reason":"not_two_matching_wordlist_sources_or_ambiguous"})
            continue
        raw,refs,ratio=viable[0]
        evidence=sorted(refs,key=lambda row:(row["source_sha256"],row["wordlist_page"]))
        accepted.append({
            "word":word,"meaning_vi":proposal,
            "printed_ocr_concordance":raw,
            "wordlist_source_count":len({x["source_sha256"] for x in evidence}),
            "ocr_similarity":round(ratio,4),
            "source_evidence":evidence,
            "model_reviewed":True,"human_gold":False,
            "approval_status":"LLM_SOURCE_CORROBORATED_NOT_INDEPENDENT_HUMAN_GOLD",
        })
    return {
        "schema_version":5,
        "status":"LLM_SOURCE_CORROBORATED_NONPRODUCTION_QA_LEXICON",
        "created_utc":datetime.now(timezone.utc).isoformat(),
        "official_original_pdfs_sha_verified":num_books,
        "language_model":"GPT-6",
        "ollama_batch_v4_used_only_as_diagnostic_not_approved":True,
        "human_gold":False,
        "accepted":accepted,"rejected":rejected,
        "accepted_count":len(accepted),"rejected_count":len(rejected),
        "no_source_pdf_canonical_dataset_fuseki_or_gold_modification":True,
    }


if __name__=="__main__":
    out=make_overlay()
    OUTPUT.parent.mkdir(parents=True,exist_ok=True)
    from tempfile import NamedTemporaryFile
    with NamedTemporaryFile("w",encoding="utf8",delete=False,dir=OUTPUT.parent,suffix=".tmp") as f:
        json.dump(out,f,ensure_ascii=False,indent=2)
        pending=Path(f.name)
    pending.replace(OUTPUT)
    print("QA_LEXICAL_MODEL_SOURCE_CONCORDANCE",out["accepted_count"],"ACCEPTED",out["rejected_count"],"REJECTED")
    print("REJECTED",[(x["word"],x["reason"]) for x in out["rejected"]])
    print("FILE",OUTPUT)
