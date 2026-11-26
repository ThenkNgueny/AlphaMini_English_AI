"""Broad deterministic bilingual NLP QA regression against isolated Fuseki.

240 page-content tests: 15 different source pages from EACH of eight PDF
books, in EN and VI. Pages are selected strictly from stored Dataset JSON
before any QA call, stratified across each complete book. This is a
machine-generated regression sweep, NOT a human-reviewed gold benchmark.
User-facing acceptance remains blocked on independent gold QA approval.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.ingestion.grade_collections import build_collections
from src.kb.fuseki_client import FusekiClient
from src.question_answering.grade_collection_scope import build_v3_graph_index
from src.question_answering.service import QAService
from scripts.qa_gold_acceptance_v3 import source_rdf_revisions
from scripts.primary_v3_readonly import require_primary_read_only as require_isolated, SOURCE_URI_PREFIX


def select_stratified_pages(folder:Path, per_book:int=15)->list[int]:
    if per_book<1:
        raise ValueError("per_book must be positive")
    data=json.loads((Path(folder)/"dataset.json").read_text(encoding="utf-8"))
    eligible=sorted(
        p["page_number"] for p in data["pages"]
        if p["blocks"] and p["page_number"]>=10
    )
    if len(eligible)<per_book:
        raise ValueError(f"Not enough actual content pages in {folder}")
    return [eligible[min(len(eligible)-1,(2*i+1)*len(eligible)//(2*per_book))]
            for i in range(per_book)]


def run(*,endpoint="http://127.0.0.1:3030",dataset="AlphaminiEnglishAi",
        per_book=15)->dict:
    require_isolated(endpoint,dataset)
    catalog=build_collections()
    sources={
        b["source_sha256"]:(g["grade"],b["volume"],
                             Path("data/datasets")/b["dataset_id"])
        for g in catalog["collections"] for b in g["children"]
    }
    if len(sources)!=8 or any(b["missing_pages"] for g in catalog["collections"]
                              for b in g["children"]):
        raise ValueError("Full 8 PDF/630 pages required for page QA sweep")
    revisions=source_rdf_revisions(sources)
    client=FusekiClient(endpoint=endpoint,dataset=dataset,timeout=90)
    if not client.ping():
        raise ConnectionError("Primary Fuseki localhost:3030 not running")
    present={r["g"]["value"] for r in client.query(
        "SELECT DISTINCT ?g WHERE { GRAPH ?g { ?s ?p ?o } }"
    )["results"]["bindings"]}
    if {SOURCE_URI_PREFIX+s for s in sources}-present:
        raise ValueError("A source graph is absent from isolated Fuseki")
    for sha,state in revisions.items():
        if client.count_triples(SOURCE_URI_PREFIX+sha)!=state["rdf_triples"]:
            raise ValueError("Staging graph source revision mismatch: "+sha)
    index=build_v3_graph_index(catalog)
    cases=[]
    for sha,(grade,volume,folder) in sorted(sources.items()):
        for page in select_stratified_pages(folder,per_book=per_book):
            for lang in ("en","vi"):
                question=(
                    f"What is on page {page} in grade {grade} volume {volume}?"
                    if lang=="en" else
                    f"Nội dung trang {page} trong sách lớp {grade} tập {volume} là gì?"
                )
                try:
                    qa=QAService(fuseki_client=client,graphs=[])
                    qa._index=index
                    answer=qa.ask(question)
                    scoped={g for g in answer.graphs if g.startswith(SOURCE_URI_PREFIX)}
                    checks={
                        "intended_intent":answer.intent.intent=="GET_PAGE_CONTENT",
                        "book_scope":scoped=={SOURCE_URI_PREFIX+sha},
                        "answer_has_rows":bool(answer.rows),
                        "no_runtime_error":answer.error is None,
                        "verification_complete":bool(
                            answer.verification and answer.verification.complete
                        ),
                        "verification_faithful":bool(
                            answer.verification and answer.verification.faithful
                        ),
                        "source_page_cited":str(page) in answer.answer_text,
                    }
                    failures=[k for k,v in checks.items() if not v]
                    issue_codes=answer.verification.issue_codes if answer.verification else []
                except Exception as exc:
                    failures=["EXCEPTION"]
                    issue_codes=[type(exc).__name__]
                    checks={"exception":str(exc)[:300]}
                cases.append({
                    "dataset_id":folder.name,"source_sha256":sha,
                    "grade":grade,"volume":volume,"page":page,"language":lang,
                    "question":question,"passed":not failures,
                    "failed_checks":failures,"issue_codes":issue_codes,
                    "checks":checks,
                })
    return {
        "status":"PASS" if all(c["passed"] for c in cases) else "FAIL",
        "environment":"ISOLATED_FUSEKI_3030",
        "source_graphs_checked":len(sources),"page_coverage":630,
        "qa_gold_independently_approved":False,
        "evaluation_level":"AUTOMATED_SOURCE_SAMPLING_NOT_HUMAN_GOLD",
        "cases":cases,"cases_run":len(cases),
        "passed":sum(c["passed"] for c in cases),
        "failed":sum(not c["passed"] for c in cases),
        "production_modified":False,
    }


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--per-book",type=int,default=15)
    p.add_argument("--report",type=Path,
                   default=Path("data/reports/qa_v3_bilingual_page_sweep.json"))
    args=p.parse_args()
    result=run(per_book=args.per_book)
    args.report.parent.mkdir(parents=True,exist_ok=True)
    args.report.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({k:v for k,v in result.items() if k!="cases"},ensure_ascii=False))
    errors=[c for c in result["cases"] if not c["passed"]]
    print(json.dumps(errors[:10],ensure_ascii=False))
    return 0 if result["status"]=="PASS" else 2


if __name__=="__main__":
    raise SystemExit(main())
