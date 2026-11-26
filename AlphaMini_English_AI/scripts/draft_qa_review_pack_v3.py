"""Build a reproducible 200+ bilingual QA review pack from verified source JSON.

This is NOT gold certification: every entry remains PENDING, its expected
fact is a source-backed *candidate*, not an independently reviewed answer.
Reviewers must compare page/block text with the original textbook and
approve or edit each answer before placing cases into v3_qa_gold.json.

Includes five grades, all eight volumes, page content, vocabulary where
available, and explicit out-of-PDF no-answer examples.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from src.ingestion.grade_collections import build_collections
from scripts.qa_gold_acceptance_v3 import _clean


def draft_cases(*,per_book=32)->dict:
    catalog=build_collections()
    cases=[]
    inventory=[]
    for coll in catalog["collections"]:
        grade=coll["grade"]
        for b in coll["children"]:
            if b["missing_pages"] or not b["physical_dataset_present"]:
                raise ValueError(f"Incomplete source grade {grade} vol {b['volume']}")
            sha=b["source_sha256"]
            inventory.append(sha)
            data=json.loads((Path("data/datasets")/b["dataset_id"]/"dataset.json").read_text(encoding="utf-8"))
            volume=b["volume"]
            pages=sorted((p for p in data["pages"] if p["blocks"]),key=lambda p:p["page_number"])
            positives=[]
            for page in pages:
                num=page["page_number"]
                blocks=[block for block in page["blocks"]
                        if len(str(block.get("normalized_text") or "").strip())>=3]
                if not blocks:
                    continue
                selected=next((x for x in blocks if x["content_type"]=="vocabulary"),None)
                if selected is None:
                    selected=next((x for x in blocks if x["content_type"] in {
                        "sentence_pattern","dialogue","exercise","grammar","instruction"}),None)
                if selected is None:
                    selected=blocks[0]
                text=str(selected["normalized_text"]).strip()
                if len(text)>180:
                    text=text[:180].rsplit(" ",1)[0].strip()
                if len(text)<3:
                    continue
                digest=hashlib.sha256(json.dumps(page,sort_keys=True,ensure_ascii=False).encode("utf-8")).hexdigest()
                for language in ("en","vi"):
                    if selected.get("content_type")=="vocabulary":
                        intent="GET_VOCAB"
                        question=(f"What vocabulary is on page {num} in grade {grade}, volume {volume}?"
                                  if language=="en" else
                                  f"Từ vựng ở trang {num} lớp {grade} tập {volume} là gì?")
                    else:
                        intent="GET_PAGE_CONTENT"
                        question=(f"What is on page {num} in grade {grade}, volume {volume}?"
                                  if language=="en" else
                                  f"Nội dung trang {num} lớp {grade} tập {volume} là gì?")
                    positives.append({
                        "question":question,"intent":intent,"language":language,
                        "grade":grade,"volume":volume,"page":num,
                        "source_sha256":sha,"dataset_id":b["dataset_id"],
                        "expected_text":[text],"source_block_ids":[selected["block_id"]],
                        "page_sha256":digest,"expected_empty":False,
                        "review_status":"PENDING","reviewer":"",
                        "review_note":"Compare against the ORIGINAL PDF, not only OCR/JSON."
                    })
            # Reserve 4 negative questions for each source PDF, split EN/VI.
            neg=[]
            for j in range(2):
                num=data["total_pages"]+j+1
                for language in ("en","vi"):
                    neg.append({
                        "question":(f"What vocabulary is on page {num} in grade {grade}, volume {volume}?"
                                    if language=="en" else
                                    f"Từ vựng ở trang {num} lớp {grade} tập {volume} là gì?"),
                        "intent":"GET_VOCAB","language":language,"grade":grade,
                        "volume":volume,"page":num,"source_sha256":sha,
                        "dataset_id":b["dataset_id"],"expected_text":[],
                        "source_block_ids":[],"expected_empty":True,
                        "no_answer_basis":"PAGE_OUTSIDE_PDF",
                        "review_status":"PENDING","reviewer":"",
                        "review_note":"Confirm PDF total pages and no-answer wording."
                    })
            wanted=max(8,per_book-len(neg))
            # evenly sample many units/pages rather than only book front matter.
            # Fold duplicate question strings that differ in content type.
            dedup={}
            for c in positives:
                dedup.setdefault(c["question"],c)
            picks=list(dedup.values())
            if len(picks)>wanted:
                indices=[round(i*(len(picks)-1)/(wanted-1)) for i in range(wanted)]
                picks=[picks[i] for i in indices]
            cases.extend(picks+neg)
    if len(cases)<200:
        raise ValueError(f"Only {len(cases)} draft questions; at least 200 required")
    if len({c["question"] for c in cases})!=len(cases):
        raise ValueError("Question collision across books; revise templates")
    for i,case in enumerate(cases,1):
        case["id"]=f"qa-draft-{i:04d}"
    return {
        "status":"DRAFT_NOT_GOLD_DO_NOT_ACCEPT",
        "review_requirement":"independent PDF comparison and real named reviewer",
        "source_sha_inventory":sorted(inventory),
        "case_count":len(cases),
        "cases":cases,
    }


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--output",type=Path,default=Path("data/reports/v3_qa_review_draft.json"))
    p.add_argument("--per-book",type=int,default=32)
    a=p.parse_args()
    output=draft_cases(per_book=a.per_book)
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(output,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"output":str(a.output),"status":output["status"],
                      "case_count":len(output["cases"]),
                      "languages":{l:sum(x["language"]==l for x in output["cases"]) for l in ("en","vi")},
                      "no_answer":sum(x["expected_empty"] for x in output["cases"]),
                      "books":len(output["source_sha_inventory"])},ensure_ascii=False))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
