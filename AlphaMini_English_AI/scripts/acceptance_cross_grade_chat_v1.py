"""Read-only live Fuseki acceptance of grounded cross-grade Chat comparisons."""
from __future__ import annotations

import json
from pathlib import Path
import time

from src.web.qa_backend_v3 import create_web_qa
from src.question_answering.service import ConversationContext
from src.question_answering.cross_grade_query_v1 import parse_cross_grade_request

OUT=Path("data/reports/gs_1_12_cross_grade_chat_acceptance_v1.json")
CASES=[
    ("Các Unit nào trùng tên giữa các lớp?", "SAME_PRINTED_UNIT_TITLE"),
    ("Các Unit lớp 1-12 nào dạy cùng chủ đề?", "SHARED_PRINTED_TITLE_KEYWORDS"),
    ("Từ 'school' xuất hiện trong những lớp nào?", "WORD_ACROSS_GRADES"),
    ("Mẫu câu nào trùng nhau giữa các lớp?", "SAME_PRINTED_SENTENCE_PATTERN"),
    ("Ngữ pháp nào giống nhau ở các lớp?", "SAME_PRINTED_GRAMMAR"),
    ("12 lớp liên kết như thế nào?", "LINK_COVERAGE"),
]


def run():
    service=create_web_qa(ConversationContext()).service
    service.analysis_mode="kb_only"
    seen=[]
    for question,kind in CASES:
        assert parse_cross_grade_request(question).kind==kind
        service.context=ConversationContext()
        start=time.monotonic()
        result=service.ask(question)
        rows=result.rows or []
        titles_or_scopes=(
            "12 khối lớp" in result.answer_text
            if kind=="LINK_COVERAGE" else
            len(rows)>0)
        valid=(
            result.error is None and
            result.intent.intent=="COMPARE_CROSS_GRADE" and
            titles_or_scopes and
            all(str(row.get("graph") or "").startswith(
                "urn:alphamini:kb-v3:source:") for row in rows
                if "graph" in row)
        )
        current={
            "question":question,"kind":kind,"passed":valid,
            "intent":result.intent.intent,"error":result.error,
            "rows":len(rows),"excerpt":result.answer_text[:500],
            "runtime_sec":round(time.monotonic()-start,2),
        }
        seen.append(current)
        print("CROSS_GRADE_CHAT",kind,"PASS" if valid else "FAIL",
              "rows",len(rows),"error",result.error,flush=True)
    corpus=list(parse_cross_grade_request(q) for q in (
        "Liệt kê tất cả Unit lớp 12",
        "Unit 10 lớp 12 dạy nội dung chính gì?",
        "Lấy 5 từ vựng lớp 3",
    ))
    assert all(x is None for x in corpus), "Cross-grade parser stole normal QA"
    d={
       "status":"PASS" if all(c["passed"] for c in seen) else "FAIL",
       "cases":len(seen),"passed":sum(c["passed"] for c in seen),
       "failed":sum(not c["passed"] for c in seen),
       "manual_word_sense_approval_complete":False,
       "results":seen,
    }
    OUT.parent.mkdir(parents=True,exist_ok=True)
    OUT.write_text(json.dumps(d,ensure_ascii=False,indent=2)+"\n","utf8")
    if d["failed"]:
        raise RuntimeError("Live cross-grade Chat QA failed")
    return d


if __name__=="__main__":
    run()
