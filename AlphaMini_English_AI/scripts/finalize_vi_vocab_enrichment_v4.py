"""Recheck *all* local model vocabulary proposals against original Wordlists.

The 0.6B Ollama can generate fluent but wrong Vietnamese. This finalizer
explicitly rejects unchanged OCR (not a repair), bad cross-unit/batch guesses,
and source-unsupported English->Vietnamese translations.

Only OCR-near-match changes and cross-book Wordlist-supported suggestions can
appear with an explicit NON-GOLD label in QA. All attempted samples remain in
the machine journal and audit report for human review.
"""
from __future__ import annotations

from collections import defaultdict,Counter
from difflib import SequenceMatcher
import json
import hashlib
import re
from pathlib import Path
import re

from scripts.batch_ocr_vi_enrichment_v4 import (
    ROOT,INVENTORY,JOURNAL,BASE,REPORT,load_results,write_atomic,_report
)
from src.question_answering.source_glossary_v3 import glossary_rows_for_term, normalize_headword
from src.question_answering.unit_language_validation_v1 import (
    fold_vi, accepted_word_meaning, accepted_ai_word_meaning
)


def _normal(text: str) -> str:
    text=re.sub(r"\s*\(\s*\d+\s*\)", "",str(text or ""))
    return re.sub(r"\s+"," ",fold_vi(text)).strip(" .,;-/")


def _wordlist_index() -> dict[str,list[dict]]:
    registry=json.loads((ROOT/"data/collections/official_sources.json").read_text("utf8"))["sources"]
    words=defaultdict(list)
    for book in registry:
        sha=book["source_sha256"]
        path=ROOT/"data/datasets"/("ds-"+sha[:16])/"dataset.json"
        data=json.loads(path.read_text("utf8"))
        if data.get("source_sha256")!=sha:raise ValueError("dataset SHA mismatch")
        for row in glossary_rows_for_term(data,None,grade=book["grade"],volume=book["volume"]):
            key=normalize_headword(row.word)
            if not key or not row.meaning_ocr:continue
            block=next((v for kind,v,_ in row.parts if kind=="headword"),None)
            if block is None:continue
            words[key].append({
                "source_sha256":sha,"wordlist_page":row.page,
                "wordlist_block":block,"raw_meaning_ocr":row.meaning_ocr,
            })
    return words


def source_image_model_checks(items: dict) -> dict:
    # Machine visual transcriptions, never independent human Gold.
    path=BASE/"pdf_visual_model_transcriptions_v4.json"
    if not path.is_file():return {}
    ledger=json.loads(path.read_text("utf8"))
    if (ledger.get("status")!="MODEL_VISUAL_SOURCE_TRANSCRIPTION_NOT_INDEPENDENT_GOLD"
            or ledger.get("gold_approved") is not False):
        return {}
    accepted={}
    for check in ledger.get("items",[]):
        if not isinstance(check,dict) or check.get("human_independent_gold") is not False:
            continue
        original=items.get(check.get("request_id"))
        if not original:continue
        if (check.get("source_sha256")!=original["source_sha256"]
                or check.get("source_block")!=original["wordlist_block"]
                or check.get("source_page")!=original["wordlist_page"]
                or check.get("source_headword")!=original["word"]
                or check.get("raw_ocr_meaning")!=original["raw_meaning_ocr"]):
            continue
        image_path=ROOT/str(check.get("evidence_image") or "")
        if not image_path.is_file():continue
        actual=hashlib.sha256(image_path.read_bytes()).hexdigest()
        if actual!=check.get("evidence_image_sha256"):continue
        translation=str(check.get("visual_transcription_vi") or "").strip()
        if (not 2 <= len(translation) <= 100 or
                not re.fullmatch(r"[A-Za-zÀ-ỹđĐ ,;()/.-]+",translation)):
            continue
        accepted[original["request_id"]]=check
    return accepted


