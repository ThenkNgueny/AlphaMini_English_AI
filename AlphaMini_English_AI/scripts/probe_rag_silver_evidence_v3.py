"""Real API RAG-only Silver probe with native RAG evidence validated against Dataset.

Runs the same source-anchored CQ fixture as previous three-arm tests, in a
separate report. Never changes the original locked v2 score, does not call
OCR/Gold approval, and never writes production Fuseki.
"""
from __future__ import annotations
import argparse
import json
import tempfile
from pathlib import Path
from scripts.competency_gold_v1 import CANDIDATES,ROOT,select_bilingual_cases,source_issues
from scripts.competency_rubrics_v2 import score_case
from scripts.rag_silver_evidence_v3 import verified_rag_rows
from src.kb.source_coverage_v1 import current_coverage,coverage_scope

OUT=ROOT/"data/reports/qa/rag_evidence_silver_probe_v3.json"

def run(*, cq: str="CQ01", limit: int=2) -> dict:
    from fastapi.testclient import TestClient
    from src.web.app import app
    from src.web import db as webdb

    fixture=json.loads(CANDIDATES.read_text("utf8"))
    balanced=select_bilingual_cases(fixture["cases"],28)
    selected=(balanced if cq.upper()=="ALL" else [case for case in balanced if case["cq_id"]==cq])[:limit]
    if not selected:
        raise ValueError("CQ_MISSING_FROM_BALANCED_FIXTURE")
    reference=current_coverage()
    results=[]
    with tempfile.TemporaryDirectory() as scratch:
        prev=webdb.DEFAULT_DB_PATH
        webdb.DEFAULT_DB_PATH=Path(scratch)/"rag-silver-v3.sqlite"
        try:
            with TestClient(app) as client:
                for case in selected:
                    issues=source_issues(case)
                    if issues:
                        results.append({"id":case["id"],"status":"INVALID_SOURCE_CASE",
                                        "source_issues":issues})
                        continue
                    response=client.post("/api/chat",json={
                        "question":case["question"],"kb_enabled":False,
                        "rag_enabled":True,"ollama_enabled":False,
                    })
                    payload=response.json()
                    verified,meta=verified_rag_rows(payload)
                    score=score_case(case,{**payload,"rows":verified},
                                     http_status=response.status_code,source_ok=True,
                                     source_scope=coverage_scope(reference,grade=case["grade"],
                                           volume=case["volume"]))
                    results.append({
                        "id":case["id"],"cq_id":case["cq_id"],
                        "language":case["language"],"status_code":response.status_code,
                        "mode":payload.get("source_mode"),
                        "actual_api_kb_rows":len(payload.get("rows") or []),
                        "rag_source_anchors_verified":len(verified),
                        "rag_evidence_count":len(payload.get("evidence") or []),
                        "rag_telemetry":payload.get("rag_telemetry"),
                        "source_validation":meta,
                        "silver_verdict_using_rag_evidence":score["verdict"],
                        "facet_results":score["facet_results"],
                        "error":payload.get("error"),
                    })
        finally:
            webdb.DEFAULT_DB_PATH=prev
    return {"status":"LIVE_RAG_ONLY_EVIDENCE_SILVER_NOT_GOLD",
            "sample_strategy":"source_locked_balanced_28_filtered_by_cq",
            "cases":results,
            "no_gold_or_production_publish":True,
            "limitations":"Different data representation only; not independently reviewed correctness."}

def main():
    cli=argparse.ArgumentParser()
    cli.add_argument("--cq",default="CQ01")
    cli.add_argument("--limit",type=int,default=2)
    cli.add_argument("--out",type=Path,default=OUT)
    args=cli.parse_args()
    report=run(cq=args.cq,limit=args.limit)
    args.out.parent.mkdir(parents=True,exist_ok=True)
    stage=args.out.with_suffix(".json.pending")
    stage.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n","utf8")
    stage.replace(args.out)
    print(json.dumps({"status":report["status"],"cases":report["cases"]},
                     ensure_ascii=False)[:4000])
if __name__=="__main__":
    main()
