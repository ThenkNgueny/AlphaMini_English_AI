"""Live end-to-end QA regressions from screenshot #2.

Read-only HTTP queries; all tests inspect semantic results and source scope.
"""
from __future__ import annotations

import argparse
import json
import uuid
from pathlib import Path
from urllib.request import Request, urlopen

CASES = [
    {
        "question": "Cho tôi biết các bài tập xuất hiện ở trang 20 sách Tiếng Anh lớp 4 tập 1.",
        "intent": "GET_EXERCISE",
        "required": ["Look, listen and repeat.", "Listen, point and say.", "Let's talk.", "block "],
        "min_rows": 3,
    },
    {
        "question": 'Từ "book" xuất hiện ở những trang nào trong các sách Global Success lớp 1 đến lớp 5? Hãy phân loại theo lớp, tập và trang.',
        "intent": "FIND_WORD_OCCURRENCES",
        "required": ["Lớp 3, tập 1: trang", "Lớp 5, tập 2: trang", "trang", "block nguồn"],
        "min_rows": 30,
    },
    {
        "question": "Ở những trang nào có từ book trong sách Global Success lớp 3 tập 1?",
        "intent": "FIND_WORD_OCCURRENCES",
        "required": ["Lớp 3, tập 1: trang"],
        "min_rows": 5,
        "max_graphs": 1,
    },
    {
        "question": "What pages does the word book appear on in grade 3 volume 2?",
        "intent": "FIND_WORD_OCCURRENCES",
        "required": ["Lớp 3, tập 2: trang"],
        "min_rows": 2,
        "max_graphs": 1,
    },
    {
        "question": "Hãy liệt kê các mẫu câu ở trang 20 lớp 4 tập 1.",
        "intent": "GET_SENTENCE",
        "required": ["What time do you get up?", "block "],
        "min_rows": 5,
        "max_graphs": 1,
    },
    {
        "question": "Trang 20 lớp 4 tập 1 có những hoạt động nào?",
        "intent": "GET_ACTIVITY",
        "required": ["Look, listen and repeat.", "Let's talk."],
        "min_rows": 3,
        "max_graphs": 1,
    },
    {
        "question": "Trang 8 lớp 5 tập 2 có những câu ngữ pháp nào?",
        "intent": "GET_GRAMMAR",
        "required": ["Did you swim yesterday?", "block "],
        "min_rows": 5,
        "max_graphs": 1,
    },
]


def run(base_url: str) -> dict:
    report = []
    for spec in CASES:
        request = Request(
            base_url.rstrip("/") + "/api/chat",
            data=json.dumps(
                {"question": spec["question"], "session_id": uuid.uuid4().hex},
                ensure_ascii=False
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST",
        )
        with urlopen(request, timeout=65) as response:
            data = json.load(response)
        answer = data.get("answer_text", "")
        row_count = len(data.get("rows") or [])
        graph_count = len(data.get("graphs") or [])
        required_match = {word: word in answer for word in spec["required"]}
        passed = (
            data.get("qa_backend") == "v3-read-only"
            and data.get("intent") == spec["intent"]
            and row_count >= spec["min_rows"]
            and (not spec.get("max_graphs") or graph_count <= spec["max_graphs"])
            and all(required_match.values())
            and not data.get("error")
        )
        info = {"question": spec["question"], "intent": data.get("intent"),
                "row_count": row_count, "graph_count": graph_count,
                "matched_expected_content": required_match,
                "answer_excerpt": answer[:1900],
                "error": data.get("error"), "passed": passed}
        report.append(info)
        print(json.dumps(info,ensure_ascii=False),flush=True)
    return {"all_passed": all(c["passed"] for c in report),
            "cases":report, "endpoint":base_url, "production_modified":False}


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--url",default="http://127.0.0.1:8000")
    p.add_argument("--report",type=Path,default=Path("data/reports/qa_web_new_screenshot_20261111.json"))
    args=p.parse_args()
    result=run(args.url)
    args.report.parent.mkdir(parents=True,exist_ok=True)
    args.report.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print("REPORT",args.report,"PASS",result["all_passed"])
    return 0 if result["all_passed"] else 2

if __name__=="__main__":
    raise SystemExit(main())
