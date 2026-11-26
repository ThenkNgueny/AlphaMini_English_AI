"""Convert context-reviewed GPT-6 lexical candidates into source-pinned QA shadow.

This is model-based Vietnamese enrichment, NOT a printed Wordlist correction,
not human Gold and not RDF/Canonical. Each accepted candidate has an English
word and an exact FULL example sentence in a live Unit profile, with source SHA,
Dataset SHA, Unit content fingerprint and SourceBlock. No hardcoded Unit rules.
"""
from __future__ import annotations
from collections import defaultdict,Counter
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import re

from scripts.qa_ollama_source_concordance_v5 import ROOT,PDF_GRAPH
from scripts.repair_ocr_missing_glosses_v6 import source_data
from src.question_answering.unit_student_presentation_v5 import meaningful_gloss
from src.question_answering.source_glossary_v3 import normalize_headword

CFG=ROOT/"data/working/qa_contextual_source_candidates_v7.json"
BATCH=ROOT/"data/working/qa_llm_ocr_proposals_v6/batch-04-missing.json"
INV=ROOT/"data/working/vi_vocab_enrichment_v4/inventory.json"
PENDING=ROOT/"data/reports/qa/qa_ocr_missing_review_queue_v6.json"
OUTPUT=ROOT/"data/working/qa_contextual_english_vi_shadow_v7.json"


def _context_digest(value):
    return hashlib.sha256(value.encode("utf8")).hexdigest()


def build():
    rules=json.loads(CFG.read_text("utf8"))
    if (rules.get("schema_version")!=7 or
        rules.get("status")!="GPT6_CONTEXTUAL_TRANSLATION_CANDIDATE_NOT_GOLD" or
        rules.get("independent_human_gold") is not False):
        raise ValueError("Model candidate provenance invalid")
    safe={normalize_headword(w) for w in rules["safe_headwords"]}
    proposals={normalize_headword(x["english"]):x["vi"] for
               x in json.loads(BATCH.read_text("utf8"))["entries"]}
    for extra in rules.get("extra_lexical_candidates") or []:
        proposals[normalize_headword(extra["english"])]=extra["vi"]
        safe.add(normalize_headword(extra["english"]))
    overrides={(normalize_headword(r["word"]),r["context"]):r["meaning_vi"]
               for r in rules["context_overrides"]}
    inventory={r["request_id"]:r for r in
               json.loads(INV.read_text("utf8"))["items"]}
    pending=json.loads(PENDING.read_text("utf8"))["pending"]
    bybook,_,count=source_data()
    profiles={}
    for file in (ROOT/"data/working/unit_profiles_v1").glob("*/unit-*.json"):
        obj=json.loads(file.read_text("utf8"))
        profiles[(obj["grade"],obj["volume"],obj["unit"])]=obj
    accepted=[];denied=[];stats=Counter()
    for pending_row in pending:
        if pending_row.get("kind")!="missing":continue
        item=inventory[pending_row["request_id"]]
        key=normalize_headword(item["word"])
        context=str(item.get("context_sentence") or "").strip()
        override=overrides.get((key,context))
        proposal=override if override else (proposals.get(key) if key in safe else None)
        reason=""
        if not proposal:
            reason="not_model_context_approved"
        elif not context:
            reason="no_original_unit_sentence"
        elif not meaningful_gloss(proposal):
            reason="bad_vietnamese_model_suggestion"
        else:
            source=bybook.get(item["source_sha256"])
            block=(source or {}).get("blocks",{}).get(
                (item["source_page"],item["source_block"]),""
            )
            profile=profiles.get((item["grade"],item["volume"],item["unit"]))
            examples=[ex for ex in (profile or {}).get("language_examples") or []
                      if ex.get("text")==context and ex.get("evidence")]
            matched=bool(
                re.search(r"(?<![a-z])"+re.escape(key)+r"(?![a-z])",
                          block.casefold())
                and re.search(r"(?<![a-z])"+re.escape(key)+r"(?![a-z])",
                              context.casefold())
            )
            if (not source or profile is None or
                    profile.get("source_graph")!=item["source_graph"] or
                    profile.get("content_sha256")!=item["unit_content_sha256"] or
                    not examples or not matched):
                reason="unit_source_or_context_not_current"
        if reason:
            denied.append({"request_id":item["request_id"],"word":item["word"],
                           "reason":reason})
            stats[reason]+=1
            continue
        accepted.append({
            "request_id":item["request_id"],
            "word":item["word"],"meaning_vi":proposal,
            "source_sha256":item["source_sha256"],
            "source_graph":item["source_graph"],
            "source_page":item["source_page"],
            "source_block":item["source_block"],
            "source_dataset_sha256":bybook[item["source_sha256"]]["dataset_sha256"],
            "grade":item["grade"],"volume":item["volume"],"unit":item["unit"],
            "unit_content_sha256":item["unit_content_sha256"],
            "context_sentence":context,
            "context_sentence_sha256":_context_digest(context),
            "occurrences":item["occurrences"],
            "origin":"GPT6_CONTEXTUAL_VI_MEANING_NOT_PRINTED_WORDLIST",
            "model_only":True,"independent_human_gold":False,
        })
    return {"schema_version":7,
        "status":"GPT6_CONTEXTUAL_SOURCE_ANCHORED_SHADOW_NOT_HUMAN_GOLD",
        "created_utc":datetime.now(timezone.utc).isoformat(),
        "official_source_books_verified":count,
        "input_unresolved_missing":sum(p.get("kind")=="missing" for p in pending),
        "accepted_count":len(accepted),"still_unresolved":len(denied),
        "rejected_reasons":dict(stats),
        "human_gold":False,"production_modified":False,
        "items":accepted,"rejected":denied}


def main():
    report=build()
    from tempfile import NamedTemporaryFile
    OUTPUT.parent.mkdir(parents=True,exist_ok=True)
    with NamedTemporaryFile("w",encoding="utf8",delete=False,dir=OUTPUT.parent,suffix=".tmp") as f:
        json.dump(report,f,ensure_ascii=False,indent=2)
        temp=Path(f.name)
    temp.replace(OUTPUT)
    print("CONTEXTUAL_GPT6_PROPOSALS",report["accepted_count"],"ACCEPTED",report["still_unresolved"],"PENDING")
    print("REJECTIONS",report["rejected_reasons"])
    print("OUT",OUTPUT)


if __name__=="__main__":
    main()
