"""Reproduce the user's three screenshot questions through the actual FastAPI.

Uses local HTTP only; does not write RDF/Fuseki. Can target either a fresh
test web port 8001 or the user's main web UI port 8000 after restart.
"""
from __future__ import annotations

import argparse
import json
import uuid
from pathlib import Path
from urllib.request import Request, urlopen

CASES = [
    ("Liệt kê tất cả từ vựng ở trang 38, lớp 2, tập 1.", "GET_VOCAB"),
    ("Trang 8 của sách Tiếng Anh lớp 5 tập 2 có những đoạn hội thoại nào?", "GET_DIALOGUE"),
    ('Tất cả những lần xuất hiện của từ "book" trong bộ sách có cùng một nghĩa không? Hãy dẫn chứng theo ngữ cảnh.', "COMPARE_WORD_SENSE"),
]


def request_api(root:str):
    cases=[]
    for question,intent in CASES:
        request=Request(
            root.rstrip("/")+"/api/chat",
            data=json.dumps({"question":question, "session_id":uuid.uuid4().hex},
                            ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type":"application/json"},
            method="POST",
        )
        with urlopen(request,timeout=90) as response:
            payload=json.load(response)
        case={
            "question":question,
            "expected_intent":intent,
            "actual_intent":payload.get("intent"),
            "qa_backend":payload.get("qa_backend"),
            "row_count":len(payload.get("rows") or []),
            "graph_count":len(payload.get("graphs") or []),
            "answer_excerpt":payload.get("answer_text","")[:1100],
            "error":payload.get("error"),
            "passed":(
                payload.get("intent")==intent
                and payload.get("qa_backend")=="v3-read-only"
                and len(payload.get("rows") or [])>0
                and not payload.get("error")
            ),
        }
        cases.append(case)
        print(json.dumps(case,ensure_ascii=False),flush=True)
    return {"backend_url":root,"all_passed":all(x["passed"] for x in cases),
            "cases":cases,"production_modified":False}


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--url",default="http://127.0.0.1:8001")
    p.add_argument("--report",type=Path,default=Path("data/reports/qa_web_api_http_retest_v3.json"))
    args=p.parse_args()
    report=request_api(args.url)
    args.report.parent.mkdir(parents=True,exist_ok=True)
    args.report.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return 0 if report["all_passed"] else 2


if __name__=="__main__":
    raise SystemExit(main())
