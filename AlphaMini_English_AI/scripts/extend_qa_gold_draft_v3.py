"""Add source-backed dialogue/exercise intent cases to an existing QA draft.

Output remains PENDING; no auto-approval or generation of gold results.
The original 256-case machine regression draft is left unchanged.
"""
from __future__ import annotations
import hashlib
import json
import re
from pathlib import Path

from src.ingestion.grade_collections import build_collections
from src.question_answering.intent_classifier import classify_intent

BASE=Path("data/reports/v3_qa_review_draft.json")
OUTPUT=Path("data/reports/v3_qa_multi_intent_review_draft.json")


def extend(base_path:Path=BASE,output:Path=OUTPUT)->dict:
    draft=json.loads(base_path.read_text(encoding="utf-8"))
    if draft["status"]!="DRAFT_NOT_GOLD_DO_NOT_ACCEPT":
        raise ValueError("Source is not a review candidate pack")
    extras=[]
    for collection in build_collections()["collections"]:
        grade=collection["grade"]
        for child in collection["children"]:
            folder=Path("data/datasets")/child["dataset_id"]
            data=json.loads((folder/"dataset.json").read_text(encoding="utf-8"))
            volume=child["volume"]
            candidates=[]
            for page in sorted(data["pages"],key=lambda p:p["page_number"]):
                for block in page["blocks"]:
                    kind=block.get("content_type")
                    text=str(block.get("normalized_text") or "").strip()
                    if kind not in ("dialogue","exercise") or len(text)<5:
                        continue
                    # Source taxonomy occasionally calls a printed Unit title
                    # a dialogue; do not propose a structurally false gold fact.
                    if re.match(r"^(?:Unit|Lesson|Review)\s*\d{1,2}\b",text,re.I):
                        continue
                    candidates.append((page,block,kind))
                    break
            if len(candidates)<2:
                raise ValueError(f"Not enough source dialogue/exercise blocks in {folder}")
            spots=[candidates[0],candidates[-1]]
            for page,block,kind in spots:
                pn=page["page_number"]
                whole=str(block["normalized_text"]).strip()
                excerpt=whole if len(whole)<=170 else whole[:170].rsplit(" ",1)[0]
                digest=hashlib.sha256(json.dumps(page,sort_keys=True,ensure_ascii=False).encode("utf-8")).hexdigest()
                for lang in ("en","vi"):
                    intent="GET_DIALOGUE" if kind=="dialogue" else "GET_EXERCISE"
                    if kind=="dialogue":
                        q=(f"What dialogues are on page {pn} in grade {grade}, volume {volume}?"
                           if lang=="en" else
                           f"Đoạn hội thoại ở trang {pn} lớp {grade} tập {volume} là gì?")
                    else:
                        q=(f"What exercises are on page {pn} in grade {grade}, volume {volume}?"
                           if lang=="en" else
                           f"Các bài tập ở trang {pn} lớp {grade} tập {volume} là gì?")
                    decision=classify_intent(q).intent
                    if decision!=intent:
                        raise ValueError(f"Unsupported intent template: {q!r} expected {intent} got {decision}")
                    extras.append({
                        "id":f"qa-ext-{len(extras)+1:04d}",
                        "question":q,"intent":intent,"language":lang,
                        "grade":grade,"volume":volume,"page":pn,
                        "source_sha256":child["source_sha256"],"dataset_id":child["dataset_id"],
                        "page_sha256":digest,
                        "source_block_ids":[block["block_id"]],
                        "expected_text":[excerpt],
                        "expected_empty":False,"review_status":"PENDING",
                        "reviewer":"","review_note":"Independent PDF/source-block check required",
                    })
    existing_questions={c["question"] for c in draft["cases"]}
    if any(x["question"] in existing_questions for x in extras):
        raise ValueError("Question already exists in base review pack")
    data={
        "status":"DRAFT_NOT_GOLD_DO_NOT_ACCEPT",
        "base_source_review_pack":str(base_path),
        "source_sha_inventory":draft["source_sha_inventory"],
        "case_count":len(draft["cases"])+len(extras),
        "cases":draft["cases"]+extras,
    }
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return {
        "draft_output":str(output),"cases":len(data["cases"]),
        "extra_cases":len(extras),
        "intents":sorted({x["intent"] for x in data["cases"]}),
        "languages":{l:sum(x["language"]==l for x in data["cases"]) for l in ("en","vi")},
    }


if __name__=="__main__":
    print(json.dumps(extend(),ensure_ascii=False))
