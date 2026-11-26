"""Audit-ready CSV and summary after full Vietnamese OCR/missing-meaning batch."""
from __future__ import annotations

from collections import Counter,defaultdict
from datetime import datetime,timezone
import csv
import json
from pathlib import Path

from scripts.batch_ocr_vi_enrichment_v4 import ROOT,BASE,REPORT,INVENTORY,write_atomic

OUTPUT=ROOT/"data/reports/qa/vi_vocab_774_review_v4.csv"
MASTER=ROOT/"data/reports/qa/vi_vocab_774_qa_audit_v4.json"


def report()->dict:
    inventory=json.loads(INVENTORY.read_text("utf8"))
    final_data=json.loads((BASE/"finalized_results.json").read_text("utf8"))
    results={r["request_id"]:r for r in final_data["results"]}
    summary=json.loads(REPORT.read_text("utf8"))
    assert inventory["eligible_occurrences"]==774
    assert len(results)==inventory["deduplicated_requests"]==767
    by_grade=defaultdict(Counter)
    all_rows=[]
    for source in inventory["items"]:
        result=results[source["request_id"]]
        for occurrence in source["occurrences"]:
            grade=occurrence["grade"]
            by_grade[str(grade)][source["kind"]]+=1
            by_grade[str(grade)][result["decision"]]+=1
            all_rows.append({
                "grade":grade,"volume":occurrence["volume"],"unit":occurrence["unit"],
                "unit_title":source["unit_title"],"kind":source["kind"],
                "word_en":source["word"],
                "original_pdf_sha256":source["source_sha256"],
                "original_pdf_path":str(ROOT/"data/canonical"/("s-"+source["source_sha256"][:32])/"sources/original.pdf"),
                "unit_source_page":occurrence["source_page"],
                "unit_source_block":occurrence["source_block"],
                "wordlist_page":source.get("wordlist_page") or "",
                "wordlist_block":source.get("wordlist_block") or "",
                "printed_ocr_vi":source.get("raw_meaning_ocr") or "",
                "context_sentence":source.get("context_sentence") or "",
                "model":result.get("model") or "",
                "model_draft_vi":result.get("model_draft") or "",
                "machine_output_decision":result["decision"],
                "published_shadow_meaning_vi":result.get("meaning_vi") or "",
                "confidence_heuristic":result.get("confidence") or 0,
                "risk_reason":result.get("reason") or "",
                "pdf_visual_evidence":result.get("pdf_visual_evidence") or "",
                "pdf_visual_sha256":result.get("pdf_visual_sha256") or "",
                "human_gold":False,
                "review_status":"PENDING_INDEPENDENT_HUMAN_REVIEW",
                "reviewer":"","review_approved":"","reviewed_meaning_vi":"",
                "review_note":"",
            })
    assert len(all_rows)==774
    OUTPUT.parent.mkdir(parents=True,exist_ok=True)
    with OUTPUT.open("w",encoding="utf-8-sig",newline="") as stream:
        writer=csv.DictWriter(stream,fieldnames=list(all_rows[0]))
        writer.writeheader()
        writer.writerows(all_rows)
    report={
        "schema_version":4,"status":"774_BATCH_ATTEMPTED_ALL_SOURCES_PRESENT_GOLD_NOT_APPROVED",
        "created_at_utc":datetime.now(timezone.utc).isoformat(),
        "source_books":summary["original_pdfs_sha_verified"],
        "profiles":summary["profiles"],
        "total_occurrences":summary["eligible_occurrences"],
        "by_kind":summary["eligible_by_kind"],
        "unique_model_requests":summary["unique_requests"],
        "unique_attempted":summary["attempted_requests"],
        "unprocessed":summary["remaining_requests"],
        "source_block_excluded":summary["source_excluded"],
        "machine_quality_decisions":summary["decision_counts"],
        "human_approved":0,
        "machine_pdf_visual_checked":summary["decision_counts"].get(
            "AI_VISUAL_PDF_WORDLIST_CHECKED_NOT_GOLD",0),
        "shadow_lexical_entries":summary.get("shadow_exported_unique",0),
        "shadow_books":summary.get("shadow_books",0),
        "unreviewed_model_only_drafts":summary["decision_counts"].get(
            "REVIEW_REQUIRED_MODEL_ONLY_TRANSLATION",0),
        "machine_echoed_raw_ocr":summary["decision_counts"].get(
            "UNCHANGED_OCR_NOT_RESTORED",0),
        "by_grade":{k:dict(v) for k,v in sorted(by_grade.items(),key=lambda x:int(x[0]))},
        "files":{
            "inventory":str(INVENTORY.relative_to(ROOT)),
            "model_journal":str((BASE/"model_results.jsonl").relative_to(ROOT)),
            "finalized":str((BASE/"finalized_results.json").relative_to(ROOT)),
            "source_image_ledger":str((BASE/"pdf_visual_model_transcriptions_v4.json").relative_to(ROOT)),
            "shadow_books":str((BASE/"books").relative_to(ROOT)),
            "review_csv":str(OUTPUT.relative_to(ROOT))
        },
        "source_pdfs_canonical_datasets_fuseki_unchanged":True,
        "AI_not_gold":True,
        "human_review_still_required":True,
        "accuracy_not_estimated":True,
    }
    write_atomic(MASTER,report)
    print("REVIEW_774",OUTPUT,"SUMMARY",MASTER)
    print("DECISIONS",report["machine_quality_decisions"])
    print("PER_GRADE",report["by_grade"])
    return report


if __name__=="__main__":
    report()
