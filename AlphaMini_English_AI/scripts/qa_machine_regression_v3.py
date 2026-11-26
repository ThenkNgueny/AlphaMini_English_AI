"""Experimental 256-case QA regression against read-only primary Fuseki.

Uses unreviewed, automatically extracted source-backed examples. A PASS here
NEVER substitutes for independent gold QA or human Word Sense validation.
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path

from src.ingestion.grade_collections import build_collections
from src.kb.fuseki_client import FusekiClient
from src.question_answering.grade_collection_scope import build_v3_graph_index
from src.question_answering.service import QAService
from scripts.primary_v3_readonly import require_primary_read_only as require_isolated, SOURCE_URI_PREFIX


def run(*,draft:Path=Path("data/reports/v3_qa_review_draft.json"),
        endpoint="http://127.0.0.1:3030",dataset="AlphaminiEnglishAi",
        max_cases:int|None=None)->dict:
    require_isolated(endpoint,dataset)
    cases=json.loads(draft.read_text(encoding="utf-8"))["cases"]
    if max_cases is not None:
        cases=cases[:max_cases]
    client=FusekiClient(endpoint=endpoint,dataset=dataset,timeout=60)
    if not client.ping():
        raise ConnectionError("Primary Fuseki is not reachable")
    inventory=client.query("SELECT DISTINCT ?g WHERE { GRAPH ?g { ?s ?p ?o } }")
    published={x["g"]["value"] for x in inventory["results"]["bindings"]}
    index=build_v3_graph_index(build_collections())
    index.dataset_graphs=[g for g in index.dataset_graphs if g in published]
    index.dataset_books={g:bs for g,bs in index.dataset_books.items() if g in published}
    index.books=[b for bs in index.dataset_books.values() for b in bs]
    index.pages={g:values for g,values in index.pages.items() if g in published}
    result=[]
    for i,case in enumerate(cases,1):
        qa=QAService(fuseki_client=client,graphs=[])
        qa._index=index
        answer=qa.ask(case["question"])
        target=SOURCE_URI_PREFIX+case["source_sha256"]
        selected={g for g in answer.graphs if g.startswith(SOURCE_URI_PREFIX)}
        expected_empty=case["expected_empty"]
        absent_words=("không có","chưa có","chua co","không tìm thấy","not found",
                      "not available","no data","no results","does not contain",
                      "outside","không tồn tại","chưa tìm thấy")
        text=answer.answer_text.casefold()
        actual={
            "intent":answer.intent.intent==case["intent"],
            "exact_book_scope":not selected-{target},
            "right_page_cited":bool(re.search(rf"\b{case['page']}\b",answer.answer_text)),
            "nonempty_expected":(
                (not answer.rows and any(s in text for s in absent_words))
                if expected_empty else bool(answer.rows)),
            "expected_fact_literal":(True if expected_empty else
                 any(" ".join(t.casefold().split()) in " ".join(text.split())
                     for t in case["expected_text"])),
            "error_free":answer.error is None,
        }
        result.append({
            "id":case["id"],"grade":case["grade"],"volume":case["volume"],
            "language":case["language"],"intent":case["intent"],
            "page":case["page"],"question":case["question"],
            "checks":actual,"passed":all(actual.values()),
            "rows":len(answer.rows),"error":answer.error,
            "answer_preview":answer.answer_text[:240],
            "graphs":sorted(selected),
        })
        if i%32==0:
            print(json.dumps({"processed":i,"pass":sum(x["passed"] for x in result)}),flush=True)
    return {
        "status":"UNREVIEWED_QA_REGRESSION_NOT_GOLD",
        "case_count":len(result),"passed":sum(x["passed"] for x in result),
        "source_graphs_loaded":len(index.dataset_graphs),
        "failures_by_check":{k:sum(not x["checks"][k] for x in result)
                             for k in result[0]["checks"]} if result else {},
        "by_grade":{str(g):{"total":sum(x["grade"]==g for x in result),
                           "passed":sum(x["grade"]==g and x["passed"] for x in result)}
                    for g in sorted({x["grade"] for x in result})},
        "real_human_gold_pass":False,"production_modified":False,"cases":result,
    }


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--max-cases",type=int)
    p.add_argument("--draft",type=Path,default=Path("data/reports/v3_qa_review_draft.json"))
    p.add_argument("--out",type=Path,default=Path("data/reports/v3_qa_256_machine_smoke.json"))
    a=p.parse_args()
    result=run(draft=a.draft,max_cases=a.max_cases)
    a.out.parent.mkdir(parents=True,exist_ok=True)
    a.out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({k:v for k,v in result.items() if k!="cases"},ensure_ascii=False))
    return 0 if result["passed"]==result["case_count"] else 2

if __name__=="__main__":
    raise SystemExit(main())
