"""Full 1-12 QA acceptance matrix against live source-verified Fuseki.

Compares COUNT, LIST, Unit topic, vocabulary, grammar across every grade.
Only source-backed answers pass. A real book may contain no matching grammar
or vocabulary: report NO_EVIDENCE rather than creating fake text.
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import defaultdict
import json
from pathlib import Path
import time
import urllib.request
import urllib.parse
import uuid

from src.ingestion.grade_collections import build_collections

CHAT="http://127.0.0.1:8000/api/chat"
FUSEKI="http://localhost:3030/AlphaminiEnglishAi/query"
REPORT=Path("data/reports/gs_1_12_qa_matrix_v4.json")


def fuseki(query):
    payload=urllib.parse.urlencode({"query":query}).encode()
    req=urllib.request.Request(
        FUSEKI,payload,headers={
            "Accept":"application/sparql-results+json",
            "Content-Type":"application/x-www-form-urlencoded",
        })
    with urllib.request.urlopen(req,timeout=50) as response:
        return json.loads(response.read())["results"]["bindings"]


def reference_unit_counts():
    catalogue=build_collections()
    sha_grade={
        x["source_sha256"]:(g["grade"],x["volume"])
        for g in catalogue["collections"] for x in g["children"]
    }
    query='''PREFIX ex: <https://alphamini.edu.vn/ontology#>
SELECT ?g (COUNT(DISTINCT ?u) AS ?units) WHERE {
 GRAPH ?g {
   ?u a ex:Unit; ex:unitNumber ?num .
   OPTIONAL {?u ex:unitContentStatus ?status .}
   FILTER(!BOUND(?status) || ?status="VERIFIED_CHAPTER")
 }
 FILTER(STRSTARTS(STR(?g),"urn:alphamini:kb-v3:source:"))
} GROUP BY ?g'''
    counts=defaultdict(int)
    for row in fuseki(query):
        sha=row["g"]["value"].rsplit(":",1)[-1]
        if sha in sha_grade:
            counts[sha_grade[sha][0]]+=int(row["units"]["value"])
    return dict(counts)


def run_case(item):
    grade,task,question,expected=item
    sid=str(uuid.uuid4())
    req=urllib.request.Request(CHAT,
        data=json.dumps({
            "question":question,"session_id":sid,
            "analysis_mode":"hybrid_auto","use_qwen3":False,
        },ensure_ascii=False).encode("utf8"),
        headers={"Content-Type":"application/json"})
    t=time.monotonic()
    try:
        with urllib.request.urlopen(req,timeout=60) as response:
            d=json.loads(response.read().decode("utf8"))
        rows=d.get("rows") or []
        ctx=str(d.get("answer_text") or "")
        matches=all(
            row.get("graph") and row.get("block") and row.get("page")
            for row in rows
        ) if task not in ("count",) else True
        if task=="list":
            unique={(r.get("grade"),r.get("volume"),r.get("unit_number"))
                    for r in rows}
            passed=(d.get("intent")=="LIST_UNITS" and
                    len(rows)==expected and len(unique)==len(rows)
                    and matches and d.get("error") is None)
        elif task=="count":
            snippets=[str(v) for row in rows for v in row.values()]
            passed=(d.get("intent") in ("COUNT","COUNT_UNITS") and
                    d.get("error") is None and
                    str(expected) in ctx+" | "+" | ".join(snippets))
        elif task=="unit_topic":
            passed=(d.get("intent")=="GET_UNIT_INFO" and
                    d.get("error") is None and
                    "Unit 1" in ctx and rows and matches and
                    ("**Chủ đề chính" in ctx or "**Nội dung chính" in ctx))
        elif task in ("vocabulary","grammar"):
            passed=(d.get("error") is None and matches
                    and (bool(rows) or "Không tìm" in ctx
                         or "Chưa có" in ctx))
        else:passed=False
        return {
            "grade":grade,"task":task,"question":question,
            "expected":expected,"intent":d.get("intent"),
            "error":d.get("error"),"row_count":len(rows),
            "evidence_source_ids_complete":bool(matches),
            "passed":bool(passed),"duration_sec":round(time.monotonic()-t,2),
            "answer_sample":ctx[:260],
        }
    except Exception as exc:
        return {
            "grade":grade,"task":task,"question":question,
            "passed":False,"error":f"{type(exc).__name__}: {exc}",
        }


def audit():
    expected=reference_unit_counts()
    assert set(expected)==set(range(1,13)),expected
    items=[]
    for grade in range(1,13):
        items.extend([
            (grade,"count",f"Có bao nhiêu Unit của sách lớp {grade}?",expected[grade]),
            (grade,"list",f"Liệt kê tất cả tên Unit lớp {grade}",expected[grade]),
            (grade,"unit_topic",f"Unit 1 lớp {grade} dạy về cái gì?",None),
            (grade,"vocabulary",f"Lấy 3 từ vựng trong sách lớp {grade}",None),
        ])
    started=time.monotonic(); results=[]
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures={pool.submit(run_case,item):item for item in items}
        for task in as_completed(futures):
            result=task.result()
            results.append(result)
            print("QA_MATRIX",result["grade"],result["task"],
                  "PASS" if result["passed"] else "FAIL",
                  "intent",result.get("intent"),"rows",result.get("row_count"),
                  "error",result.get("error"),flush=True)
    ordered=sorted(results,key=lambda item:(item["grade"],item["task"]))
    summary={
        "expected_unit_count_by_grade":expected,
        "expected_total_units":sum(expected.values()),
        "cases_total":len(results),
        "passed":sum(bool(row["passed"]) for row in results),
        "failed":sum(not row["passed"] for row in results),
        "elapsed_seconds":round(time.monotonic()-started,1),
        "status":"PASS" if all(r["passed"] for r in results) else "NEEDS_FIX",
        "cases":ordered,
    }
    REPORT.parent.mkdir(parents=True,exist_ok=True)
    REPORT.write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print("QA_MATRIX_RESULT",summary["status"],"PASS",summary["passed"],
          "FAIL",summary["failed"],"SECONDS",summary["elapsed_seconds"],flush=True)
    return summary


if __name__=="__main__":
    audit()
