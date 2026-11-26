"""Read-only local KB mapping, retrieval and SHACL checks of OCR shadow batch.

Does NOT claim RAG/KB production accuracy improved. No Fuseki update is sent.
"""
from __future__ import annotations

import json
from pathlib import Path

from rdflib import Graph

from scripts.apply_user_approved_ocr_p0_v2 import ROOT,OUT,USER_AUTH,stage
from scripts.execute_ocr_gold_audit_v3 import OUTPUT,sha_file,atomic_json,load
from src.kb.dataset_loader import load_dataset
from src.kb.pipeline import run_pipeline

RESULT=OUTPUT/"p0_user_chat_shadow_qa_v2.json"

def verify():
    m,location=stage(approval=True)
    expected={(9,1),(4,1),(5,2)}
    if {(r["grade"],r["volume"]) for r in m["sources"]}!=expected:
        raise ValueError("UNEXPECTED_SHADOW_SOURCE_SET")
    reports=[]
    corrected=None
    unchanged={}
    for source in m["sources"]:
        original=ROOT/"data/datasets"/source["dataset_id"]
        shadow=location/"datasets"/source["dataset_id"]
        d0,blocks0,rep0=load_dataset(original)
        d1,blocks1,rep1=load_dataset(shadow)
        if (d0["dataset_id"]!=d1["dataset_id"] or
            d0["source_sha256"]!=d1["source_sha256"] or
            d0["total_blocks"]!=d1["total_blocks"] or
            d0["total_pages"]!=d1["total_pages"] or
            len(blocks0)!=len(blocks1)):
            raise ValueError("SHADOW_LOADER_REGRESSION")
        differences=[]
        for a,b in zip(blocks0,blocks1):
            if a["block_id"]!=b["block_id"]:
                raise ValueError("BLOCK_ORDER_OR_IDENTITY_CHANGED")
            if a["normalized_text"]!=b["normalized_text"]:
                differences.append({
                    "block_id":b["block_id"],"before":a["normalized_text"],
                    "after":b["normalized_text"],"page_number":b["page_number"],
                })
        if source["grade"]==9:
            if len(differences)!=1 or (differences[0]["before"],differences[0]["after"])!=("akite","a kite"):
                raise ValueError("GRADE9_OCR_DIFF_INCORRECT")
            corrected=differences[0]
        elif differences:
            raise ValueError("TITLE_SHADOW_MUST_NOT_CHANGE_SOURCE_TEXT")
        unchanged[(source["grade"],source["volume"])]=len(blocks1)
        reports.append({
            "grade":source["grade"],"volume":source["volume"],
            "dataset_id":source["dataset_id"],"source_sha256":source["source_sha256"],
            "original_dataset_sha256_unchanged":sha_file(original/"dataset.json")==source["original_dataset_sha256"],
            "original_canonical_sha256_unchanged":sha_file(ROOT/"data/canonical"/("s-"+source["source_sha256"][:32])/"canonical.json")==source["original_canonical_sha256"],
            "loaded_sourceblocks_before":len(blocks0),
            "loaded_sourceblocks_after":len(blocks1),
            "block_id_order_preserved":True,"normalized_text_changes":differences,
        })
    # A targeted, bounded KB pipeline validation ensures the updated block can
    # be routed through the mapper with SHACL and without Fuseki mutation.
    grade9=next(row for row in m["sources"] if row["grade"]==9)
    mapping=[]
    for stage_name,folder in (
        ("ORIGINAL",ROOT/"data/datasets"/grade9["dataset_id"]),
        ("USER_APPROVED_SHADOW",location/"datasets"/grade9["dataset_id"]),
    ):
        d,blocks,r=load_dataset(folder)
        target=[b for b in blocks if b["page_number"]==63]
        report=run_pipeline(target,dry_run=True,run_shacl=True,
                            source_sha256=grade9["source_sha256"],
                            pdf_filename=d["source_filename"],
                            total_pages=d["total_pages"],page_numbers=[63])
        graph=report["graph"]
        valid=report.get("shacl_report") or {}
        if valid.get("conforms") is not True or (valid.get("violation_count") or 0)!=0:
            raise ValueError("SHADOW_KB_MAPPING_SHACL_NOT_CONFORMING")
        mapping.append({
            "source":stage_name,"input_source_blocks":len(target),
            "mapped_triples":len(graph),
            "shacl_conforms":True,"shacl_violations":0,
            "published_to_fuseki":False,
        })
    if mapping[0]["mapped_triples"]!=mapping[1]["mapped_triples"]:
        raise ValueError("SHADOW_GRAPH_TRIPLE_COUNT_REGRESSED")
    shadow_grade9=load(location/"datasets"/grade9["dataset_id"]/"dataset.json")
    word_entries=[b for p in shadow_grade9["pages"] if p["page_number"]==63
                  for b in p["blocks"] if b["normalized_text"]=="a kite"]
    if not (len(word_entries)==1 and word_entries[0]["block_id"]==corrected["block_id"]):
        raise ValueError("SHADOW_SOURCE_RETRIEVAL_TEXT_NOT_FOUND_OR_AMBIGUOUS")
    titles=load(location/"unit_titles_overlay.json")["titles"]
    if len(titles)!=2 or any(x["title"]!="Our summer holidays" for x in titles):
        raise ValueError("UNIT_TITLE_OVERLAY_REGRESSION")
    report={
        "schema_version":2,
        "status":"ISOLATED_SHADOW_KB_SOURCE_SHACL_PASS_PRODUCTION_NOT_PUBLISHED",
        "user_chat_approval_recorded":m["approval_scope"],
        "shadow_books_validated":3,
        "source_identity_and_block_counts_preserved":True,
        "title_reconstructions_evidence_linked":len(titles),
        "targeted_shadow_exact_text_query_found":"a kite",
        "targeted_sourceblock":corrected["block_id"],
        "mapper_dry_run":mapping,
        "books":reports,
        "production_dataset_or_canonical_mutated":False,
        "Fuseki_primary_mutated":False,
        "RAG_vector_index_rebuilt":False,
        "three_arm_benchmark_rerun_against_shadow":False,
        "human_gold_approved":False,
        "CER":None,"WER":None,
        "remaining": [
            "Approval-independent PDF reference transcriptions for 192 source samples",
            "Gold/SHACL-safe publication design and RAG reindexing on validated correction overlay",
            "Independent correctness review of remaining OCR risk flags",
        ],
    }
    atomic_json(RESULT,report)
    return report

def main():
    m=verify()
    print(json.dumps({k:v for k,v in m.items() if k not in ("books",)},
                     ensure_ascii=False,indent=2))

if __name__=="__main__":
    main()
