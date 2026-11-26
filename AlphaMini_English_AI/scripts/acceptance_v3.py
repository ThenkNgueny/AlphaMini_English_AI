"""Deterministic acceptance gate: never label the real AlphaMini KB 100% early.

No production writes. Requires all 8 SHA PDF datasets complete, every
source key/FK correct, current SHACL-validated RDF for each source, no
unresolved structural mapping, reviewed semantic coverage, and a genuine
200+ independent gold QA run against the current primary Fuseki v3 source graphs.

Usage:
 python -m scripts.acceptance_v3
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from src.ingestion.grade_collections import build_collections
from src.kb.identity_keys_v3 import validate_disk_dataset
from src.kb.incremental_v3 import file_sha256, mapping_build_sha256
from src.kb.identity_collision_gate_v3 import validate_collision_ledger
from scripts.qa_gold_acceptance_v3 import qa_code_sha256
from src.kb.review_fingerprints_v3 import sense_build_sha256, identity_review_build_sha256


def _qa_report_is_primary_read_only(summary: dict) -> bool:
    """Reject retired staging reports regardless of historical PASS flags."""
    return (
        summary.get("primary_fuseki_read_only") is True
        and summary.get("fuseki_dataset") == "AlphaminiEnglishAi"
        and summary.get("fuseki_endpoint") == "http://127.0.0.1:3030"
        and summary.get("production_modified") is False
    )


def assess(
    *,
    source_root=Path("TaiLieu"),
    datasets_root=Path("data/datasets"),
    rdf_root=Path("data/rdf/v3/sources"),
    shapes_path=Path("ontology/education_shapes.ttl"),
    semantic_report=Path("data/reports/semantic_v3_acceptance.json"),
    qa_report=Path("data/reports/qa_v3_full_corpus_acceptance.json"),
) -> dict:
    catalog=build_collections(source_root,datasets_root)
    reasons=[]
    book_rows=[]
    total_pdf_pages=0
    validated_pages=0
    all_complete=True
    rdf_current=True
    mapping_zero_loss=True
    identity_unknown_total=0
    physical_ids=set()
    shape_sha=file_sha256(Path(shapes_path))
    build_sha=mapping_build_sha256()
    for grade in catalog["collections"]:
        for child in grade["children"]:
            sha=child["source_sha256"]
            source_dir=Path(datasets_root)/child["dataset_id"]
            total_pdf_pages+=child["pdf_total_pages"]
            physical=bool(child["physical_dataset_present"])
            integrity=None
            pages=0
            if physical:
                physical_ids.add(child["dataset_id"])
                try:
                    keys=validate_disk_dataset(source_dir)
                    pages=len(keys.seen_pages)
                    validated_pages+=pages
                    integrity="PASS"
                    if keys.total_pages!=child["pdf_total_pages"]:
                        raise ValueError("source PDF count and Dataset count disagree")
                    if sorted(keys.seen_pages)!=child["processed_pages"]:
                        raise ValueError("manifest processed pages disagree")
                except Exception as exc:
                    integrity=f"FAILED: {exc}"
                    reasons.append(f"PK/FK {child['dataset_id']}: {exc}")
            else:
                integrity="NO_DATASET"
            missing=child["pdf_total_pages"]-pages
            if missing:
                all_complete=False
                reasons.append(f"Missing {missing} pages: grade {grade['grade']} volume {child['volume']}")
            graph_dir=Path(rdf_root)/sha
            state_path=graph_dir/"state.json"
            ttl_path=graph_dir/"source.ttl"
            build_status="MISSING"
            if state_path.exists() and ttl_path.exists() and physical:
                try:
                    state=json.loads(state_path.read_text(encoding="utf-8"))
                    current=(state.get("dataset_sha256")==file_sha256(source_dir/"dataset.json")
                             and state.get("shapes_sha256")==shape_sha
                             and state.get("mapping_builder_sha256")==build_sha
                             and state.get("rdf_sha256")==file_sha256(ttl_path)
                             and state.get("shacl_conforms") is True
                             and state.get("source_sha256")==sha
                             and state.get("processed_pages")==pages)
                    build_status="PASS" if current else "STALE"
                    if current:
                        identity_ledger=validate_collision_ledger(source_dir,rdf_root=Path(rdf_root))
                        identity_unknown_total+=identity_ledger["identity_unknown_count"]
                        losses=state.get("mapping_loss") or {}
                        if any(int(losses.get(k,0))>0 for k in (
                            "dropped_orphans","unplaced_entity_count",
                            "hierarchy_issues_for_review"
                        )):
                            mapping_zero_loss=False
                            reasons.append(f"Unresolved structural mapping in {child['dataset_id']}: {losses}")
                except (OSError, ValueError, KeyError) as exc:
                    build_status=f"ERROR: {exc}"
            if build_status!="PASS":
                rdf_current=False
                reasons.append(f"RDF source graph not current/validated: {child['dataset_id']} ({build_status})")
            book_rows.append({
                "grade":grade["grade"],"volume":child["volume"],
                "dataset_id":child["dataset_id"],"pages":pages,
                "expected_pages":child["pdf_total_pages"],
                "missing_pages":missing,"key_integrity":integrity,
                "rdf":build_status,
            })
    baseline_rows=[row for row in book_rows if row["grade"] <= 5]
    baseline_pages=sum(row["expected_pages"] for row in baseline_rows)
    if len(baseline_rows)!=8:
        reasons.append(f"Only {len(baseline_rows)}/8 baseline Grade 1–5 PDFs found")
    if baseline_pages!=630:
        reasons.append(f"Baseline Grade 1–5 source page count changed: {baseline_pages} vs 630")
    # Grade 6 is optional until the user supplies its first PDF. Once it
    # arrives, one volume cannot be represented as an accepted full grade.
    for group in catalog["collections"]:
        if group["grade"]>=6 and group.get("missing_volumes"):
            reasons.append(
                f"Grade {group['grade']} missing source volumes: {group['missing_volumes']}"
            )
    if not all_complete:
        reasons.append("Corpus source coverage is incomplete")
    source_revisions={
        c["dataset_id"]:file_sha256(Path(datasets_root)/c["dataset_id"]/"dataset.json")
        for g in catalog["collections"] for c in g["children"]
        if (Path(datasets_root)/c["dataset_id"]/"dataset.json").is_file()
    }
    identity_review_ok=(identity_unknown_total==0 and all_complete and rdf_current)
    identity_summary=None
    if identity_unknown_total>0 and all_complete and rdf_current:
        identity_report_path=Path("data/reports/identity_v3_acceptance.json")
        review_csv=Path("data/reports/v3_identity_collision_review.csv")
        reviewed_ttl=Path("data/rdf/v3/semantic/reviewed_identities.ttl")
        if all(p.is_file() for p in (identity_report_path,review_csv,reviewed_ttl)):
            try:
                identity_summary=json.loads(identity_report_path.read_text(encoding="utf-8"))
                current_ledgers={
                    child["source_sha256"]:file_sha256(Path(rdf_root)/child["source_sha256"]/"identity_collisions.json")
                    for grade in catalog["collections"] for child in grade["children"]
                }
                identity_review_ok=all((
                    identity_summary.get("status")=="INDEPENDENT_SOURCE_IDENTITY_REVIEWED",
                    identity_summary.get("all_unknown_reviewed") is True,
                    identity_summary.get("unresolved_unknown_count")==0,
                    identity_summary.get("reviewed_unknown_count")==identity_unknown_total,
                    identity_summary.get("shacl_conforms") is True,
                    identity_summary.get("identity_builder_sha256")==identity_review_build_sha256(),
                    identity_summary.get("ontology_shapes_sha256")==shape_sha,
                    identity_summary.get("unknowns_preserved_as_distinct_occurrences") is True,
                    identity_summary.get("annotations_sha256")==file_sha256(review_csv),
                    identity_summary.get("rdf_sha256")==file_sha256(reviewed_ttl),
                    identity_summary.get("dataset_revisions")==source_revisions,
                    identity_summary.get("ledger_revisions")==current_ledgers,
                    identity_summary.get("source_sha_inventory")==sorted(current_ledgers),
                ))
            except (OSError,ValueError,KeyError):
                identity_review_ok=False
    if not identity_review_ok:
        reasons.append(f"Unreviewed or stale semantic identity collisions: {identity_unknown_total} UNKNOWN in current validated RDF")
    # Independent closed-world read-back: SHACL alone cannot detect a
    # truncated or missing SourceBlock label. Run only once all OCR
    # writes and eight source RDF revisions are complete/current.
    source_readback_ok=False
    source_readback_checked=0
    if all_complete and rdf_current:
        from scripts.audit_source_readback_v3 import audit_one_source
        source_readback_ok=True
        for coll in catalog["collections"]:
            for child in coll["children"]:
                try:
                    evidence=audit_one_source(
                        Path(datasets_root)/child["dataset_id"],
                        rdf_root=Path(rdf_root),
                    )
                    source_readback_checked+=1
                    if evidence["status"]!="PASS":
                        source_readback_ok=False
                        reasons.append(f"JSON→RDF source text/provenance mismatch in {child['dataset_id']}: {evidence['issues'][:3]}")
                except Exception as exc:
                    source_readback_ok=False
                    reasons.append(f"Source RDF readback exception {child['dataset_id']}: {exc}")
    if not source_readback_ok:
        reasons.append("Full corpus SourcePage/SourceBlock text and provenance read-back is missing or failing")
    semantic_ok=False
    semantic_summary=None
    if Path(semantic_report).exists():
        try:
            semantic_summary=json.loads(Path(semantic_report).read_text(encoding="utf-8"))
            semantic_ok=(
                semantic_summary.get("all_source_occurrences_reviewed") is True
                and semantic_summary.get("unresolved_senses")==0
                and semantic_summary.get("critical_false_merges")==0
                and semantic_summary.get("evidence_fk_validated") is True
                and semantic_summary.get("shacl_conforms") is True
                and semantic_summary.get("semantic_builder_sha256")==sense_build_sha256()
                and semantic_summary.get("word_occurrences")==semantic_summary.get("reviewed_occurrences")
                and Path("data/rdf/v3/semantic/lexical_forms.ttl").is_file()
                and semantic_summary.get("lexical_rdf_sha256")==file_sha256(Path("data/rdf/v3/semantic/lexical_forms.ttl"))
                and semantic_summary.get("dataset_revisions")==source_revisions
                and Path("data/reports/v3_word_sense_review.csv").is_file()
                and semantic_summary.get("annotations_sha256")==file_sha256(Path("data/reports/v3_word_sense_review.csv"))
                and Path("data/rdf/v3/semantic/reviewed_senses.ttl").is_file()
                and semantic_summary.get("rdf_sha256")==file_sha256(Path("data/rdf/v3/semantic/reviewed_senses.ttl"))
                and semantic_summary.get("dataset_sha_inventory")==sorted(
                    c["source_sha256"] for g in catalog["collections"] for c in g["children"]))
        except (OSError,ValueError,KeyError):
            semantic_ok=False
    if not semantic_ok:
        reasons.append("Semantic Word Sense verification of ALL source occurrences is missing/stale")
    qa_ok=False
    qa_summary=None
    current_source_graphs=None
    if all_complete and rdf_current:
        from scripts.qa_gold_acceptance_v3 import source_rdf_revisions
        sources={
            child["source_sha256"]:(grade["grade"],child["volume"],
                Path(datasets_root)/child["dataset_id"])
            for grade in catalog["collections"] for child in grade["children"]
        }
        try:
            current_source_graphs=source_rdf_revisions(
                sources,root=Path(rdf_root),shapes=Path(shapes_path)
            )
        except (OSError,ValueError,KeyError):
            current_source_graphs=None
    if Path(qa_report).exists():
        try:
            qa_summary=json.loads(Path(qa_report).read_text(encoding="utf-8"))
            qa_ok=(
                _qa_report_is_primary_read_only(qa_summary)
                and qa_summary.get("source_pdf_count")==len(book_rows)
                and qa_summary.get("source_pdf_page_count")==total_pdf_pages
                and qa_summary.get("qa_gold_case_count",0)>=200
                and qa_summary.get("qa_gold_cases_passed")==qa_summary.get("qa_gold_case_count")
                and qa_summary.get("dataset_revisions")==source_revisions
                and current_source_graphs is not None
                and qa_summary.get("source_graph_revisions")==current_source_graphs
                and qa_summary.get("reviewed_word_sense_readback_exact") is True
                and (identity_unknown_total==0 or (
                    qa_summary.get("reviewed_identity_readback_exact") is True
                    and Path("data/rdf/v3/semantic/reviewed_identities.ttl").is_file()
                    and qa_summary.get("reviewed_identity_rdf_sha256")==file_sha256(Path("data/rdf/v3/semantic/reviewed_identities.ttl"))
                ))
                and Path("data/rdf/v3/semantic/reviewed_senses.ttl").is_file()
                and qa_summary.get("reviewed_word_sense_rdf_sha256")==file_sha256(Path("data/rdf/v3/semantic/reviewed_senses.ttl"))
                and Path("data/gold/v3_qa_gold.json").is_file()
                and qa_summary.get("gold_sha256")==file_sha256(Path("data/gold/v3_qa_gold.json"))
                and qa_summary.get("qa_code_sha256")==qa_code_sha256()
                and qa_summary.get("faithfulness_failures")==0
                and qa_summary.get("scope_leakage_failures")==0
                and qa_summary.get("unexpected_no_answer_count")==0
                and qa_summary.get("negative_case_count",0)>=16
                and qa_summary.get("negative_cases_passed")==qa_summary.get("negative_case_count")
                and qa_summary.get("hallucinated_negative_cases")==0
                and qa_summary.get("dataset_sha_inventory")==sorted(
                    c["source_sha256"] for g in catalog["collections"] for c in g["children"]))
        except (OSError,ValueError,KeyError):
            qa_ok=False
    if not qa_ok:
        reasons.append("Current full-corpus 200+ independent gold NLP QA on primary /AlphaminiEnglishAi is missing/failing")
    # This is an assertion gate, not a self-certification: reject until every
    # independently generated artefact passes with current source revisions.
    ready=(not reasons and all_complete and rdf_current
           and mapping_zero_loss and identity_review_ok and source_readback_ok
           and semantic_ok and qa_ok)
    return {
        "timestamp_utc":datetime.now(timezone.utc).isoformat(),
        "ready_for_production_approval":ready,
        "acceptance_status":"PASS" if ready else "NOT_ACCEPTED",
        "production_written":False,
        "physical_datasets":len(physical_ids),
        "source_pdfs":8,
        "grade_collections":5,
        "processed_pages_validated":validated_pages,
        "total_pdf_pages":total_pdf_pages,
        "semantic_complete":semantic_ok,
        "identity_unknown_count":identity_unknown_total,
        "identity_review_complete":identity_review_ok,
        "source_readback_ok":source_readback_ok,
        "source_readback_checked":source_readback_checked,
        "qa_full_gold_pass":qa_ok,
        "blocking_reasons":reasons,
        "books":book_rows,
    }


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=Path("data/reports/v3_acceptance_latest.json"))
    args=parser.parse_args()
    status=assess()
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(status,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({k:v for k,v in status.items() if k not in ("books","blocking_reasons")},ensure_ascii=False))
    print(json.dumps({"blocking_reasons":status["blocking_reasons"][:16]},ensure_ascii=False))
    return 0 if status["ready_for_production_approval"] else 2


if __name__=="__main__":
    raise SystemExit(main())
