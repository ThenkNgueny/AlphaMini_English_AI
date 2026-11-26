"""Record model-assisted visual screening of 35 Gold-risk crops.

The visually inspected contact sheets establish a triage hypothesis only.
This is NOT a ground-truth transcript, independent PDF human attestation,
OCR accuracy estimate, Gold approval or permission to publish.
"""
from __future__ import annotations
import json
from collections import Counter

from scripts.execute_ocr_gold_audit_v3 import OUTPUT, ROOT, atomic_json, load, sha_file

def build():
    pack=load(OUTPUT/"p0_gold_35_visual_review_pack.json")
    proposals=load(OUTPUT/"p0_machine_repair_proposals_v1.json")
    if pack["p0_distinct_gold_blocks"]!=35 or len(proposals["proposals"])!=3:
        raise ValueError("P0_PACK_OR_PROPOSAL_COUNT_CHANGED")
    changes={}
    for rec in proposals["proposals"]:
        if rec["kind"]=="OCR_BLOCK_TEXT_SPACING_CORRECTION":
            for bid in rec["source_block_ids"]:
                changes[bid]={
                    "machine_visual_finding":"VISIBLE_OCR_WORD_BOUNDARY_DISCREPANCY",
                    "machine_visual_summary":"PDF prints 'a kite'; the original OCR text is joined as 'akite'.",
                    "machine_proposal_id":rec["proposal_id"],
                }
        elif rec["kind"]=="UNIT_TITLE_MULTIBLOCK_RECONSTRUCTION":
            bid=rec["source_block_ids"][0]
            changes[bid]={
                "machine_visual_finding":"VISIBLE_MULTILINE_UNIT_TITLE_FRAGMENT",
                "machine_visual_summary":"Visible title continues in a second text block: Our summer holidays; preserve source fragments.",
                "machine_proposal_id":rec["proposal_id"],
            }
        else:
            raise ValueError("UNKNOWN_MACHINE_PROPOSAL_KIND")
    records=[]
    for row in pack["items"]:
        bid=row["block_id"]
        evidence=ROOT/row["crop_image"]
        if not evidence.is_file():
            raise ValueError("MISSING_ORIGINAL_PDF_CROP: "+bid)
        case=changes.get(bid,{
            "machine_visual_finding":"NO_OBVIOUS_TEXT_DISCREPANCY_IN_VISIBLE_CROP",
            "machine_visual_summary":"No obvious character mismatch was detected in the visible crop; this is not an independent transcription.",
            "machine_proposal_id":None,
        })
        records.append({
            "source_sha256":row["source_sha256"],
            "grade":row["grade"],"volume":row["volume"],
            "pdf_page":row["pdf_page"],
            "source_block_id":bid,
            "original_ocr_text":row["original_ocr_text"],
            "original_pdf_sha256_verified":row["pdf_sha_verified"],
            "crop_image":row["crop_image"],
            "crop_image_sha256":sha_file(evidence),
            "source_review_status":"MACHINE_VISUAL_SCREENED_HUMAN_REVIEW_PENDING",
            "independent_human_reviewed":False,
            "accuracy_measurement_eligible":False,
            **case,
        })
    counts=Counter(r["machine_visual_finding"] for r in records)
    if (counts.get("VISIBLE_OCR_WORD_BOUNDARY_DISCREPANCY")!=1 or
            counts.get("VISIBLE_MULTILINE_UNIT_TITLE_FRAGMENT")!=2 or
            counts.get("NO_OBVIOUS_TEXT_DISCREPANCY_IN_VISIBLE_CROP")!=32):
        raise ValueError("MACHINE_SPOTCHECK_RESULT_CARDINALITY_CHANGED")
    result={
        "schema_version":1,
        "status":"P0_VISUAL_SCREENED_MODEL_ASSISTED_NOT_GOLD_OR_CER_WER",
        "total_cases":35,
        "screening_breakdown":dict(counts),
        "preliminary_findings_proposed_only":3,
        "human_verified":0,
        "dataset_or_fuseki_modified":False,
        "cases":records,
    }
    atomic_json(OUTPUT/"p0_gold_35_machine_screening_v1.json",result)
    return result

def main():
    result=build()
    print(json.dumps({k:v for k,v in result.items() if k!="cases"},ensure_ascii=False,indent=2))

if __name__=="__main__":
    main()
