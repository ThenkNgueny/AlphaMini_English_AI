"""Read-only diagnosis of matched KB/RAG/Hybrid Silver results.

No invented benchmark, no Gold/accuracy claims, no production mutation.
Emits per-case grounded routing hypotheses and reproducible review queues.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
from pathlib import Path
import json
from scripts.freeze_silver_benchmark_v2 import check, ROOT

MODES=("kb","rag","hybrid")
DEFAULT=ROOT/"data/reports/qa/competency_silver_diagnostics_v3.json"

def classify(case: dict) -> str:
    if case.get("error"):
        return "EXECUTION_ERROR"
    if case.get("http_or_query_ok") is False:
        return "TRANSPORT_OR_QUERY_FAILURE"
    if case.get("source_ok") is False:
        return "SOURCE_PROVENANCE_FAILURE"
    if case.get("measure") == "SILVER_ABSTENTION_SAFETY":
        return "ABSTENTION_CONTRACT"
    if int(case.get("returned_rows") or 0) == 0:
        return "ZERO_SOURCE_RESULTS"
    facets=case.get("facet_results") or {}
    if facets and any(v is False for v in facets.values()):
        return "FACET_OR_CITATION_INCOMPLETE"
    if case.get("answer_text_coverage_proxy") is False:
        return "SOURCE_TEXT_PROXY_MISS"
    if case.get("verdict") == "PASS":
        return "SILVER_PASS"
    return "OTHER_SILVER_FAILURE"

def diagnose(reports: dict) -> dict:
    lock=check(reports)  # Refuses unmatched data/ontology/source/rubric.
    cases={mode:{c["id"]: c for c in reports[mode]["cases"]} for mode in MODES}
    ids=[c["id"] for c in reports["kb"]["cases"]]
    rows=[]
    summary={}
    for mode in MODES:
        subset=[c for c in reports[mode]["cases"] if c.get("verdict")!="PASS"]
        summary[mode]={
            "total":len(ids),
            "pass":len(ids)-len(subset),
            "fail":len(subset),
            "zero_rows":sum(int(c.get("returned_rows") or 0)==0 for c in reports[mode]["cases"]),
            "failure_categories":dict(sorted(Counter(classify(c) for c in subset).items())),
            "fail_by_cq":dict(sorted(Counter(c["cq_id"] for c in subset).items())),
        }
    for cid in ids:
        c={m:cases[m][cid] for m in MODES}
        if all(c[m].get("verdict")=="PASS" for m in MODES):
            continue
        recommendation=(
            "CHECK_RAG_INDEX_SOURCE_SCOPE_AND_RETRIEVAL_API"
            if c["rag"].get("verdict")!="PASS" and int(c["rag"].get("returned_rows") or 0)==0
            and c["kb"].get("verdict")=="PASS"
            else "CHECK_SHARED_KB_AND_HYBRID_CQ_SUPPORT"
            if c["kb"].get("verdict")!="PASS" and c["hybrid"].get("verdict")!="PASS"
            else "REVIEW_SOURCE_ANCHORS_AND_EXPECTED_FACETS"
        )
        rows.append({
            "case_id":cid,"cq_id":c["kb"]["cq_id"],"grade":c["kb"]["grade"],
            "language":c["kb"]["language"],
            "mode_results":{m:{"verdict":c[m].get("verdict"),
                              "returned_rows":c[m].get("returned_rows"),
                              "anchor_hits":c[m].get("source_anchor_hits"),
                              "classification":classify(c[m]),
                              "duration_ms":c[m].get("duration_ms")} for m in MODES},
            "suggested_investigation":recommendation
        })
    return {
        "schema_version":3,
        "status":"MATCHED_SILVER_DIAGNOSTICS_NOT_GOLD",
        "case_count":len(ids),
        "locked_benchmark_status":lock["status"],
        "rubric_version":lock["rubric_version"],
        "source_inventory_sha256":lock["source_inventory_sha256"],
        "ontology_sha256":lock["ontology_sha256_unchanged_across_arms"],
        "summary":summary,"review_queue":rows,
        "limitations":[
          "A zero-row count is an observation, not proof the RAG index is absent or stale.",
          "Silver results measure source contract, not expert semantic answer accuracy.",
          "Requires live read-only index inspection before asserting an underlying root cause.",
        ],
        "production_changed":False
    }

def main()->int:
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,default=DEFAULT)
    args=parser.parse_args()
    paths={m:ROOT/f"data/reports/qa/competency_v2_final_{m}_28.json" for m in MODES}
    result=diagnose({m:json.loads(paths[m].read_text("utf8")) for m in MODES})
    args.out.parent.mkdir(parents=True,exist_ok=True)
    temp=args.out.with_suffix(".json.pending")
    temp.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n","utf8")
    temp.replace(args.out)
    print(json.dumps({"status":result["status"],"summary":result["summary"],
                     "queued":len(result["review_queue"]),"report":str(args.out)},ensure_ascii=False))
    return 0
if __name__=="__main__":
    raise SystemExit(main())
