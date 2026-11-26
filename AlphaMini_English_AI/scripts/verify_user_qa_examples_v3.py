"""Live reproduction of the three screenshots against v3 staging Fuseki.

Read-only. Produces a reproducible report of intent/rows/source graphs and
answer excerpts. Never writes or reinitializes any knowledge graph.
"""
from __future__ import annotations

import json
from pathlib import Path
from src.question_answering.service import ConversationContext
from src.web.qa_backend_v3 import create_web_qa

CASES=[
    ("Liệt kê tất cả từ vựng ở trang 38, lớp 2, tập 1.", "GET_VOCAB"),
    ("Trang 8 của sách Tiếng Anh lớp 5 tập 2 có những đoạn hội thoại nào?", "GET_DIALOGUE"),
    ('Tất cả những lần xuất hiện của từ "book" trong bộ sách có cùng một nghĩa không? Hãy dẫn chứng theo ngữ cảnh.', "COMPARE_WORD_SENSE"),
]

def run():
    results=[]
    for question, expected_intent in CASES:
        selection = create_web_qa(ConversationContext())
        result = selection.service.ask(question)
        record={
            "question":question,"expected_intent":expected_intent,
            "actual_intent":result.intent.intent,
            "backend":selection.backend,
            "dataset":selection.dataset,
            "row_count":len(result.rows),
            "graph_count":len(result.graphs),
            "source_graphs":result.graphs[:10],
            "answer_excerpt":result.answer_text[:2200],
            "error":result.error,
            "passed":result.intent.intent==expected_intent
                     and len(result.rows)>0 and not result.error,
        }
        results.append(record)
        print(json.dumps({k:v for k,v in record.items() if k!="source_graphs"},
                         ensure_ascii=False),flush=True)
    report={"all_passed":all(x["passed"] for x in results),
            "cases":results,"production_modified":False}
    path=Path("data/reports/qa_web_screenshot_retest_20261111.json")
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print("REPORT:",path,"ALL_PASS:",report["all_passed"],flush=True)
    return 0 if report["all_passed"] else 2

if __name__=="__main__":
    raise SystemExit(run())
