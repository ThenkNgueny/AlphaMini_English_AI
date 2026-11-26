"""Export review-ready identity collisions with immutable source-text signatures.

After source RDF rebuild, run:
    python -m scripts.review_identity_collisions_v3 --export

The queue covers both NO_MATCH and UNKNOWN while ONLY UNKNOWN requires
human adjudication for release. It never marks a colliding pair as
MATCH from stable keys alone. Existing reviewer decisions survive export
only when the original evidence signature is unchanged.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
from pathlib import Path

from src.ingestion.grade_collections import build_collections
from src.kb.identity_collision_gate_v3 import validate_collision_ledger

FIELDS=(
    "source_sha256","dataset_id","first_block_id","block_id",
    "first_page_number","page_number","candidate_key","scoped_key",
    "original_decision","original_reason","first_source_text",
    "second_source_text","evidence_sha256",
    "reviewed_decision","reviewer","review_note","review_status",
)


def expected_collisions(
    *, dataset_root=Path("data/datasets"),
    rdf_root=Path("data/rdf/v3/sources"),
)->dict[str,dict]:
    catalog=build_collections(datasets_root=dataset_root)
    rows={}
    for grade in catalog["collections"]:
        for child in grade["children"]:
            folder=Path(dataset_root)/child["dataset_id"]
            if not child["physical_dataset_present"]:
                continue
            proof=validate_collision_ledger(folder,rdf_root=rdf_root)
            ledger_path=rdf_root/child["source_sha256"]/"identity_collisions.json"
            ledger=json.loads(ledger_path.read_text(encoding="utf-8"))
            dataset=json.loads((folder/"dataset.json").read_text(encoding="utf-8"))
            lookup={
                block["block_id"]:str(block.get("normalized_text") or "")
                for page in dataset["pages"] for block in page["blocks"]
            }
            for c in ledger["collisions"]:
                key=hashlib.sha256(
                    (child["source_sha256"]+"|"+c["first_block_id"]+"|"+
                     c["block_id"]+"|"+str(c["candidate_key"])).encode("utf-8")
                ).hexdigest()
                first=lookup[c["first_block_id"]]
                second=lookup[c["block_id"]]
                row={
                    "source_sha256":child["source_sha256"],
                    "dataset_id":child["dataset_id"],
                    "first_block_id":c["first_block_id"],
                    "block_id":c["block_id"],
                    "first_page_number":str(c["first_page_number"]),
                    "page_number":str(c["page_number"]),
                    "candidate_key":c["candidate_key"],
                    "scoped_key":c["scoped_key"],
                    "original_decision":c["decision"],
                    "original_reason":c["reason"],
                    "first_source_text":first,
                    "second_source_text":second,
                }
                evidence_sha=hashlib.sha256(json.dumps(
                    row,ensure_ascii=False,sort_keys=True,
                ).encode("utf-8")).hexdigest()
                row["evidence_sha256"]=evidence_sha
                if key in rows:
                    raise ValueError("Duplicate collision review identity: "+key)
                rows[key]=row
    return rows


def export_review(
    target:Path=Path("data/reports/v3_identity_collision_review.csv"),
    *,dataset_root=Path("data/datasets"),rdf_root=Path("data/rdf/v3/sources"),
)->dict:
    expected=expected_collisions(dataset_root=dataset_root,rdf_root=rdf_root)
    approved={}
    if target.exists():
        with target.open(encoding="utf-8-sig",newline="") as stream:
            for old in csv.DictReader(stream):
                key=hashlib.sha256(
                    (old["source_sha256"]+"|"+old["first_block_id"]+"|"+
                     old["block_id"]+"|"+old["candidate_key"]).encode("utf-8")
                ).hexdigest()
                current=expected.get(key)
                if current and old.get("evidence_sha256")==current["evidence_sha256"]:
                    approved[key]={k:old.get(k,"") for k in
                                   ("reviewed_decision","reviewer","review_note","review_status")}
    target.parent.mkdir(parents=True,exist_ok=True)
    pending=target.with_suffix(".csv.pending")
    with pending.open("w",encoding="utf-8-sig",newline="") as stream:
        writer=csv.DictWriter(stream,fieldnames=FIELDS)
        writer.writeheader()
        for key,original in sorted(expected.items()):
            row={**original,
                 "reviewed_decision":"","reviewer":"","review_note":"","review_status":"PENDING",
                 **approved.get(key,{})}
            writer.writerow(row)
    os.replace(pending,target)
    return {
        "queue_path":str(target),"all_collisions":len(expected),
        "unknown_identity_cases":sum(row["original_decision"]=="UNKNOWN" for row in expected.values()),
        "preserved_reviews":len(approved),
        "auto_approved_count":0,
        "status":"REQUIRES_HUMAN_SEMANTIC_ADJUDICATION",
    }


def main()->int:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export",action="store_true")
    parser.add_argument("--compile",action="store_true")
    parser.add_argument("--out",type=Path,
                        default=Path("data/reports/v3_identity_collision_review.csv"))
    args=parser.parse_args()
    if args.export==args.compile:
        parser.error("Choose one of --export or --compile")
    if args.export:
        outcome=export_review(args.out)
    else:
        from src.kb.compile_identity_reviews_v3 import compile_identity_reviews
        outcome=compile_identity_reviews(csv_path=args.out)
    print(json.dumps(outcome,ensure_ascii=False),flush=True)
    return 0 if args.export or outcome.get("all_unknown_reviewed") is True else 2


if __name__=="__main__":
    raise SystemExit(main())
