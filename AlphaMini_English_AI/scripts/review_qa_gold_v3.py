"""Human approval and compilation of the 256-case bilingual QA gold set.

Requires a real reviewer to open the original PDF and approve EACH case.
No batch auto-approve and no unsupervised gold creation.

Inspect:
 python -m scripts.review_qa_gold_v3 --stats
Review individually:
 python -m scripts.review_qa_gold_v3 --review --reviewer "Teacher Name"
Compile only when all cases have been reviewed and source fingerprints match:
 python -m scripts.review_qa_gold_v3 --compile

QA evaluation follows:
 python -m scripts.qa_gold_acceptance_v3
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path

from scripts.qa_gold_acceptance_v3 import _test_case_schema
from src.ingestion.grade_collections import build_collections


DRAFT=Path("data/reports/v3_qa_multi_intent_review_draft.json")
GOLD=Path("data/gold/v3_qa_gold.json")


def _sources()->dict:
    catalog=build_collections()
    return {
        b["source_sha256"]:(g["grade"],b["volume"],Path("data/datasets")/b["dataset_id"])
        for g in catalog["collections"] for b in g["children"]
    }


def _load(path:Path)->dict:
    data=json.loads(path.read_text(encoding="utf-8"))
    if data.get("status") not in (
            "DRAFT_NOT_GOLD_DO_NOT_ACCEPT","REVIEW_IN_PROGRESS",
            "HUMAN_REVIEWED_READY_FOR_GOLD"):
        raise ValueError("Not a recognized review draft; refuse accidental overwrite")
    if not isinstance(data.get("cases"),list):
        raise ValueError("No QA cases present")
    return data


def stats(path:Path=DRAFT)->dict:
    draft=_load(path)
    cases=draft["cases"]
    return {
        "status":draft["status"],
        "total":len(cases),
        "approved":sum(c.get("review_status")=="APPROVED" for c in cases),
        "pending":sum(c.get("review_status")!="APPROVED" for c in cases),
        "languages":dict(Counter(c.get("language") for c in cases)),
        "human_review_required":True,
    }


def next_items(path:Path=DRAFT,*,offset:int=0,limit:int=5,with_source:bool=False)->dict:
    """Read-only page/block evidence for human PDF verification."""
    if offset<0 or not 1<=limit<=20:
        raise ValueError("offset >= 0 and 1 <= limit <= 20 required")
    draft=_load(path)
    pending=[c for c in draft["cases"] if c.get("review_status")!="APPROVED"]
    # Avoid expensive 8-Dataset loading when just paginating the queue.
    items=[]
    for c in pending[offset:offset+limit]:
        original_source=None
        if with_source:
            from scripts.review_source_context_v3 import source_excerpt
            original_source=source_excerpt(
                dataset_id=c["dataset_id"],source_sha256=c["source_sha256"],
                block_ids=c.get("source_block_ids") or [],
            )
        items.append({
            "dataset_evidence":original_source,
            "id":c["id"],"question":c["question"],"language":c.get("language"),
            "intent":c.get("intent"),"grade":c.get("grade"),"volume":c.get("volume"),
            "page":c.get("page"),"source_sha256":c.get("source_sha256"),
            "dataset_id":c.get("dataset_id"),
            "source_block_ids":c.get("source_block_ids"),
            "expected_text_to_verify":c.get("expected_text"),
            "no_answer_expected":c.get("expected_empty") is True,
            "review_status":c.get("review_status"),
            "requires_original_pdf_verification":True,
        })
    return {"total_pending":len(pending),"offset":offset,"returned":len(items),
            "items":items,"source_draft":str(path),"review_status_changed":False}


def _write_atomic(path:Path,payload:dict):
    path.parent.mkdir(parents=True,exist_ok=True)
    pending=path.with_suffix(path.suffix+".pending")
    pending.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    os.replace(pending,path)


def approve_one(path:Path,*,case_id:str,reviewer:str,review_note:str)->dict:
    reviewer=reviewer.strip()
    review_note=review_note.strip()
    if len(reviewer)<3 or reviewer.casefold() in {
        "ai","gpt","llm","auto","automated","pending","generated",
    }:
        raise ValueError("Independently responsible reviewer required")
    if len(review_note)<10:
        raise ValueError("Describe what was checked in the original PDF")
    draft=_load(path)
    hits=[c for c in draft["cases"] if c["id"]==case_id]
    if len(hits)!=1:
        raise ValueError("QA case ID missing or duplicated")
    c=hits[0]
    if c.get("review_status")=="APPROVED":
        raise ValueError("Already reviewed; use controlled revision to change ground truth")
    verified={**c,"review_status":"APPROVED","reviewer":reviewer,
              "review_note":review_note}
    problems=_test_case_schema(verified,_sources())
    if problems:
        raise ValueError(f"QA source evidence invalid: {problems}")
    c.update(review_status="APPROVED",reviewer=reviewer,review_note=review_note)
    draft["status"]="REVIEW_IN_PROGRESS"
    _write_atomic(path,draft)
    return stats(path)


def compile_gold(path:Path=DRAFT,out:Path=GOLD)->dict:
    draft=_load(path)
    source=_sources()
    cases=draft["cases"]
    if len(cases)<200:
        raise ValueError("Gold set must include at least 200 questions")
    if {c["source_sha256"] for c in cases}!=set(source):
        raise ValueError("Missing source books")
    if Counter(c.get("language") for c in cases)["vi"]<50 or Counter(
            c.get("language") for c in cases)["en"]<50:
        raise ValueError("Insufficient bilingual coverage")
    if sum(c.get("expected_empty") is True for c in cases)<16:
        raise ValueError("Insufficient no-answer cases")
    if len({c["id"] for c in cases})!=len(cases):
        raise ValueError("Duplicate IDs")
    if len({c["question"] for c in cases})!=len(cases):
        raise ValueError("Duplicate QA questions")
    errors={}
    for c in cases:
        reasons=_test_case_schema(c,source)
        if reasons:
            errors[c["id"]]=reasons
    if errors:
        raise ValueError("Unapproved/unverifiable human QA evidence: "+
                         str(list(errors.items())[:12]))
    data={
        "status":"HUMAN_APPROVED_GOLD_QA_SOURCE_LOCKED",
        "review_provenance":"Individual named human approvals; exact PDF source page/block validation",
        "source_sha_inventory":sorted(source),
        "cases":cases,
    }
    _write_atomic(out,data)
    return {"gold_path":str(out),"cases":len(cases),
            "approved":len(cases),"source_books":len(source)}


def interactive(path:Path,reviewer:str,*,case_id:str|None=None):
    draft=_load(path)
    source=_sources()
    if case_id and sum(c.get("id")==case_id for c in draft["cases"])!=1:
        raise ValueError("Case ID not found or duplicated")
    for case in draft["cases"]:
        if case_id and case.get("id")!=case_id:
            continue
        if case.get("review_status")=="APPROVED":
            continue
        sha=case["source_sha256"]
        _,_,folder=source[sha]
        dataset=json.loads((folder/"dataset.json").read_text(encoding="utf-8"))
        evidence={}
        if not case.get("expected_empty"):
            page=next((p for p in dataset["pages"] if p["page_number"]==case["page"]),None)
            evidence=({b["block_id"]:b["normalized_text"] for b in page["blocks"]}
                      if page is not None else {})
        print(json.dumps({
            "id":case["id"],"pdf":dataset["source_filename"],
            "page":case["page"],"question":case["question"],
            "expected_text_to_verify":case["expected_text"],
            "source_blocks":[{"block_id":bid,"text":evidence.get(bid)}
                             for bid in case["source_block_ids"]],
            "instruction":"Check the original PDF, the intended answer and the cited block",
        },ensure_ascii=False,indent=2))
        decision=input("Original-PDF evidence verified? [yes/quit]: ").strip().casefold()
        if decision!="yes":
            print("No case approved.")
            return
        note=input("Reviewer evidence notes (>=10 chars): ")
        print(approve_one(path,case_id=case["id"],reviewer=reviewer,review_note=note))


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    parser=argparse.ArgumentParser()
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--stats",action="store_true")
    mode.add_argument("--next",action="store_true",help="Read-only preview of pending QA")
    mode.add_argument("--review",action="store_true")
    mode.add_argument("--compile",action="store_true")
    parser.add_argument("--reviewer",type=str)
    parser.add_argument("--case-id",type=str,help="Review a specific case after PDF verification")
    parser.add_argument("--offset",type=int,default=0)
    parser.add_argument("--limit",type=int,default=5)
    parser.add_argument("--with-source",action="store_true",help="Read exact Dataset blocks; PDF still requires human check")
    parser.add_argument("--path",type=Path,default=DRAFT)
    parser.add_argument("--gold",type=Path,default=GOLD)
    args=parser.parse_args()
    if args.stats:
        result=stats(args.path)
    elif args.next:
        result=next_items(args.path,offset=args.offset,limit=args.limit,with_source=args.with_source)
    elif args.compile:
        result=compile_gold(args.path,args.gold)
    else:
        if not args.reviewer:
            parser.error("--review requires a named reviewer")
        interactive(args.path,args.reviewer,case_id=args.case_id)
        result=stats(args.path)
    print(json.dumps(result,ensure_ascii=False))
    return 0

if __name__=="__main__":
    raise SystemExit(main())
