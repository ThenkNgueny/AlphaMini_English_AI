"""Fail-closed AlphaMini OCR + Gold + QA + Ontology release readiness.

Read-only to registered PDF/canonical/dataset/Fuseki. Never turns Silver
benchmark or machine proof into teacher Gold; CI exits nonzero on --strict.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
REPORT=ROOT/"data/reports/qa/integrated_release_gate_v1.json"
OCR=ROOT/"data/reports/ocr_acceptance_v1/acceptance_gate.json"
BENCH=ROOT/"data/reports/qa/competency_three_arm_source_corrected_v7.json"
ONTO=ROOT/"data/reports/qa/evidence_reasoner_isolated_smoke_v1.json"
FIXTURE=ROOT/"data/qa_eval/competency_gold_candidates_v1.json"
ABLATION=ROOT/"data/reports/qa/ontology_ablation_readiness_v2.json"
from scripts.release_gold_evidence_v1 import inspect_live
from scripts.score_ocr_gold_review_v1 import evaluate as evaluate_live_ocr


def _read(path:Path) -> dict:
    if not path.is_file():
        raise FileNotFoundError(f"REQUIRED_EVIDENCE_MISSING:{path}")
    return json.loads(path.read_text("utf8"))


def assess(ocr:dict, bench:dict, ontology:dict, fixture_sha:str, ablation:dict|None=None,
           gold_evidence:dict|None=None) ->dict:
    b=bench.get("metrics") or {}
    rows=bench.get("cases") or {}
    ids=bench.get("selected_case_ids") or []
    source=ontology.get("sources") or []
    certified_gold=(gold_evidence or {}).get("gold") or {}
    completed_gold_ablation=(gold_evidence or {}).get("ablation") or {}
    qa_matched=(bench.get("fixture_sha256")==fixture_sha and
        bench.get("same_cases_all_modes") is True and
        len(ids)==28 and len(set(ids))==28 and
        all([x.get("id") for x in rows.get(m,[])]==ids for m in ("kb","rag","hybrid")) and
        all((b.get(m) or {}).get("total")==28 for m in ("kb","rag","hybrid")))
    checks={
      "ocr_all_pdf_hashes_match":ocr.get("checks",{}).get("all_original_pdf_SHA_unchanged") is True,
      "ocr_95_gold_anchors_human_verified":ocr.get("checks",{}).get("p2_all_95_attested_against_original_PDF") is True,
      "ocr_warning_dispositions_complete":ocr.get("checks",{}).get("p3_all_7562_and_20724_quality_independently_dispositioned") is True,
      "ocr_192_groundtruth_human_verified":ocr.get("checks",{}).get("p4_all_192_have_independent_reference_text") is True,
      "ocr_CER_target_met":ocr.get("checks",{}).get("p4_CER_at_most_1_percent") is True,
      "ocr_WER_target_met":ocr.get("checks",{}).get("p4_WER_at_most_2_percent") is True,
      "qa_three_arm_fair_source_contract_run":qa_matched,
      "qa_gold_reference_approved":certified_gold.get("approved") is True,
      "ontology_16_sources_machine_proof_valid":(
        len(source)==16 and all(s.get("status")=="READ_ONLY_PROOFS_VERIFIED"
        and s.get("proofs_verified")==s.get("shadow_inferred_triples")
        for s in source)
      ),
      "ontology_isolated_gold_ablation_approved":(
          certified_gold.get("approved") is True
          and completed_gold_ablation.get("approved") is True
      ),
    }
    accepted=all(checks.values())
    return {"schema_version":1,"status":"RELEASE_READY" if accepted else "RELEASE_BLOCKED",
            "checks":checks,"passed":sum(checks.values()),"total":len(checks),
            "blocked_reasons":[k for k,v in checks.items() if not v],
            "qa_silver_metrics":b,
            "warnings":"Machine OCR/source/hash, Silver and proof integrity are not human Gold.",
            "production_publish_authorized":accepted}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,default=REPORT)
    parser.add_argument("--strict",action="store_true",help="exit 1 if not release-ready")
    args=parser.parse_args()
    ablation=_read(ABLATION) if ABLATION.is_file() else None
    verified_gold=inspect_live()
    report=assess(evaluate_live_ocr(),_read(BENCH),_read(ONTO),
                  hashlib.sha256(FIXTURE.read_bytes()).hexdigest(),ablation,
                  gold_evidence=verified_gold)
    report["gold_reference_evidence"]={k:v for k,v in verified_gold["gold"].items()
                                       if k!="case_ids"}
    report["ontology_gold_ablation_evidence"]=verified_gold["ablation"]
    args.out.parent.mkdir(parents=True,exist_ok=True)
    pending=args.out.with_suffix(".pending")
    pending.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n","utf8")
    pending.replace(args.out)
    print(json.dumps({"status":report["status"],"passed":report["passed"],
                     "total":report["total"],"blocked_reasons":report["blocked_reasons"]},ensure_ascii=False))
    if args.strict and report["status"]!="RELEASE_READY":
        raise SystemExit(1)
if __name__=="__main__":
    main()
