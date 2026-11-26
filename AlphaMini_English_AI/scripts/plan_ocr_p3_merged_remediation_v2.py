"""P3: merge OCR-quality and semantic warning queues without double counting.

Generates a deterministic triage backlog for 25,487 unique SHA/page/block IDs
with bounded batch sizes, Gold/P4 priority, PDF traceability and approval scope.
This NEVER self-approves low-confidence OCR or changes live source data.
"""
from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from scripts.execute_ocr_gold_audit_v3 import ROOT,OUTPUT,load,atomic_json,sha_file
from scripts.apply_user_approved_ocr_p0_v2 import OUT,USER_AUTH

RESULT=OUTPUT/"p3_merged_25487_priority.csv"
REPORT=OUTPUT/"p3_remediation_batches_v2.json"
COLUMNS=(
    "priority","grade","volume","source_sha256","page","block_id",
    "original_dataset_text","content_needs_review","ocr_quality_needs_review",
    "warning_scope","semantic_reasons","ocr_quality_reasons","ocr_confidence",
    "in_gold_evidence","in_p4_independent_sample","chat_approved_machine_proposal",
    "source_pdf_path","root_cause_class","review_requirement",
    "batch_id","decision","independent_pdf_reviewer","review_note",
)

def csv_rows(path):
    with path.open("r",newline="",encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream))

def key(row):
    return (row["source_sha256"],int(row["page"]),row["block_id"])

