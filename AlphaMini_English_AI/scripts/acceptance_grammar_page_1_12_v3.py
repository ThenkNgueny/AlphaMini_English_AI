"""Source-backed grammar, sentence and page-content checks across grades 1–12."""
from __future__ import annotations
import json,os,time
from pathlib import Path
from src.web.qa_backend_v3 import create_web_qa
from src.question_answering.service import ConversationContext

OUTPUT=Path("data/reports/global_success_grammar_page_acceptance_1_12.json")


def run():
    os.environ["ALPHAMINI_UNIT_CONTEXT_QWEN"]="0"
    svc=create_web_qa(ConversationContext()).service
    svc.analysis_mode="kb_only"
    from src.ingestion.grade_collections import build_collections
    catalogue=build_collections()
    cases=[]
    for grade in range(1,13):
        questions=[
            ("page",f"Trang 10 trong sách lớp {grade} có nội dung gì?"),
            ("sentences",f"Lấy 2 mẫu câu lớp {grade}"),
        ]
        if grade>=3:
            questions.append(("grammar",f"Liệt kê 3 cấu trúc ngữ pháp lớp {grade}"))
        for kind,q in questions:
            svc.context=ConversationContext()
            t=time.monotonic()
            try:
                ans=svc.ask(q)
                rows=ans.rows or []
                expected_pdfs={
                    child["source_filename"]
                    for group in catalogue["collections"]
                    if group["grade"]==grade for child in group["children"]
                }
                if kind=="page":
                    # GET_PAGE_CONTENT deliberately has source URI/page/pdf
                    # schema, unlike typed vocabulary/grammar source rows.
                    wrong=[
                        x for x in rows
                        if x.get("pdf") not in expected_pdfs
                        or int(x.get("pageNum") or 0)!=10
                        or not str(x.get("uri","")).startswith(("urn:alphamini:source:", "https://alphamini.edu.vn/resource/"))
                    ]
                else:
                    wrong=[
                        x for x in rows
                        if str(x.get("grade"))!=str(grade)
                        or not str(x.get("graph","")).startswith(
                            "urn:alphamini:kb-v3:source:")
                    ]
                valid=(ans.error is None and len(rows)>0 and not wrong)
                item={
                    "grade":grade,"kind":kind,"question":q,"intent":ans.intent.intent,
                    "passed":valid,"error":ans.error,"rows":len(rows),
                    "unscoped_or_missing_source_rows":len(wrong),
                    "elapsed_ms":round((time.monotonic()-t)*1000),
                    "answer":(ans.answer_text or "")[:240],
                }
            except Exception as exc:
                item={"grade":grade,"kind":kind,"question":q,
                      "passed":False,"error":f"{type(exc).__name__}: {exc}","rows":0}
            cases.append(item)
            print("QA",grade,kind,"PASS" if item["passed"] else "FAIL",
                  item.get("intent"),item["rows"],item.get("error"),flush=True)
    output={
        "status":"PASS_ALL" if all(c["passed"] for c in cases) else "REVIEW_FAILURES",
        "cases":len(cases),"passed":sum(c["passed"] for c in cases),
        "failed":sum(not c["passed"] for c in cases),
        "failures":[c for c in cases if not c["passed"]],"details":cases,
    }
    OUTPUT.parent.mkdir(parents=True,exist_ok=True)
    tmp=OUTPUT.with_suffix(".pending")
    tmp.write_text(json.dumps(output,ensure_ascii=False,indent=2)+"\n","utf8")
    tmp.replace(OUTPUT)
    print("SUMMARY",output["status"],output["passed"],"/",len(cases),flush=True)


if __name__=="__main__":run()
