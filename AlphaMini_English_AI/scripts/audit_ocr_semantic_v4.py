"""Audit every OCR-review and untyped block with source-page evidence.

This creates a lossless reviewer queue, not synthetic corrections.
Every row retains SHA, Grade, Book, PDF page, SourceBlock ID, raw text,
normalized text and OCR confidence/reasons. No PDF/Dataset/RDF edits.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import json
from pathlib import Path
import re

from src.ingestion.grade_collections import build_collections

REPORTS = Path("data/reports/ocr_semantic_audit_v4")
_HEADER = re.compile(
    r"^\s*(?:unit\s*(?:\d{1,2}|one|two|three)|review\s*\d*|"
    r"this\s*unit\s*includes|getting\s*started|looking\s*back|"
    r"a\s*closer\s*look|skills?\s*[12]?|"
    r"communication|language|grammar|vocabulary)\s*:?\s*$", re.I
)
_POS = re.compile(r"\b(?:n|v|adj|adv|prep|pron|conj)\.?\s*\)")
_CANDIDATE = re.compile(
    r"\b(?:read|write|speak|listen|grammar|vocabulary|"
    r"complete|match|fill|look\s*at|pronunciation|"
    r"choose|t[ậa]p|ng[ữu]\s*ph[áa]p)\b", re.I
)


def build_ocr_review_queue(*, datasets_root=Path("data/datasets"), 
                           output_root=REPORTS):
    output_root.mkdir(parents=True, exist_ok=True)
    queue = output_root / "source_block_review_queue.jsonl"
    stats: dict[str, dict] = {}
    all_reasons=Counter()
    top_counts=Counter()
    total=0
    with queue.open("w", encoding="utf8", newline="\n") as stream:
        for grade_group in build_collections(datasets_root=datasets_root)["collections"]:
            grade = grade_group["grade"]
            if grade < 6:
                continue
            for source in grade_group["children"]:
                volume=source["volume"]
                doc=json.loads((datasets_root/source["dataset_id"]/"dataset.json").read_text("utf8"))
                local=Counter()
                block_count=0
                seen=set()
                for page in doc["pages"]:
                    page_no=int(page["page_number"])
                    for block in page["blocks"]:
                        block_count+=1
                        block_id=block["block_id"]
                        assert block_id not in seen, (source["source_filename"],block_id)
                        seen.add(block_id)
                        text=str(block.get("normalized_text") or "")
                        ctype=str(block.get("content_type") or "")
                        if ctype not in {"needs_review","other"}:
                            continue
                        local[ctype]+=1
                        if ctype=="other" and not _CANDIDATE.search(text) and not _HEADER.fullmatch(text):
                            continue
                        quality=block.get("quality") or {}
                        confidence=quality.get("confidence")
                        try:
                            confidence=float(confidence)
                        except (TypeError,ValueError):
                            confidence=None
                        flags=[]
                        if confidence is None:flags.append("MISSING_OCR_CONFIDENCE")
                        elif confidence<0.60:flags.append("VERY_LOW_OCR_CONFIDENCE")
                        elif confidence<0.75:flags.append("LOW_OCR_CONFIDENCE")
                        if _HEADER.fullmatch(text):flags.append("POSSIBLE_SECTION_HEADING")
                        if _POS.search(text):flags.append("PRINTED_POS_CANDIDATE")
                        if ctype=="other":flags.append("UNRESOLVED_CONTENT_TYPE")
                        if ctype=="needs_review":flags.append("CLASSIFICATION_NEEDS_REVIEW")
                        reasons=quality.get("review_reasons") or []
                        if not isinstance(reasons,list):reasons=[str(reasons)]
                        flags.extend(map(str,reasons))
                        flags=list(dict.fromkeys(flags))
                        priority=("P0" if "POSSIBLE_SECTION_HEADING" in flags else
                                  "P1" if confidence is None or confidence<0.75 else
                                  "P2")
                        row={
                            "source_sha256":source["source_sha256"],
                            "dataset_id":source["dataset_id"],
                            "source_filename":source["source_filename"],
                            "grade":grade,"volume":volume,"pdf_page":page_no,
                            "source_block_id":block_id,
                            "content_type":ctype,
                            "raw_text":str(block.get("raw_text") or ""),
                            "normalized_text":text,
                            "ocr_confidence":confidence,
                            "review_reasons":flags,
                            "priority":priority,
                            "resolution_status":"AWAITING_EVIDENCE_REVIEW",
                            "proposed_correction":None,
                        }
                        stream.write(json.dumps(row,ensure_ascii=False)+"\n")
                        total+=1
                        top_counts[priority]+=1
                        all_reasons.update(flags)
                stats[f"G{grade:02d}-V{volume}"]={
                    "blocks":block_count,"needs_review":local["needs_review"],
                    "other":local["other"],"source_sha256":source["source_sha256"],
                    "source_filename":source["source_filename"],
                }
    report={
        "audit_type":"SOURCE_BLOCK_OCR_AND_CONTENT_TYPE_EVIDENCE_REVIEW",
        "classification":"NO_AUTOMATIC_SEMANTIC_CORRECTION",
        "source_books":len(stats),"total_queue_rows":total,
        "priority_counts":dict(top_counts),
        "reason_counts":dict(all_reasons),
        "all_grade_counts":stats,
        "needs_review_total":sum(x["needs_review"] for x in stats.values()),
        "other_total":sum(x["other"] for x in stats.values()),
        "unreviewed_rows":total,
        "auto_corrected_rows":0,
        "warning":"A non-empty OCR text block is not proof that the printed text was recognized accurately.",
        "review_queue_path":queue.as_posix(),
    }
    out=output_root/"summary.json"
    out.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(json.dumps({k:v for k,v in report.items() if k not in
        ("all_grade_counts","reason_counts")},ensure_ascii=False,indent=2))
    return report


if __name__=="__main__":
    build_ocr_review_queue()
