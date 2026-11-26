"""HTTP QA acceptance: glossary meaning, pronunciation, bilingual usage, sources.

Runs against the active local Web port, using isolated QA v3. No mutation
of production RDF or source PDFs, and no synthetic answer fallbacks.
"""
from __future__ import annotations

import argparse
import json
import uuid
from pathlib import Path
from urllib.request import Request, urlopen

CASES = [
    {
        "question": "Từ book có nghĩa và giao tiếp là gì",
        "intent": "GET_WORD_ENTRY",
        "contains": ["quyển sách", "/bʊk/", "May I open the book?",
                     "Em có thể mở sách được không?"],
        "min_rows": 9, "graphs": 2,
    },
    {
        "question": "Từ book có nghĩa và cách phát âm là gì?",
        "intent": "GET_WORD_ENTRY",
        "contains": ["quyển sách", "/bʊk/"],
        "min_rows": 6, "graphs": 2,
    },
    {
        "question": "Phiên âm của book là gì?",
        "intent": "GET_WORD_PRONUNCIATION",
        "contains": ["/bʊk/"],
        "min_rows": 6, "graphs": 2,
    },
    {
        "question": "Từ cat nghĩa là gì?",
        "intent": "GET_WORD_MEANING",
        "contains": ["con mèo"],
        "min_rows": 6,
    },
    {
        "question": "Từ book lớp 3 tập 1 có nghĩa và cách đọc là gì?",
        "intent": "GET_WORD_ENTRY",
        "contains": ["quyển sách", "/bʊk/", "Lớp 3, tập 1"],
        "min_rows": 3, "graphs": 1,
    },
    {
        "question": "Từ book lớp 5 tập 2 có nghĩa là gì?",
        "intent": "GET_WORD_MEANING",
        "contains": ["Không tìm thấy mục từ", "Không tự tạo nghĩa"],
        "min_rows": 0, "max_rows": 0, "graphs": 1,
        "error": "glossary_entry_not_verified",
    },
    {
        "question": "Từ activity phát âm như thế nào?",
        "intent": "GET_WORD_PRONUNCIATION",
        "contains": ["Phiên âm trong bảng từ vựng", "cần đối chiếu hình PDF"],
        "min_rows": 3, "graphs": 1,
    },
    {
        "question": 'Từ "book" xuất hiện ở những trang nào trong các sách Global Success lớp 1 đến lớp 5?',
        "intent": "FIND_WORD_OCCURRENCES",
        "contains": ["Lớp 3, tập 1: trang"],
        "min_rows": 30,
    },
    {
        "question": "Tất cả những lần xuất hiện của từ book có cùng một nghĩa không? Dẫn chứng theo ngữ cảnh.",
        "intent": "COMPARE_WORD_SENSE",
        "contains": ["CHƯA THỂ XÁC NHẬN"],
        "min_rows": 30,
    },
]


def run(url: str):
    cases = []
    for spec in CASES:
        request = Request(
            url.rstrip("/") + "/api/chat",
            data=json.dumps({"question": spec["question"], "session_id": uuid.uuid4().hex},
                            ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request, timeout=75) as response:
            body = json.load(response)
        answer = body.get("answer_text") or ""
        rows = body.get("rows") or []
        graphs = body.get("graphs") or []
        exact = all(value.casefold() in answer.casefold() for value in spec["contains"])
        expected_error = spec.get("error")
        passed = (
            body.get("intent") == spec["intent"]
            and body.get("qa_backend") == "v3-read-only"
            and body.get("error") == expected_error
            and len(rows) >= spec["min_rows"]
            and len(rows) <= spec.get("max_rows", 100000)
            and (spec.get("graphs") is None or len(graphs) == spec["graphs"])
            and exact
            and (not rows or body.get("evidence") or body.get("sparql_query"))
        )
        item = {"question": spec["question"], "intent": body.get("intent"),
                "backend": body.get("qa_backend"),
                "rows": len(rows), "graphs": len(graphs),
                "query_available": bool(body.get("sparql_query")),
                "evidence_count": len(body.get("evidence") or []),
                "error": body.get("error"), "required_found": exact,
                "passed": passed, "answer_excerpt": answer[:500]}
        cases.append(item)
        print(json.dumps(item, ensure_ascii=False), flush=True)
    return {"passed": all(item["passed"] for item in cases), "cases": cases,
            "endpoint": url, "production_published": False}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://127.0.0.1:8000")
    p.add_argument("--report", type=Path,
                   default=Path("data/reports/qa_web_glossary_e2e_latest.json"))
    args = p.parse_args()
    report = run(args.url)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n",
                           encoding="utf-8")
    print(f"HTTP_GLOSSARY_PASS={report['passed']} cases={len(report['cases'])}")
    print("REPORT", args.report)
    return 0 if report["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
