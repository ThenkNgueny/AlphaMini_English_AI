"""Prepare 240+ provenance-grounded QA candidates for independent review.

This is NOT a gold set and does not mark a test as APPROVED. It helps
reviewers focus on deciding the expected answer against the PDF.
Every candidate has an exact SHA/page/block identifier; editing the source
identity invalidates its prior review. A stable per-source id preserves
manual approvals across repeated draft export when evidence is unchanged.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from collections import defaultdict
from pathlib import Path

from src.ingestion.grade_collections import build_collections
from src.kb.incremental_v3 import file_sha256

EXPECTED_FIELDS=("source_sha256","grade","volume","page","source_block_ids",
                 "expected_text","question","intent","page_sha256",
                 "expected_empty","no_answer_basis")


def propose(*,root:Path=Path("data/datasets"),minimum=240)->dict:
    catalog=build_collections(datasets_root=root)
    groups=defaultdict(list)
    for coll in catalog["collections"]:
        grade=int(coll["grade"])
        for child in coll["children"]:
            if not child["physical_dataset_present"]:
                continue
            volume=int(child["volume"])
            dataset_file=root/child["dataset_id"]/"dataset.json"
            data=json.loads(dataset_file.read_text(encoding="utf-8"))
            sha=child["source_sha256"]
            for lang in ("vi","en"):
                question=(
                    f"Trang 999 của sách Tiếng Anh lớp {grade} tập {volume} có nội dung gì?"
                    if lang=="vi" else
                    f"What is on page 999 in grade {grade} volume {volume}?"
                )
                groups[sha].append({
                    "id":f"qa-{sha[:12]}-p0999-negative-{lang}",
                    "language":lang,"grade":grade,"volume":volume,
                    "page":999,"source_sha256":sha,"page_sha256":None,
                    "source_block_ids":[],"question":question,
                    "intent":"GET_PAGE_CONTENT","expected_text":[],
                    "expected_empty":True,
                    "no_answer_basis":"PAGE_OUTSIDE_PDF",
                    "review_status":"PENDING","reviewer":"","review_note":"",
                })
            for page in data["pages"]:
                number=page["page_number"]
                page_sha256=hashlib.sha256(json.dumps(
                    page,sort_keys=True,ensure_ascii=False,
                ).encode("utf-8")).hexdigest()
                if not page["blocks"]:
                    continue
                # Draft target text must be verifiably present in source.
                eligible=[b for b in page["blocks"]
                          if len(str(b.get("normalized_text") or "").strip())>=8]
                if not eligible:
                    continue
                # Propose a verbatim target from an actual independent
                # SourceBlock; NEVER use the QA model's own output as truth.
                block=max(eligible,key=lambda x:(
                    x.get("content_type") in ("vocabulary","dialogue","sentence_pattern"),
                    len(str(x.get("normalized_text") or ""))<120,
                ))
                text=str(block["normalized_text"]).strip()
                if len(text)>120:
                    text=text[:120].rsplit(" ",1)[0]
                for lang in ("vi","en"):
                    if lang=="vi":
                        q=f"Nội dung trang {number} sách Tiếng Anh lớp {grade} tập {volume} là gì?"
                    else:
                        q=f"What is on page {number} in grade {grade} volume {volume}?"
                    key=f"qa-{sha[:12]}-p{number:04d}-{lang}"
                    groups[sha].append({
                        "id":key,"language":lang,"grade":grade,
                        "volume":volume,"page":number,"source_sha256":sha,
                        "page_sha256":page_sha256,
                        "source_block_ids":[block["block_id"]],
                        "question":q,"intent":"GET_PAGE_CONTENT",
                        "expected_text":[text],"expected_empty":False,
                        "no_answer_basis":"","review_status":"PENDING",
                        "reviewer":"","review_note":"",
                    })
                # Distinct content intents are proposals for human review.
                # Their expected excerpts are copied from actual blocks,
                # not from the QA service or model-generated answers.
                kind_templates={
                    "vocabulary":("GET_VOCAB","vocabulary","từ vựng"),
                    "dialogue":("GET_DIALOGUE","dialogue","hội thoại"),
                    "exercise":("GET_EXERCISE","exercises","bài tập"),
                    "sentence_pattern":("GET_SENTENCE","sentence patterns","mẫu câu"),
                    "grammar":("GET_GRAMMAR","grammar","ngữ pháp"),
                }
                typed_kinds=list(dict.fromkeys(
                    b.get("content_type") for b in eligible
                    if b.get("content_type") in kind_templates
                ))[:2]
                for kind in typed_kinds:
                    evidence=next(b for b in eligible if b.get("content_type")==kind)
                    quote=str(evidence["normalized_text"]).strip()
                    if len(quote)>120:
                        quote=quote[:120].rsplit(" ",1)[0]
                    intent,label_en,label_vi=kind_templates[kind]
                    for lang in ("vi","en"):
                        question=(
                            f"{label_vi.capitalize()} ở trang {number} sách "
                            f"Tiếng Anh lớp {grade} tập {volume} là gì?"
                            if lang=="vi" else
                            f"What {label_en} is on page {number} in "
                            f"grade {grade} volume {volume}?"
                        )
                        groups[sha].append({
                            "id":f"qa-{sha[:12]}-p{number:04d}-{kind}-{lang}",
                            "language":lang,"grade":grade,"volume":volume,
                            "page":number,"source_sha256":sha,
                            "page_sha256":page_sha256,
                            "source_block_ids":[evidence["block_id"]],
                            "question":question,"intent":intent,
                            "expected_text":[quote],"expected_empty":False,
                            "no_answer_basis":"","review_status":"PENDING",
                            "reviewer":"","review_note":"",
                        })
    per_group={k:iter(v) for k,v in sorted(groups.items())}
    candidates=[]
    # Fair scheduling: ensure sparse grade-5 datasets appear in the draft
    # rather than just the abundant grade-1/grade-2 pages.
    while len(candidates)<minimum and per_group:
        for sha in list(per_group):
            try:
                candidates.append(next(per_group[sha]))
            except StopIteration:
                del per_group[sha]
            if len(candidates)>=minimum:
                break
    if len(candidates)<minimum:
        raise ValueError(f"Only {len(candidates)} source-grounded candidates; target {minimum}")
    return {
        "status":"DRAFT_NOT_INDEPENDENTLY_REVIEWED",
        "source_sha_inventory":sorted(
            child["source_sha256"] for coll in catalog["collections"]
            for child in coll["children"]
        ),
        "cases":candidates,
    }


def export(path:Path,*,minimum=240)->dict:
    payload=propose(minimum=minimum)
    # Preserve reviewer work only while all source-grounding fields
    # (including exact expected text) remain unchanged.
    earlier={}
    if path.exists():
        old=json.loads(path.read_text(encoding="utf-8"))
        earlier={case["id"]:case for case in old.get("cases",[])
                 if isinstance(case,dict) and "id" in case}
    preserved=0
    for case in payload["cases"]:
        old=earlier.get(case["id"])
        if old is not None and all(old.get(k)==case[k] for k in EXPECTED_FIELDS):
            for field in ("review_status","reviewer","review_note"):
                case[field]=old.get(field,case[field])
            if case["review_status"]=="APPROVED":
                preserved+=1
    # OCR may add new pages and shift the first 240 draft choices. Never
    # silently discard an already-approved human gold case just because
    # it no longer appears in the initial round-robin selection.
    if earlier:
        from scripts.qa_gold_acceptance_v3 import _test_case_schema
        catalog=build_collections()
        source_paths={
            child["source_sha256"]:(coll["grade"],child["volume"],
                Path("data/datasets")/child["dataset_id"])
            for coll in catalog["collections"] for child in coll["children"]
        }
        selected={case["id"] for case in payload["cases"]}
        for key,old in sorted(earlier.items()):
            if (key not in selected and old.get("review_status")=="APPROVED"
                    and not _test_case_schema(old,source_paths)):
                payload["cases"].append(old)
                preserved+=1
    path.parent.mkdir(parents=True,exist_ok=True)
    pending=path.with_suffix(".json.pending")
    pending.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    os.replace(pending,path)
    return {"path":str(path),"count":len(payload["cases"]),
            "approved_reviews_preserved":preserved,"approved_by_system":0,
            "status":"DRAFT_NOT_INDEPENDENTLY_REVIEWED"}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path,default=Path("data/gold/v3_qa_gold_draft.json"))
    p.add_argument("--minimum",type=int,default=240)
    args=p.parse_args()
    print(json.dumps(export(args.out,minimum=args.minimum),ensure_ascii=False))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
