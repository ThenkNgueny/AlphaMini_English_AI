"""Reviewer context pack for 2,751 Word Sense occurrences.

Preserves all existing PENDING/APPROVED review rows. Reads verified Dataset
blocks for preceding/following content and highlights shared forms. It never
infers POS, stamps reviewers, changes Dataset, or approves any semantic merge.

Output JSONL is a read-only REVIEW AID; authoritative approval remains the
source-anchored CSV validated by review_word_senses_v3.
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

from src.kb.identity_keys_v3 import validate_disk_dataset


def make_pack(*,csv_path=Path("data/reports/v3_word_sense_review.csv"),
              datasets_root=Path("data/datasets"),
              output=Path("data/reports/v3_word_sense_context.jsonl"))->dict:
    with Path(csv_path).open(encoding="utf-8-sig",newline="") as f:
        rows=list(csv.DictReader(f))
    forms=defaultdict(set)
    for row in rows:
        forms[row["normalized_form"]].add(row["dataset_id"])
    by_ds=defaultdict(list)
    for row in rows:
        by_ds[row["dataset_id"]].append(row)
    entries=[]
    seen=set()
    for dataset_id,group in sorted(by_ds.items()):
        folder=Path(datasets_root)/dataset_id
        keys=validate_disk_dataset(folder)
        data=json.loads((folder/"dataset.json").read_text(encoding="utf-8"))
        blocks={b["block_id"]:(int(p["page_number"]),i,b,p["blocks"])
                for p in data["pages"] for i,b in enumerate(p["blocks"])}
        for row in group:
            eid=row["evidence_id"]
            if eid in seen:
                raise ValueError(f"duplicate lexical evidence id: {eid}")
            seen.add(eid)
            if row["source_sha256"]!=keys.sha256:
                raise ValueError(f"wrong PDF SHA for evidence {eid}")
            found=blocks.get(row["block_id"])
            if not found:
                raise ValueError(f"missing physical SourceBlock: {eid}")
            page,index,block,neighbors=found
            if str(page)!=row["page"]:
                raise ValueError(f"wrong source page: {eid}")
            def label(i:int):
                return (str(neighbors[i].get("normalized_text") or "")
                        if 0<=i<len(neighbors) else "")
            entries.append({
                "evidence_id":eid,
                "grade":int(row["grade"]),"volume":int(row["volume"]),
                "source_sha256":keys.sha256,
                "dataset_id":dataset_id,
                "page":page,"block_id":row["block_id"],
                "form":row["form"],"normalized_form":row["normalized_form"],
                "source_block_text":label(index),
                "before_source_block":label(index-1),
                "after_source_block":label(index+1),
                "shared_across_datasets":len(forms[row["normalized_form"]])>1,
                "shared_dataset_count":len(forms[row["normalized_form"]]),
                "review_status":row["review_status"],
                "reviewer":row.get("reviewer") or None,
                "note":"Context is OCR text evidence only, not a model-assigned POS or Word Sense",
            })
    if len(entries)!=len(rows):
        raise ValueError("Review pack is incomplete")
    entries.sort(key=lambda entry:(
        not entry["shared_across_datasets"],-entry["shared_dataset_count"],
        entry["normalized_form"],entry["grade"],entry["volume"],entry["page"],
        entry["block_id"],
    ))
    output.parent.mkdir(parents=True,exist_ok=True)
    pending=output.with_suffix(".jsonl.pending")
    with pending.open("w",encoding="utf-8") as f:
        for entry in entries:
            f.write(json.dumps(entry,ensure_ascii=False)+"\n")
    pending.replace(output)
    return {
        "source_occurrences":len(entries),
        "shared_across_datasets_occurrences":sum(
            x["shared_across_datasets"] for x in entries
        ),
        "source_datasets":len(by_ds),
        "human_approvals_created":0,
        "output":str(output),
        "status":"CONTEXT_PREPARED_INDEPENDENT_REVIEW_PENDING",
    }


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--out",type=Path,default=Path("data/reports/v3_word_sense_context.jsonl"))
    args=p.parse_args()
    print(json.dumps(make_pack(output=args.out),ensure_ascii=False))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