def finalize_one(item:dict,model:dict,reference:dict, *, duplicate=False)->dict:
    row=dict(model)
    kind=item["kind"]
    proposal=str(row.get("model_draft") or "").strip()
    row["human_gold"]=False
    row["independent_review_status"]="PENDING_INDEPENDENT_REVIEW"
    row["reference_candidates"]=reference[:6]
    row["decision_before_finalizer"]=row.get("decision")
    row["meaning_vi"]=""
    row["confidence"]=0.
    if duplicate:
        row["decision"]="REVIEW_DUPLICATE_MODEL_BATCH"
        row["reason"]="same_model_answer_for_many_unrelated_items"
        return row
    if kind=="ocr":
        raw=item["raw_meaning_ocr"]
        if not accepted_word_meaning(raw,proposal):
            row["decision"]="REVIEW_REQUIRED_OCR_DRIFT"
            row["reason"]="model_changed_or_did_not_repair_printed_ocr"
            return row
        if proposal==raw:
            row["decision"]="UNCHANGED_OCR_NOT_RESTORED"
            row["reason"]="model_echoed_original_ocr"
            return row
        original_fold,new_fold=_normal(raw),_normal(proposal)
        score=SequenceMatcher(None,original_fold,new_fold).ratio()
        if original_fold==new_fold:
            row["decision"]="AUTO_CANDIDATE_ACCENT_RESTORATION"
            row["confidence"]=.9
        elif len(original_fold)>=6 and score>=.92:
            row["decision"]="AUTO_CANDIDATE_MINOR_OCR_FIX"
            row["confidence"]=.77
        else:
            row["decision"]="REVIEW_REQUIRED_OCR_DRIFT"
            row["reason"]="edit_too_large_for_automatic_acceptance"
            return row
        row["meaning_vi"]=proposal
        row["reason"]="same_printed_wordlist_text_small_orthographic_change"
        return row

    if not accepted_ai_word_meaning(item["word"],proposal):
        row["decision"]="REVIEW_REQUIRED_AI_TRANSLATION_UNSAFE"
        row["reason"]="not_valid_vietnamese_meaning"
        return row
    # The source book has NO printed Wordlist meaning for this Unit word.
    # Another original book can provide independent lexical EVIDENCE, but
    # multiple senses are common: require the model meaning to agree with at
    # least one physical cross-book Wordlist, never hallucinated confidence.
    matching=[r for r in reference if
              r["source_sha256"]!=item["source_sha256"] and
              (bool(_normal(r["raw_meaning_ocr"]))
               and SequenceMatcher(None,_normal(r["raw_meaning_ocr"]),_normal(proposal)).ratio()>=.92)]
    if matching:
        row["decision"]="CROSSBOOK_WORDLIST_SUPPORTED_AI_DRAFT"
        row["meaning_vi"]=proposal
        row["confidence"]=.68
        row["crossbook_evidence"]=matching[:3]
        row["reason"]="another_physical_global_success_pdf_has_similar_wordlist_gloss"
    else:
        row["decision"]="REVIEW_REQUIRED_MODEL_ONLY_TRANSLATION"
        row["reason"]="no_confirming_printed_wordlist_reference"
    return row


def finalize()->dict:
    inventory=json.loads(INVENTORY.read_text("utf8"))
    existing=load_results()
    index=_wordlist_index()
    final={}
    items={r["request_id"]:r for r in inventory["items"]}
    visual=source_image_model_checks(items)
    # Check suspicious generic-output repetition inside each original model batch.
    # Group by local JSON journal time sequence (not by source book) and enforce
    # independent Wordlist matching before promotion in any event.
    ids=list(items)
    same_response={}
    for i in range(0,len(ids),7):
        batch=[existing[x] for x in ids[i:i+7] if x in existing]
        counts=Counter(_normal(r.get("model_draft") or "") for r in batch
                       if r.get("model_draft"))
        for r in batch:
            same_response[r["request_id"]]=counts[_normal(r.get("model_draft"))]>=4 and bool(r.get("model_draft"))
    for rid,item in items.items():
        result=existing.get(rid)
        if not result:continue
        checked=visual.get(rid)
        if checked:
            corrected=checked["visual_transcription_vi"]
            # Keep original model mistake in model_draft; separate evidence.
            final[rid]={**result,
                "decision":"AI_VISUAL_PDF_WORDLIST_CHECKED_NOT_GOLD",
                "decision_before_finalizer":result.get("decision"),
                "meaning_vi":corrected,
                "confidence":.93,
                "confidence_is_not_probability":True,
                "reference_candidates":index.get(normalize_headword(item["word"]),[])[:6],
                "pdf_visual_evidence":checked["evidence_image"],
                "pdf_visual_sha256":checked["evidence_image_sha256"],
                "reason":"source_page_image_checked_by_model_not_human_gold",
                "review_status":"PENDING_INDEPENDENT_HUMAN_REVIEW",
                "human_gold":False}
        else:
            final[rid]=finalize_one(
                item,result,index.get(normalize_headword(item["word"]),[]),
                duplicate=same_response.get(rid,False),
            )
    result_path=BASE/"finalized_results.json"
    write_atomic(result_path,{"schema_version":4,
        "status":"SOURCE_CROSSCHECKED_MACHINE_DRAFTS_NEVER_GOLD",
        "results":list(final.values())})
    summary=_report(inventory,final)
    summary["stage"]="finalized_after_wordlist_similarity_and_crossbook_checks"
    summary["model_output_not_gold"]=True
    summary["eligible_for_QA_shadow"]=sum(
        row["decision"] in {"AI_VISUAL_PDF_WORDLIST_CHECKED_NOT_GOLD",
            "CROSSBOOK_WORDLIST_SUPPORTED_AI_DRAFT"}
        for row in final.values())
    summary["no_change_ocr"]=sum(row["decision"]=="UNCHANGED_OCR_NOT_RESTORED"
                                 for row in final.values())
    summary["model_only_translation_not_accepted"]=sum(
        row["decision"]=="REVIEW_REQUIRED_MODEL_ONLY_TRANSLATION"
        for row in final.values())
    write_atomic(REPORT,summary)
    print("FINALIZED",summary["attempted_requests"],"/",summary["unique_requests"],
          "DECISIONS",summary["decision_counts"],
          "ELIGIBLE_QA",summary["eligible_for_QA_shadow"],flush=True)
    return summary


if __name__=="__main__":
    finalize()
