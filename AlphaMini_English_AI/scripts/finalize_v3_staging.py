"""Deterministic v3 offline release candidate build (never production publish).

Default is read-only PLAN. --execute requires ALL 630 pages in their
original 8 SHA-256 Dataset JSONs, then:
  OWL/SHACL v3 -> source RDF per SHA -> SourceBlock exact readback ->
  lexical-form graph -> reviewer queues -> acceptance gate.
--staging is an obsolete flag and now FAILS CLOSED: the QA staging Dataset
was verified, backed up and retired; use approved primary sync instead.

This script does not self-approve Word Sense reviews or QA gold.
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from src.ingestion.grade_collections import build_collections
from src.kb.identity_keys_v3 import validate_disk_dataset
from src.kb.incremental_v3 import build_source_rdf
from src.mapping.refresh_lexical_v3 import refresh_lexical_graph
from scripts.audit_source_readback_v3 import audit_one_source
from scripts.verify_ontology import verify_ontology
from scripts.prepare_qa_gold_review_v3 import export as export_qa_draft
from scripts.review_word_senses_v3 import export_review, compile_review
from scripts.review_identity_collisions_v3 import export_review as export_identity_reviews
from src.kb.compile_identity_reviews_v3 import compile_identity_reviews
from scripts.acceptance_v3 import assess


class IncompleteCorpus(RuntimeError):
    pass


def source_plan()->tuple[list[dict],dict]:
    catalog=build_collections()
    children=[{"grade":coll["grade"],**b}
              for coll in catalog["collections"] for b in coll["children"]]
    if len(children)!=8 or sum(b["pdf_total_pages"] for b in children)!=630:
        raise IncompleteCorpus("Expected exactly 8 SHA sources totaling 630 PDF pages")
    if len({b["source_sha256"] for b in children})!=8:
        raise IncompleteCorpus("Duplicate physical PDF SHA identity")
    return children,catalog


def run(*,execute=False,staging=False)->dict:
    if staging and not execute:
        raise ValueError("--staging requires --execute")
    sources,catalog=source_plan()
    not_ready=[]
    processed=0
    for child in sources:
        path=Path("data/datasets")/child["dataset_id"]
        if not (path/"dataset.json").exists():
            not_ready.append({"source":child["dataset_id"],"reason":"NO_DATASET"})
            continue
        key=validate_disk_dataset(path)
        processed+=len(key.seen_pages)
        if key.sha256!=child["source_sha256"] or not key.complete:
            not_ready.append({
                "source":child["dataset_id"],"reason":"INCOMPLETE_OR_IDENTITY_INVALID",
                "missing_pages":child["missing_pages"],
            })
    report={
        "status":"PLAN" if not execute else "RUNNING",
        "sources":len(sources),"pdf_pages":630,"processed_pages":processed,
        "missing_or_incomplete":not_ready,"source_graphs":[],
        "production_written":False,"staging_requested":staging,
    }
    if not execute:
        return report
    if not_ready:
        report["status"]="BLOCKED_INCOMPLETE_CORPUS"
        return report

    # Every code/shape update invalidates existing RDF cache signatures.
    ontology=verify_ontology(Path("ontology"))
    report["ontology"]=ontology
    for child in sources:
        folder=Path("data/datasets")/child["dataset_id"]
        built=build_source_rdf(folder)
        if built["shacl_conforms"] is not True or not built["complete_source"]:
            raise RuntimeError(f"Source RDF not accepted: {child['dataset_id']}")
        audit=audit_one_source(folder)
        if audit["status"]!="PASS":
            raise RuntimeError(f"Exact SourceBlock readback FAILED: {child['dataset_id']}: {audit['issues'][:4]}")
        report["source_graphs"].append({
            "dataset_id":child["dataset_id"],"source_sha256":child["source_sha256"],
            "triples":built["rdf_triples"],"readback":"PASS",
            "mapping_loss":built.get("mapping_loss"),
        })
    report["lexical"]=refresh_lexical_graph()
    report["identity_review_queue"]=export_identity_reviews()
    identity_file=Path("data/reports/v3_identity_collision_review.csv")
    with identity_file.open(encoding="utf-8-sig",newline="") as stream:
        identities=list(csv.DictReader(stream))
    pending_unknown=sum(row["original_decision"]=="UNKNOWN" and
                        row.get("review_status")!="APPROVED"
                        for row in identities)
    if pending_unknown==0 and all(row["reviewed_decision"]=="KEEP_DISTINCT_OCCURRENCES"
                                  for row in identities if row["original_decision"]=="UNKNOWN"):
        report["identity_review_compilation"]=compile_identity_reviews(csv_path=identity_file)
    else:
        report["identity_review_compilation"]={
            "status":"AWAITING_INDEPENDENT_IDENTITY_REVIEW",
            "pending_unknown_count":pending_unknown,
        }
    review_file=Path("data/reports/v3_word_sense_review.csv")
    report["review_queue"]=export_review(review_file)
    with review_file.open(encoding="utf-8-sig",newline="") as stream:
        review_rows=list(csv.DictReader(stream))
    if review_rows and all(r.get("review_status")=="APPROVED" for r in review_rows):
        report["word_sense_compilation"]=compile_review(review_file)
    else:
        report["word_sense_compilation"]={
            "status":"AWAITING_INDEPENDENT_POS_WORD_SENSE_REVIEW",
            "pending":sum(r.get("review_status")!="APPROVED" for r in review_rows),
        }
    report["qa_draft"]=export_qa_draft(Path("data/gold/v3_qa_gold_draft.json"))
    if staging:
        # Obsolete QA staging Dataset was retired after exact RDF
        # promotion. Refuse to recreate or write the deleted Dataset.
        raise PermissionError(
            "QA staging /AlphaminiTestV3 is retired. "
            "Use approved scripts.sync_v3_primary and read-only main QA."
        )
    report["acceptance"]=assess()
    report["status"]="ACCEPTED" if report["acceptance"]["ready_for_production_approval"] else "TECHNICAL_BUILD_DONE_REVIEW_REQUIRED"
    return report


def main()->int:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute",action="store_true")
    parser.add_argument("--staging",action="store_true")
    parser.add_argument("--report",type=Path,default=Path("data/reports/v3_finalization_checkpoint.json"))
    args=parser.parse_args()
    try:
        report=run(execute=args.execute,staging=args.staging)
    except Exception as exc:
        # Errors surface without a counterfeit validation status.
        report={"status":"FAILED","error":str(exc),
                "production_written":False}
        args.report.parent.mkdir(parents=True,exist_ok=True)
        args.report.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        print(json.dumps(report,ensure_ascii=False),flush=True)
        return 2
    args.report.parent.mkdir(parents=True,exist_ok=True)
    args.report.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({k:v for k,v in report.items()
                      if k not in ("source_graphs","acceptance","staging_sync")},
                     ensure_ascii=False),flush=True)
    return 0 if report["status"] in ("PLAN","ACCEPTED") else 2


if __name__=="__main__":
    raise SystemExit(main())