def build(*,batch_size=100):
    if batch_size<1 or batch_size>250:
        raise ValueError("BATCH_SIZE_NOT_SUPPORTED")
    official=load(ROOT/"data/collections/official_sources.json")["sources"]
    official_shas={x["source_sha256"]:x for x in official}
    if len(official_shas)!=16:
        raise ValueError("OFFICIAL_INVENTORY_CHANGED")
    p2=csv_rows(OUTPUT/"p2_gold_95_review.csv")
    p4=csv_rows(OUTPUT/"p4_stratified_ground_truth.csv")
    gold_keys={key(r) for r in p2}
    sampled_keys={key(r) for r in p4}
    content=csv_rows(OUTPUT/"p3_ocr_7562_triage.csv")
    quality=csv_rows(OUTPUT/"p3_ocr_quality_20724_triage.csv")
    if (len(content),len(quality),len(gold_keys),len(sampled_keys))!=(7562,20724,95,192):
        raise ValueError("INPUT_REVIEW_QUEUE_COUNTS_CHANGED")
    entries={}
    for kind,rows in (("content",content),("quality",quality)):
        for r in rows:
            k=key(r)
            if k[0] not in official_shas or not 1<=int(k[1])<=9999:
                raise ValueError("UNREGISTERED_SOURCE_OR_PAGE")
            if k not in entries:
                entries[k]={
                    "grade":int(r["grade"]),"volume":int(r["volume"]),
                    "source_sha256":k[0],"page":k[1],"block_id":k[2],
                    "original_dataset_text":r["normalized_text"],
                    "content_needs_review":False,"ocr_quality_needs_review":False,
                    "semantic_reasons":"","ocr_quality_reasons":"",
                    "ocr_confidence":r.get("ocr_confidence") or "",
                }
            value=entries[k]
            if value["original_dataset_text"]!=r["normalized_text"]:
                raise ValueError("INCONSISTENT_OCR_BETWEEN_QUEUES")
            value[kind+"_needs_review" if kind=="content" else "ocr_quality_needs_review"]=True
            if kind=="content":
                value["semantic_reasons"]=r.get("review_reasons") or ""
            else:
                value["ocr_quality_reasons"]=r.get("ocr_quality_reasons") or ""
            if r.get("ocr_confidence"):
                value["ocr_confidence"]=r["ocr_confidence"]
    expected_overlap=sum(1 for r in entries.values()
                         if r["content_needs_review"] and r["ocr_quality_needs_review"])
    if len(entries)!=25487 or expected_overlap!=2799:
        raise ValueError("WARNING_UNION_CHANGED")
    approvals=load(OUTPUT/"p0_machine_repair_proposals_v1.json")["proposals"]
    approvals_by_key={}
    for p in approvals:
        for bid in p["source_block_ids"]:
            approvals_by_key[(p["source_sha256"],p["pdf_page"],bid)]=p["proposal_id"]

    for k,v in entries.items():
        v["in_gold_evidence"]=k in gold_keys
        v["in_p4_independent_sample"]=k in sampled_keys
        v["chat_approved_machine_proposal"]=approvals_by_key.get(k) or ""
        v["source_pdf_path"]="data/canonical/s-"+k[0][:32]+"/sources/original.pdf"
        if v["content_needs_review"] and v["ocr_quality_needs_review"]:
            v["warning_scope"]="BOTH_FLAGS"
        elif v["ocr_quality_needs_review"]:
            v["warning_scope"]="OCR_QUALITY_ONLY"
        else:
            v["warning_scope"]="SEMANTIC_CLASSIFICATION_ONLY"
        if "SUSPICIOUS_TEXT_ENCODING" in v["ocr_quality_reasons"]:
            v["root_cause_class"]="ENCODING_RISK_UNVERIFIED"
        elif v["ocr_quality_needs_review"]:
            v["root_cause_class"]="RECOGNITION_CONFIDENCE_RISK_UNVERIFIED"
        else:
            v["root_cause_class"]="SEMANTIC_CLASSIFICATION_RISK_UNVERIFIED"
        try:
            confidence=float(v["ocr_confidence"])
        except (ValueError,TypeError):
            confidence=1
        if v["in_gold_evidence"]:
            v["priority"]="P0_GOLD_EVIDENCE"
        elif v["root_cause_class"]=="ENCODING_RISK_UNVERIFIED":
            v["priority"]="P0_SUSPECT_ENCODING"
        elif v["in_p4_independent_sample"]:
            v["priority"]="P1_GROUND_TRUTH_SAMPLE"
        elif v["ocr_quality_needs_review"] and confidence<0.5:
            v["priority"]="P1_VERY_LOW_OCR_CONFIDENCE"
        elif v["ocr_quality_needs_review"]:
            v["priority"]="P2_LOW_OCR_CONFIDENCE"
        else:
            v["priority"]="P3_SEMANTIC_CLASSIFICATION"
        v["review_requirement"]=(
            "Compare printed PDF letters and word boundaries, then classify semantic content where needed; "
            "preserve raw OCR and recorded provenance.")
        v["decision"]="PENDING_PDF_REFERENCE_REVIEW"
        v["independent_pdf_reviewer"]=""
        v["review_note"]=""

    rows=sorted(entries.values(),key=lambda x:(
        {"P0_GOLD_EVIDENCE":0,"P0_SUSPECT_ENCODING":1,
         "P1_GROUND_TRUTH_SAMPLE":2,"P1_VERY_LOW_OCR_CONFIDENCE":3,
         "P2_LOW_OCR_CONFIDENCE":4,"P3_SEMANTIC_CLASSIFICATION":5}[x["priority"]],
        x["grade"],x["volume"],x["page"],x["block_id"]
    ))
    batch_groups=defaultdict(list)
    for r in rows:
        # Batch within grade/volume/priority to permit book-local PDF review.
        group=f'g{r["grade"]:02d}v{r["volume"]}-{r["priority"]}'
        batch_groups[group].append(r)
    batches=[]
    for group,items in sorted(batch_groups.items()):
        for start in range(0,len(items),batch_size):
            members=items[start:start+batch_size]
            b_id=f"{group}-b{start//batch_size+1:03d}"
            for m in members:
                m["batch_id"]=b_id
            batches.append({
                "batch_id":b_id,
                "priority":members[0]["priority"],
                "grade":members[0]["grade"],"volume":members[0]["volume"],
                "items":len(members),
                "original_pdf_pages":len({m["page"] for m in members}),
                "first_pdf_page":min(m["page"] for m in members),
                "last_pdf_page":max(m["page"] for m in members),
                "gold_evidence":sum(m["in_gold_evidence"] for m in members),
                "sampled_for_cer_wer":sum(m["in_p4_independent_sample"] for m in members),
            })
    if sum(b["items"] for b in batches)!=len(entries):
        raise ValueError("LOSS_IN_MICROBATCH_PARTITION")
    with RESULT.open("w",newline="",encoding="utf-8-sig") as stream:
        writer=csv.DictWriter(stream,fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    priority_counts=Counter(x["priority"] for x in rows)
    warning_counts=Counter(x["warning_scope"] for x in rows)
    report={
        "schema_version":2,
        "status":"P3_FULL_25487_TRIAGE_BATCHED_NO_FALSE_HUMAN_APPROVAL",
        "source_books":16,
        "semantic_only":warning_counts["SEMANTIC_CLASSIFICATION_ONLY"],
        "ocr_quality_only":warning_counts["OCR_QUALITY_ONLY"],
        "both":warning_counts["BOTH_FLAGS"],
        "unique_at_risk":len(entries),
        "priority_breakdown":dict(priority_counts),
        "review_batches":len(batches),
        "batch_size_limit":batch_size,
        "gold_risky_sourceblocks_included":len(gold_keys&set(entries)),
        "p4_risky_sample_sourceblocks_included":len(sampled_keys&set(entries)),
        "machine_proposals_user_chat_authorized":len(approvals),
        "original_pdf_transcription_approved_in_this_run":0,
        "human_approved_corresponding_items_in_this_run":0,
        "CER":None,"WER":None,
        "production_kb_or_canonical_changed":False,
        "full_queue_path":str(RESULT.relative_to(ROOT)),
        "batches":batches,
        "sample_top_25":[{k:v for k,v in x.items() if k in
                          ("priority","grade","volume","page","block_id",
                           "original_dataset_text","root_cause_class","chat_approved_machine_proposal")}
                         for x in rows[:25]],
    }
    atomic_json(REPORT,report)
    return report

def main():
    result=build()
    print(json.dumps({k:v for k,v in result.items() if k not in ("batches","sample_top_25")},
                     ensure_ascii=False,indent=2))

if __name__=="__main__":
    main()
