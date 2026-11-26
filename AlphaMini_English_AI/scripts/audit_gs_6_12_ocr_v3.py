"""Non-destructive OCR audit of grades 6–12: EVERY suspect text block has a PDF anchor.

Preserves all original Dataset JSON, SourceBlocks and Fuseki RDF. Does not
silently rewrite uncertain OCR or claim that a low-confidence scan is right.
"""
from __future__ import annotations
from collections import Counter, defaultdict
import json
from pathlib import Path
from src.ingestion.grade_collections import build_collections
from src.kb.identity_keys_v3 import validate_disk_dataset

OUT=Path("data/reports/gs_6_12_ocr_audit")
CRITICAL={"heading","grammar","vocabulary","sentence_pattern","example_sentence","instruction"}


def audit():
    OUT.mkdir(parents=True,exist_ok=True)
    summary={"status":"AUTOMATED_OCR_TRIAGE_COMPLETE_MANUAL_REVIEW_PENDING",
             "books":[],"total_pages":0,"total_blocks":0,
             "review_type_blocks":0,"quality_flagged_blocks":0,
             "manual_review_candidates":0,"other_content_blocks":0,
             "with_missing_text":0,"needs_teacher_or_ocr_specialist_approval":True}
    manifest=OUT/"all_review_candidates.jsonl"
    temp=manifest.with_suffix(".pending")
    with temp.open("w",encoding="utf8") as file:
        for entry in build_collections()["collections"]:
            grade=entry["grade"]
            if grade < 6:continue
            for child in entry["children"]:
                sha=child["source_sha256"]
                source=Path("data/datasets")/child["dataset_id"]
                key=validate_disk_dataset(source)
                if not key.complete or key.sha256!=sha:
                    raise ValueError("Dataset keys incomplete before OCR review")
                d=json.loads((source/"dataset.json").read_text(encoding="utf8"))
                counts=Counter()
                reasons=Counter()
                pages_with_review=set()
                for page in d["pages"]:
                    pn=int(page["page_number"])
                    for block in page["blocks"]:
                        counts["all_blocks"]+=1
                        text=str(block.get("normalized_text") or "").strip()
                        kind=str(block.get("content_type") or "")
                        quality=block.get("quality") or {}
                        confidence=float(quality.get("confidence",block.get("confidence",0)) or 0)
                        by_type=kind=="needs_review"
                        by_quality=bool(quality.get("needs_review")) or confidence<0.85
                        counts["empty_text"]+=int(not text)
                        counts["needs_review_type"]+=int(by_type)
                        counts["quality_flagged"]+=int(by_quality)
                        counts["other"]+=int(kind=="other")
                        reasons.update(quality.get("review_reasons") or [])
                        if not by_type and not by_quality:
                            continue
                        counts["candidate_blocks"]+=1
                        pages_with_review.add(pn)
                        priority=(
                            "critical" if kind in CRITICAL and confidence<0.8
                            else "high" if confidence<0.72 or kind in CRITICAL
                            else "standard"
                        )
                        row={
                            "status":"NEEDS_HUMAN_VERIFICATION",
                            "source_filename":d["source_filename"],
                            "grade":grade,"volume":child["volume"],
                            "source_sha256":sha,
                            "page_number":pn,
                            "block_id":block["block_id"],
                            "normalized_text":text,
                            "content_type":kind,
                            "confidence":round(confidence,5),
                            "ocr_reasons":quality.get("review_reasons") or [],
                            "bbox":block.get("bbox") or (block.get("layout") or {}).get("bbox"),
                            "priority":priority,
                            "decision":None,
                            "verified_text":None,
                            "require_source_pdf_page_check":True,
                        }
                        file.write(json.dumps(row,ensure_ascii=False)+"\n")
                total_pages=len(d["pages"])
                if len(key.seen_pages)!=total_pages:raise ValueError("OCR page missing")
                b={
                    "grade":grade,"volume":child["volume"],
                    "source_filename":d["source_filename"],
                    "source_sha256":sha,
                    "pages":total_pages,
                    "blocks":counts["all_blocks"],
                    "review_type_blocks":counts["needs_review_type"],
                    "quality_flagged_blocks":counts["quality_flagged"],
                    "review_candidates":counts["candidate_blocks"],
                    "other_content_blocks":counts["other"],
                    "empty_text":counts["empty_text"],
                    "pages_with_review":len(pages_with_review),
                    "reasons":dict(reasons),
                    "manual_review_complete":False,
                }
                summary["books"].append(b)
                summary["total_pages"]+=total_pages
                summary["total_blocks"]+=counts["all_blocks"]
                summary["review_type_blocks"]+=counts["needs_review_type"]
                summary["quality_flagged_blocks"]+=counts["quality_flagged"]
                summary["manual_review_candidates"]+=counts["candidate_blocks"]
                summary["other_content_blocks"]+=counts["other"]
                summary["with_missing_text"]+=counts["empty_text"]
                print("OCR_AUDIT",grade,child["volume"],"PAGES",total_pages,
                      "BLOCKS",counts["all_blocks"],
                      "CANDIDATES",counts["candidate_blocks"],
                      "TEXT_EMPTY",counts["empty_text"],flush=True)
    temp.replace(manifest)
    if summary["total_pages"]!=994 or summary["with_missing_text"]:
        raise ValueError("Unexpected missing OCR text or PDF page count")
    summary["review_queue_path"]=str(manifest)
    output=OUT/"summary.json"
    tmp=output.with_suffix(".pending")
    tmp.write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    tmp.replace(output)
    print("OCR_AUDIT_SUMMARY",json.dumps({k:v for k,v in summary.items() if k!="books"},ensure_ascii=False),flush=True)
    return summary


if __name__=="__main__":
    audit()
