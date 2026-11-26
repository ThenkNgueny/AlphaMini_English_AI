"""Human semantic-review terminal: one source-verified decision at a time.

Read-only:
 python -m scripts.semantic_review_session_v3 --kind identity --stats
 python -m scripts.semantic_review_session_v3 --kind word-sense --stats

Interactive:
 python -m scripts.semantic_review_session_v3 --kind identity --reviewer "Human Expert" --review
 python -m scripts.semantic_review_session_v3 --kind word-sense --reviewer "Human Expert" --review

This is a local, no-server review process; it never accepts all cases in
one click or claims the operator is a human when they are not.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
from collections import Counter
from pathlib import Path

from scripts.review_identity_collisions_v3 import expected_collisions
from scripts.review_word_senses_v3 import expected_rows


PATHS={
    "identity":Path("data/reports/v3_identity_collision_review.csv"),
    "word-sense":Path("data/reports/v3_word_sense_review.csv"),
}


def _load(kind:str,path:Path)->tuple[list[dict],list[str]]:
    if kind not in PATHS:
        raise ValueError("Unexpected review kind")
    with path.open(encoding="utf-8-sig",newline="") as stream:
        reader=csv.DictReader(stream)
        rows=list(reader)
        fields=reader.fieldnames or []
    return rows,fields


def _key(kind:str,row:dict)->str:
    return ((row["source_sha256"]+"|"+row["first_block_id"]+"|"+
             row["block_id"]+"|"+row["candidate_key"])
            if kind=="identity" else row["evidence_id"])


def _verify_source(kind:str,row:dict)->None:
    if kind=="word-sense":
        expected=expected_rows()
        evidence=expected.get(row["evidence_id"])
        if evidence is None or any(row.get(k)!=v for k,v in evidence.items()):
            raise ValueError("Source Word Sense evidence changed; run --export again")
    else:
        import hashlib
        key=hashlib.sha256(_key(kind,row).encode("utf-8")).hexdigest()
        expected=expected_collisions()
        evidence=expected.get(key)
        if evidence is None or any(row.get(k)!=v for k,v in evidence.items()):
            raise ValueError("Identity collision/source signature changed; run --export again")


def stats(kind:str,path:Path)->dict:
    rows,_=_load(kind,path)
    pending=[r for r in rows if r.get("review_status")!="APPROVED"
             and (kind!="identity" or r.get("original_decision")=="UNKNOWN")]
    approved=sum(r.get("review_status")=="APPROVED" for r in rows)
    return {"kind":kind,"rows":len(rows),"pending":len(pending),"approved":approved,
            "requires_human_source_review":True,"csv_path":str(path)}


def next_items(kind:str,path:Path,*,offset:int=0,limit:int=5,with_source:bool=False)->dict:
    """Read-only navigation of pending cases. Original PDF review is still required."""
    if offset<0 or not 1<=limit<=20:
        raise ValueError("offset >= 0 and 1 <= limit <= 20 required")
    rows,_=_load(kind,path)
    pending=[r for r in rows if r.get("review_status")!="APPROVED"
             and (kind!="identity" or r.get("original_decision")=="UNKNOWN")]
    items=[]
    for row in pending[offset:offset+limit]:
        original_source=None
        if with_source:
            from scripts.review_source_context_v3 import source_excerpt
            ids=([row["first_block_id"],row["block_id"]]
                 if kind=="identity" else [row["block_id"]])
            original_source=source_excerpt(
                dataset_id=row["dataset_id"],source_sha256=row["source_sha256"],
                block_ids=ids,
            )
        items.append({
            "dataset_evidence":original_source,
            "key":_key(kind,row),
            "source_sha256":row["source_sha256"],
            "dataset_id":row.get("dataset_id"),
            "page":row.get("page_number") or row.get("page"),
            "first_page":row.get("first_page_number"),
            "block_id":row.get("block_id"),
            "first_block_id":row.get("first_block_id"),
            "candidate":row.get("candidate_key") or row.get("form"),
            "first_source_text":row.get("first_source_text"),
            "second_source_text":row.get("second_source_text"),
            "review_status":row.get("review_status"),
            "requires_original_pdf_verification":True,
        })
    return {"kind":kind,"total_pending":len(pending),"offset":offset,
            "returned":len(items),"items":items,"source_csv":str(path),
            "review_status_changed":False}


def save_decision(
    kind:str,path:Path,*,item_key:str,reviewer:str,
    rationale:str,pos:str|None=None,sense_id:str|None=None,
)->dict:
    reviewer=reviewer.strip()
    rationale=rationale.strip()
    if (len(reviewer)<3 or reviewer.casefold() in
        {"ai","gpt","llm","auto","automated","pending"}):
        raise ValueError("An independently responsible reviewer is required")
    if len(rationale)<10:
        raise ValueError("Explain the source-based decision in at least 10 characters")
    rows,fields=_load(kind,path)
    matching=[r for r in rows if _key(kind,r)==item_key]
    if len(matching)!=1:
        raise ValueError("Item key missing or ambiguous")
    row=matching[0]
    if kind=="identity" and row.get("original_decision")!="UNKNOWN":
        raise ValueError("Only ambiguous identity collisions need human adjudication")
    if kind=="word-sense" and (
        not pos or not sense_id or len(pos.strip())<2 or len(sense_id.strip())<3
    ):
        raise ValueError("Both POS and reviewed sense ID are required")
    _verify_source(kind,row)
    if row.get("review_status")=="APPROVED":
        raise ValueError("Previously approved review: reopen only via controlled revision")
    if kind=="identity":
        row["reviewed_decision"]="KEEP_DISTINCT_OCCURRENCES"
    else:
        row["pos"]=pos.strip().casefold()
        row["sense_id"]=sense_id.strip()
    row["reviewer"]=reviewer
    row["review_note"]=rationale
    row["review_status"]="APPROVED"
    pending=path.with_suffix(path.suffix+".pending")
    with pending.open("w",encoding="utf-8-sig",newline="") as stream:
        writer=csv.DictWriter(stream,fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    os.replace(pending,path)
    return {"saved":True,"kind":kind,"reviewed_key":item_key,
            "status":"APPROVED_BY_NAMED_REVIEWER","remaining":stats(kind,path)["pending"]}


def run_session(kind:str,path:Path,reviewer:str):
    from scripts.prepare_semantic_context_v3 import build_context, block_context
    source_index=build_context()
    while True:
        rows,_=_load(kind,path)
        pending=[r for r in rows if r.get("review_status")!="APPROVED"
                 and (kind!="identity" or r.get("original_decision")=="UNKNOWN")]
        if not pending:
            print("All requested review decisions present. Compile and validate separately.")
            return
        row=pending[0]
        key=_key(kind,row)
        print(json.dumps({
            "key":key,
            "source":row["source_sha256"],
            "page":row.get("page_number") or row.get("page"),
            "form":row.get("form") or row.get("candidate_key"),
            "first_source_text":row.get("first_source_text"),
            "second_source_text":row.get("second_source_text"),
            "original_source_block":row.get("block_id"),
            "first_context":(
                block_context(source_index,row["source_sha256"],row["first_block_id"])
                if kind=="identity" else None
            ),
            "second_context":block_context(
                source_index,row["source_sha256"],row["block_id"]
            ),
            "instruction":"Compare with original textbook PDF before APPROVAL",
        },ensure_ascii=False,indent=2))
        if input("Approve after checking original PDF? [yes/skip/quit]: ").strip().casefold()!="yes":
            # No accidental approval: session exits on skip/quit.
            print("No decision written.")
            return
        pos=sense=None
        if kind=="word-sense":
            pos=input("Verified part-of-speech (POS): ")
            sense=input("Stable word-sense identifier: ")
        rationale=input("Source-based justification: ")
        print(save_decision(kind,path,item_key=key,reviewer=reviewer,
                            rationale=rationale,pos=pos,sense_id=sense))


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--kind",required=True,choices=tuple(PATHS))
    mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--stats",action="store_true")
    mode.add_argument("--next",action="store_true",help="Read-only pending evidence")
    mode.add_argument("--review",action="store_true")
    p.add_argument("--path",type=Path)
    p.add_argument("--reviewer")
    p.add_argument("--offset",type=int,default=0)
    p.add_argument("--limit",type=int,default=5)
    p.add_argument("--with-source",action="store_true",help="Read source Dataset blocks; PDF still requires human check")
    args=p.parse_args()
    path=args.path or PATHS[args.kind]
    if args.stats:
        print(json.dumps(stats(args.kind,path),ensure_ascii=False))
    elif args.next:
        print(json.dumps(next_items(args.kind,path,offset=args.offset,limit=args.limit,with_source=args.with_source),ensure_ascii=False,indent=2))
    else:
        if not args.reviewer:
            p.error("--reviewer requires a named, independently responsible person")
        run_session(args.kind,path,args.reviewer)
    return 0

if __name__=="__main__":
    raise SystemExit(main())
