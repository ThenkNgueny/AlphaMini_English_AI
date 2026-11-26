"""Verify all official G1-G12 source graphs, reconcile links, optionally publish.

The eight new scanned PDFs MUST pass SHA Dataset and RDF/SHACL integrity.
All eight older source datasets remain linked and unchanged on disk.
The preview PDF from Web Upload is excluded by official corpus inventory.
Requires explicit CLI --publish-approved for the guarded main Fuseki write.
"""
from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

from rdflib import Graph

from src.ingestion.grade_collections import build_collections
from src.kb.identity_keys_v3 import validate_disk_dataset
from src.kb.incremental_v3 import build_source_rdf
from src.kb.grade_collection_graph import build_grade_collection_graph
from src.ontology.shacl_validator import validate_graph
from src.mapping.refresh_lexical_v3 import refresh_lexical_graph
from scripts.sync_v3_primary import sync_primary, _validated_candidates

ROOT = Path.cwd()
REPORT = ROOT / "data" / "reports" / "global_success_6_12_integration_20261118.json"
EXPECTED_NEW = {(6,1),(6,2),*((g,1) for g in range(7,13))}


def persist(**kwargs):
    old = {}
    if REPORT.is_file():
        try:
            old = json.loads(REPORT.read_text("utf-8"))
        except (OSError, ValueError):
            pass
    old.update(kwargs)
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    file = REPORT.with_suffix(".json.pending")
    file.write_text(json.dumps(old,ensure_ascii=False,indent=2,default=str)+"\n","utf-8")
    os.replace(file,REPORT)
    return old


