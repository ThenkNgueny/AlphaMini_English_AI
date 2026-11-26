"""Evidence-rich semantic-review context for all eight source Datasets.

This does NOT classify POS or invent a Word Sense; it helps a reviewer
compare a lexical occurrence/collision with its neighboring source blocks.
The original Dataset, SHA-256, reviewer CSV, and production KB are read-only.
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from collections import Counter

from src.ingestion.grade_collections import build_collections


def build_context(root:Path=Path("data/datasets"))->dict:
    inventory=build_collections(datasets_root=root)
    pages={}
    by_block={}
    for group in inventory["collections"]:
        for child in group["children"]:
            p=root/child["dataset_id"]/"dataset.json"
            if not p.is_file():
                continue
            data=json.loads(p.read_text(encoding="utf-8"))
            sha=data["source_sha256"]
            for page in data["pages"]:
                pn=page["page_number"]
                blocks=list(page["blocks"])
                blocks.sort(key=lambda b:(int((b.get("layout") or {}).get("reading_order") or 0),
                                          b["block_id"]))
                pages[(sha,pn)]=blocks
                for index,block in enumerate(blocks):
                    bid=block["block_id"]
                    if bid in by_block:
                        raise ValueError(f"Duplicate block ID {bid}")
                    by_block[bid]=(sha,pn,index)
    return {"pages":pages,"blocks":by_block}


def block_context(index:dict,sha:str,block_id:str,*,radius=3)->dict:
    item=index["blocks"].get(block_id)
    if item is None or item[0]!=sha:
        raise ValueError(f"Unverified foreign/missing block {block_id}")
    _,pn,offset=item
    blocks=index["pages"][(sha,pn)]
    lo=max(0,offset-radius)
    hi=min(len(blocks),offset+radius+1)
    return {
        "page_number":pn,
        "block_id":block_id,
        "source_content_type":blocks[offset].get("content_type"),
        "reading_order":(blocks[offset].get("layout") or {}).get("reading_order"),
        "original_text":str(blocks[offset].get("raw_text") or ""),
        "normalized_text":str(blocks[offset].get("normalized_text") or ""),
        "nearby_blocks":[{
            "relative_position":j-offset,
            "block_id":blocks[j]["block_id"],
            "content_type":blocks[j].get("content_type"),
            "normalized_text":str(blocks[j].get("normalized_text") or ""),
        } for j in range(lo,hi)],
    }


def generate(*,identity_csv=Path("data/reports/v3_identity_collision_review.csv"),
             sense_csv=Path("data/reports/v3_word_sense_review.csv"),
             output=Path("data/reports/v3_semantic_context_review.json"))->dict:
    index=build_context()
    identity_rows=[]
    with identity_csv.open(encoding="utf-8-sig",newline="") as f:
        for row in csv.DictReader(f):
            if row["original_decision"]!="UNKNOWN":
                continue
            sha=row["source_sha256"]
            identity_rows.append({
                "source_sha256":sha,
                "dataset_id":row["dataset_id"],
                "collision_key":row["candidate_key"],
                "evidence_sha256":row["evidence_sha256"],
                "first":block_context(index,sha,row["first_block_id"]),
                "second":block_context(index,sha,row["block_id"]),
                "human_review_status":row["review_status"],
                "reviewer":row["reviewer"],
                "review_guidance":"Decide MATCH only if source-backed identity is proved; "
                                  "same spelling or stable_key is insufficient.",
            })
    senses=[]
    with sense_csv.open(encoding="utf-8-sig",newline="") as f:
        for row in csv.DictReader(f):
            sha=row["source_sha256"]
            senses.append({
                "source_sha256":sha,
                "dataset_id":row["dataset_id"],
                "form":row["form"],
                "normalized_form":row["normalized_form"],
                "evidence_id":row["evidence_id"],
                "source":block_context(index,sha,row["block_id"]),
                "review_status":row["review_status"],
                "reviewed_pos":row.get("pos") or None,
                "reviewed_sense":row.get("sense_id") or None,
                "reviewer":row.get("reviewer") or None,
                "review_guidance":"POS and Word Sense must be substantiated by context "
                                  "and checked against the textbook PDF.",
            })
    report={
        "status":"SOURCE_CONTEXT_READY_REVIEW_PENDING",
        "identity_unknown_cases":len(identity_rows),
        "word_sense_occurrences":len(senses),
        "reviewers_are_not_auto_assigned":True,
        "source_sha_inventory":sorted({s["source_sha256"] for s in senses}),
        "identity_candidates":identity_rows,
        "word_sense_candidates":senses,
    }
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return {k:v for k,v in report.items() if k not in ("identity_candidates","word_sense_candidates")}


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--output",type=Path,default=Path("data/reports/v3_semantic_context_review.json"))
    args=p.parse_args()
    print(json.dumps(generate(output=args.output),ensure_ascii=False))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
