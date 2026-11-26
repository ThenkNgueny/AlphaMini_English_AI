"""Multi-grade, bilingual live NLP QA gate on isolated v3 Fuseki.

This is a deterministic smoke test of 8 physical source books, NOT a
substitute for the independently approved 200+ QA gold benchmark. Each
page is picked from source JSON before running QA, avoiding cherry-picking
only successful answers.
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


def choose_source_page(folder:Path)->int:
    """Fixed deterministic page choice; never use QA result for selection."""
    data=json.loads((folder/"dataset.json").read_text(encoding="utf-8"))
    eligible=sorted(p["page_number"] for p in data["pages"]
                    if p["blocks"] and p["page_number"]>=10)
    if not eligible:
        eligible=sorted(p["page_number"] for p in data["pages"] if p["blocks"])
    if not eligible:
        raise RuntimeError(f"No teaching/source text pages in {folder}")
    return min(eligible,key=lambda number:(abs(number-35),number))


def run(*,endpoint="http://127.0.0.1:3030",dataset="AlphaminiEnglishAi")->dict:
    require_isolated(endpoint,dataset)
    catalog=build_collections()
    sources={
        b["source_sha256"]:(g["grade"],b["volume"],
                            Path("data/datasets")/b["dataset_id"])
        for g in catalog["collections"] for b in g["children"]
    }
    if len(sources)!=8 or any(b["missing_pages"] for g in catalog["collections"]
                              for b in g["children"]):
        raise RuntimeError("The eight SHA datasets must have 630/630 pages before smoke test")
    source_versions=source_rdf_revisions(sources)
    client=FusekiClient(endpoint=endpoint,dataset=dataset,timeout=90)
    if not client.ping():
        raise ConnectionError("Primary Fuseki is not reachable")
    inventory=client.query("SELECT DISTINCT ?g WHERE { GRAPH ?g { ?s ?p ?o } }")
    present={row["g"]["value"] for row in inventory["results"]["bindings"]}
    expected={SOURCE_URI_PREFIX+sha for sha in sources}
    if not expected.issubset(present):
        raise RuntimeError("Not all eight source graphs are in isolated staging")
    for sha,version in source_versions.items():
        if client.count_triples(SOURCE_URI_PREFIX+sha)!=version["rdf_triples"]:
            raise RuntimeError(f"Source RDF count mismatch for {sha}")

    index=build_v3_graph_index(catalog)
    cases=[]
    for sha,(grade,volume,folder) in sorted(sources.items()):
        page=choose_source_page(folder)
        for lang in ("en","vi"):
            question=(
                f"What is on page {page} in grade {grade} volume {volume}?"
                if lang=="en" else
                f"Nội dung trang {page} trong sách lớp {grade} tập {volume} là gì?"
            )
            qa=QAService(fuseki_client=client,graphs=[])
            qa._index=index
            try:
                result=qa.ask(question)
                relevant={uri for uri in result.graphs if uri.startswith(SOURCE_URI_PREFIX)}
                checks={
                    "intent":result.intent.intent=="GET_PAGE_CONTENT",
                    "correct_source":relevant=={SOURCE_URI_PREFIX+sha},
                    "rows_found":bool(result.rows),
                    "error_free":result.error is None,
                    "complete":result.verification is not None and result.verification.complete,
                    "faithful":result.verification is not None and result.verification.faithful,
                    "source_page_cited":str(page) in result.answer_text,
                }
                cases.append({"grade":grade,"volume":volume,"lang":lang,
                              "page":page,"question":question,
                              "passed":all(checks.values()),"checks":checks,
                              "answer_preview":result.answer_text[:260],
                              "issues":result.verification.issue_codes if result.verification else []})
            except Exception as exc:
                cases.append({"grade":grade,"volume":volume,"lang":lang,
                              "page":page,"question":question,
                              "passed":False,"error":str(exc)})
    return {
        "environment":"ISOLATED_FUSEKI_3030",
        "source_graphs":len(source_versions),
        "pages_in_source":630,
        "qa_gold_independently_approved":False,
        "case_count":len(cases),
        "cases_passed":sum(c["passed"] for c in cases),
        "accepted_smoke":all(c["passed"] for c in cases),
        "production_modified":False,
        "cases":cases,
    }


def main()->int:
    p=argparse.ArgumentParser()
    p.add_argument("--report",type=Path,
                   default=Path("data/reports/qa_v3_multigrade_staging_smoke.json"))
    args=p.parse_args()
    outcome=run()
    args.report.parent.mkdir(parents=True,exist_ok=True)
    args.report.write_text(json.dumps(outcome,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({k:v for k,v in outcome.items() if k!="cases"},ensure_ascii=False))
    return 0 if outcome["accepted_smoke"] else 2


if __name__=="__main__":
    raise SystemExit(main())
