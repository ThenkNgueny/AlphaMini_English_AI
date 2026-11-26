"""Exhaustive live per-Unit QA and provenance acceptance for Global Success 1-12.

Source: physical SHA 16 Dataset JSONs + main Fuseki read-only query engine.
No Qwen and no invented unit summaries. Derived profiles may be cached locally.
"""
from __future__ import annotations
from collections import Counter
import json
import os
from pathlib import Path
import time
from src.ingestion.grade_collections import build_collections
from src.kb.identity_keys_v3 import validate_disk_dataset
from src.question_answering.service import ConversationContext
from src.question_answering.unit_profile_batch_v1 import discover_unit_targets
from src.web.qa_backend_v3 import create_web_qa

OUT=Path("data/reports/gs_1_12_all_units_qa_acceptance.json")


def verify_all():
    os.environ["ALPHAMINI_UNIT_CONTEXT_QWEN"]="0"
    service=create_web_qa(ConversationContext()).service
    service.analysis_mode="kb_only"
    wanted=discover_unit_targets(service)
    assert len(wanted)==170,f"Global Success complete catalogue expected 170 Units; actual={len(wanted)}"
    references={}
    for group in build_collections()["collections"]:
        for item in group["children"]:
            g="urn:alphamini:kb-v3:source:"+item["source_sha256"]
            folder=Path("data/datasets")/item["dataset_id"]
            keys=validate_disk_dataset(folder)
            d=json.loads((folder/"dataset.json").read_text("utf8"))
            references[g]={
                "grade":group["grade"],"volume":item["volume"],
                "pages":keys.seen_pages,"blocks":keys.seen_blocks,
                "sha":keys.sha256,
            }
    results=[]
    t=time.monotonic()
    for target in wanted:
        grade,vol,number=target["grade"],target["volume"],target["unit"]
        question=f"Unit {number} lớp {grade} tập {vol} dạy về nội dung chính gì?"
        service.context=ConversationContext()
        current=time.monotonic()
        result={"grade":grade,"volume":vol,"unit":number,"title":target["title"],
                "source_graph":target["graph"],"verified_title":bool(target["title"])}
        try:
            answer=service.ask(question)
            refs=references[target["graph"]]
            evidence=answer.rows or []
            bad=[]
            for row in evidence:
                if (row.get("graph") != target["graph"]
                        or row.get("block") not in refs["blocks"]
                        or int(row.get("page",0)) not in refs["pages"]
                        or int(row.get("grade",-1))!=grade
                        or int(row.get("volume",-1))!=vol
                        or int(row.get("unit_number",-1))!=number):
                    bad.append(row.get("block") or "unknown")
            result.update({
                "intent":answer.intent.intent,"error":answer.error,
                "evidence_count":len(evidence),"provenance_bad":bad[:8],
                "answer_length":len(answer.answer_text or ""),
                "answer_excerpt":(answer.answer_text or "")[:240],
            })
            result["passed"]=(
                answer.error is None and
                answer.intent.intent=="GET_UNIT_INFO" and
                bool(target["title"]) and
                bool(evidence) and not bad and
                len(answer.answer_text or "")>70
            )
        except Exception as exc:
            result.update(error=f"{type(exc).__name__}: {exc}",
                          evidence_count=0,passed=False)
        result["elapsed_ms"]=round((time.monotonic()-current)*1000)
        results.append(result)
        print("UNIT_QA",grade,vol,number,
              "PASS" if result["passed"] else "FAIL",
              "evidence",result["evidence_count"],
              "error",result.get("error"),flush=True)
    grades=Counter(r["grade"] for r in results if r["passed"])
    output={
        "status":"PASS_ALL_170_SOURCE_UNIT_PROFILES" if all(
            r["passed"] for r in results) else "UNIT_QA_REQUIRES_FIX",
        "tested":len(results),"passed":sum(r["passed"] for r in results),
        "failed":sum(not r["passed"] for r in results),
        "grade_pass_counts":dict(sorted(grades.items())),
        "runtime_seconds":round(time.monotonic()-t,1),
        "failures":[r for r in results if not r["passed"]],
        "manual_semantic_review_complete":False,
        "all_units":results,
    }
    OUT.parent.mkdir(parents=True,exist_ok=True)
    tmp=OUT.with_suffix(".pending")
    tmp.write_text(json.dumps(output,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    tmp.replace(OUT)
    print("ALL_UNIT_ACCEPTANCE",output["status"],output["passed"],"/",output["tested"],flush=True)
    return output

if __name__=="__main__":
    verify_all()
