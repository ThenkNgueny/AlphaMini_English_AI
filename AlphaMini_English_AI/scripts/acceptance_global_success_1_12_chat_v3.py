"""Live acceptance against /AlphaminiEnglishAi for every Global Success grade.

Checks user-visible intents, source class/volume scope, source evidence and
Unit title coverage. This is read-only on Fuseki, does not call Qwen/LLM.
"""
from __future__ import annotations
import json
import os
from pathlib import Path
import re
import time
from src.web.qa_backend_v3 import create_web_qa
from src.question_answering.service import ConversationContext

EXPECTED={1:16,2:16,3:20,4:20,5:20,6:12,7:12,8:12,9:12,10:10,11:10,12:10}
OUTPUT=Path("data/reports/global_success_chat_acceptance_1_12.json")
SOURCE=re.compile(r"urn:alphamini:kb-v3:source:[0-9a-f]{64}\Z")


def run():
    os.environ["ALPHAMINI_UNIT_CONTEXT_QWEN"]="0"
    service=create_web_qa(ConversationContext()).service
    service.analysis_mode="kb_only"
    idx=service._graph_index()
    assert len(idx.dataset_graphs)==16
    cases=[]
    began=time.monotonic()
    def ask(grade,typ,question):
        service.context=ConversationContext()
        started=time.monotonic()
        try:
            result=service.ask(question)
            rows=result.rows or []
            return {
                "grade":grade,"kind":typ,"question":question,
                "intent":result.intent.intent,
                "error":result.error,
                "row_count":len(rows),
                "answer_excerpt":result.answer_text[:180],
                "source_rows":sum(bool(SOURCE.fullmatch(str(r.get("graph","")))) for r in rows),
                "grades_seen":sorted({int(r["grade"]) for r in rows if str(r.get("grade","")).isdigit()}),
                "titles":[r.get("unit_title","") for r in rows] if typ=="list" else [],
                "counts":[int(r.get("count") or 0) for r in rows] if typ=="count" else [],
                "elapsed_ms":round((time.monotonic()-started)*1000),
            }
        except Exception as exc:
            return {
                "grade":grade,"kind":typ,"question":question,
                "error":f"{type(exc).__name__}: {exc}","row_count":0,
            }
    for grade,count in EXPECTED.items():
        for typ,q in [
            ("list",f"Liệt kê tất cả tên Unit lớp {grade}"),
            ("count",f"Có bao nhiêu Unit của lớp {grade}?"),
            ("unit_info",f"Unit 1 của lớp {grade} dạy về nội dung chính gì?"),
            ("vocabulary",f"Lấy 3 từ vựng lớp {grade}"),
        ]:
            record=ask(grade,typ,q)
            if record.get("error") is None:
                if typ=="list":
                    record["passed"]=(
                        record.get("intent")=="LIST_UNITS" and
                        record["row_count"]==count and
                        all(record["titles"]) and
                        record["source_rows"]==record["row_count"] and
                        record["grades_seen"]==[grade]
                    )
                elif typ=="count":
                    record["passed"]=(
                        record.get("intent")=="COUNT" and
                        sum(record["counts"])==count and
                        record["source_rows"]==record["row_count"] and
                        record["grades_seen"]==[grade]
                    )
                else:
                    record["passed"]=(
                        record["row_count"]>0
                        and record["source_rows"]==record["row_count"]
                        and record["grades_seen"]==[grade]
                    )
            else:record["passed"]=False
            cases.append(record)
            print("ACCEPT",grade,typ,"PASS" if record["passed"] else "FAIL",
                  "intent",record.get("intent"),
                  "rows",record.get("row_count"),
                  "error",record.get("error"),
                  "seconds",round(record.get("elapsed_ms",0)/1000,1),flush=True)
    report={
        "status":"PASS_ALL" if all(x["passed"] for x in cases) else "ISSUES_FOUND",
        "expected_grades":list(EXPECTED),
        "expected_units":sum(EXPECTED.values()),
        "cases":len(cases),
        "passed":sum(x["passed"] for x in cases),
        "failed":sum(not x["passed"] for x in cases),
        "runtime_seconds":round(time.monotonic()-began,1),
        "failures":[x for x in cases if not x["passed"]],
        "all_results":cases,
    }
    OUTPUT.parent.mkdir(parents=True,exist_ok=True)
    pending=OUTPUT.with_suffix(".pending")
    pending.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    pending.replace(OUTPUT)
    print("ACCEPTANCE_SUMMARY",report["status"],report["passed"],"/",len(cases),flush=True)


if __name__=="__main__":
    run()