def finalize(*, publish: bool):
    started=time.monotonic()
    catalogue=build_collections()
    children=[(grade["grade"],child["volume"],child)
              for grade in catalogue["collections"] for child in grade["children"]]
    new={(g,v) for g,v,c in children if g >= 6}
    old={(g,v) for g,v,c in children if g <= 5}
    if new != EXPECTED_NEW or len(old) != 8 or len(children) != 16:
        raise RuntimeError(f"Official PDF inventory mismatch; "
                           f"old={len(old)} new={sorted(new)} count={len(children)}")
    incomplete=[]
    volume_states=[]
    for g,v,c in children:
        if not c["physical_dataset_present"] or c["status"]!="COMPLETE":
            incomplete.append((g,v,c["status"]))
            continue
        ds_dir=ROOT/"data"/"datasets"/c["dataset_id"]
        keys=validate_disk_dataset(ds_dir)
        if keys.sha256 != c["source_sha256"] or not keys.complete:
            incomplete.append((g,v,"DATASET_IDENTITY_MISMATCH"))
    if incomplete:
        persist(status="AWAITING_COMPLETE_SOURCE_DATASETS",incomplete_sources=incomplete)
        raise RuntimeError(f"Refuse cross-grade publish: missing/partial Datasets {incomplete}")
    persist(status="ALL_16_SOURCE_DATASETS_VERIFIED",source_datasets=16)

    # Include baseline in SHACL renewal after ontology/mapping code changes.
    for g,v,c in children:
        ds_dir=ROOT/"data"/"datasets"/c["dataset_id"]
        built=build_source_rdf(ds_dir)
        if not built.get("shacl_conforms") or built.get("source_sha256")!=c["source_sha256"]:
            raise RuntimeError(f"SHACL failed for Grade{g}/V{v}")
        volume_states.append({
            "grade":g,"volume":v,"source_filename":c["source_filename"],
            "dataset_id":c["dataset_id"],"pages":built["processed_pages"],
            "rdf_triples":built["rdf_triples"],
            "source_sha256":built["source_sha256"],
            "section_report":built.get("upper_grade_unit_sections"),
            "shacl":built["shacl_conforms"],
            "cached":built.get("cache_hit",False),
        })
        print(f"SHACL G{g} V{v}: {built['rdf_triples']} triples",flush=True)
    persist(status="ALL_16_SOURCE_RDF_SHACL_PASS",sources=volume_states)

    shapes=Graph().parse(ROOT/"ontology"/"education_shapes.ttl",format="turtle")
    tbox=Graph().parse(ROOT/"ontology"/"education.ttl",format="turtle")
    catalogue_graph=build_grade_collection_graph(catalogue)
    verdict=validate_graph(tbox+catalogue_graph,shapes_graph=shapes)
    if not verdict.conforms:
        raise RuntimeError("Ontology + book catalogue SHACL violation: "+
                           verdict.violations_text[:1200])
    lexical=refresh_lexical_graph()
    if lexical["source_datasets"] != 16 or lexical["shacl_conforms"] is not True:
        raise RuntimeError("Cross-grade lexical links incomplete or SHACL failed")
    if lexical.get("full_word_sense_verified") is True:
        raise RuntimeError("Refuse unreviewed full WordSense claim")
    print("CROSS_GRADE_LEXICAL",lexical["source_datasets"],
          lexical["cross_dataset_shared_forms"],
          lexical["lexical_evidence_occurrences"],flush=True)
    persist(status="SEMANTIC_LEXICAL_FORM_LINKS_VALIDATED",
            lexical_summary={
                key:lexical.get(key) for key in (
                    "source_datasets","distinct_lexical_forms",
                    "cross_dataset_shared_forms","vocabulary_source_blocks",
                    "lexical_evidence_occurrences","ambiguous_block_evidence_count",
                    "excluded_unregistered_preview_sha_inventory",
                    "linking_level","full_word_sense_verified",
                )
            })

    # Build a separate source-provable linkage graph for every Grade/Book,
    # all 170 Unit titles, 1,624 physical pages/89,088 original SourceBlocks,
    # UnitSection kinds, typed lesson content and cross-book LexicalForms.
    # This has its own SHACL gate; never invent WordSense or prerequisites.
    from src.mapping.cross_grade_evidence_v1 import (
        build as build_cross_grade, persist as persist_cross_grade,
    )
    joined, joined_report=build_cross_grade()
    joined_report=persist_cross_grade(joined,joined_report)
    print("CROSS_GRADE_GRAPH_VALIDATED",len(joined),"RDF triples",flush=True)
    persist(status="CROSS_GRADE_STAGING_VALIDATED",
            cross_grade_linking=joined_report)

    prepared=_validated_candidates()
    if len(prepared) != 18:
        raise RuntimeError(f"Expected 16 Source graphs + Catalogue and Lexical; got {len(prepared)}")
    print("ALL_18_GRAPHS_READY",len(prepared),flush=True)
    persist(status="ALL_GRAPH_CANDIDATES_VALIDATED",candidate_graphs=len(prepared),
            elapsed_seconds=round(time.monotonic()-started,1))
    plan=sync_primary(execute=False)
    persist(status="PUBLISH_PLAN_READY",publish_plan=plan)
    if not publish:
        print("PUBLISH_NOT_REQUESTED; main Fuseki unchanged",flush=True)
        return persist(status="STAGING_VALIDATED_NOT_PUBLISHED")
    # User explicitly authorized importing new books. The writer still
    # takes backups and exact-verifies each named graph before COMPLETE.
    os.environ["ALPHAMINI_PRODUCTION_PUBLISH_APPROVED"]="1"
    outcome=sync_primary(execute=True)
    if outcome.get("status")!="COMPLETE_EXACT_VERIFIED":
        raise RuntimeError("Primary graph readback not complete: "+str(outcome)[:500])
    # Now source SHA graphs & lexical form state are published and verified,
    # promote only the separately verified cross-grade index with its own
    # rollback backup and exact RDF readback.
    from scripts.publish_cross_grade_evidence_v1 import publish as publish_links
    linked=publish_links(execute=True)
    if linked["status"] not in ("COMPLETE_EXACT_VERIFIED","ALREADY_EXACT_VERIFIED"):
        raise RuntimeError("Cross-grade graph was not verified after publish")
    persist(status="COMPLETE_EXACT_VERIFIED",
            cross_grade_publication=linked,
            main_fuseki_graph_count=len(prepared),
            backup_directory=outcome.get("backup_directory"),
            publication=outcome,
            elapsed_seconds=round(time.monotonic()-started,1))
    print("PUBLISHED_COMPLETE_EXACT_VERIFIED",flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--publish-approved",action="store_true")
    args=parser.parse_args()
    finalize(publish=args.publish_approved)
