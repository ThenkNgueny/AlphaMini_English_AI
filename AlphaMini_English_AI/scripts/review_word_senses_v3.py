"""Human-reviewed Word Sense identity for the whole Global Success corpus.

--export creates/updates a review CSV with every vocabulary form occurrence.
The source columns are immutable; only reviewer, pos, sense_id and
review_status may be edited. --compile validates that EVERY occurrence
has genuinely reviewed POS and sense identity and writes a separate RDF
graph of SKOS concepts, never owl:sameAs.

No automatic labels or human approvals are forged.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
from collections import defaultdict
from pathlib import Path

from rdflib import Graph, Literal, Namespace, RDF, RDFS, URIRef
from rdflib.namespace import PROV, SKOS

from src.ingestion.grade_collections import build_collections
from src.kb.identity_keys_v3 import validate_disk_dataset
from src.kb.incremental_v3 import file_sha256
from src.kb.review_fingerprints_v3 import sense_build_sha256
from src.mapping.corpus_lexical_links_v3 import extract_forms,normalize_form

EX=Namespace("https://alphamini.edu.vn/ontology#")
RES=Namespace("https://alphamini.edu.vn/resource/")
FIELDS=("source_sha256","dataset_id","grade","volume","page","block_id",
        "form_index","form","normalized_form","evidence_id",
        "review_status","pos","sense_id","reviewer","review_note")


def expected_rows(*,datasets_root=Path("data/datasets"))->dict[str,dict]:
    catalog=build_collections(datasets_root=datasets_root)
    expected={}
    for coll in catalog["collections"]:
        for child in coll["children"]:
            folder=Path(datasets_root)/child["dataset_id"]
            if not (folder/"dataset.json").exists():
                continue
            keys=validate_disk_dataset(folder)
            data=json.loads((folder/"dataset.json").read_text(encoding="utf-8"))
            for page in data["pages"]:
                for block in page["blocks"]:
                    if block.get("content_type")!="vocabulary":
                        continue
                    forms,tag=extract_forms(block)
                    for ix,form in enumerate(forms):
                        canonical=normalize_form(form)
                        if not canonical:
                            continue
                        bid=block["block_id"]
                        eid=hashlib.sha256(
                            (keys.sha256+"|"+bid+"|"+str(ix)).encode("utf-8")
                        ).hexdigest()[:32]
                        if eid in expected:
                            raise ValueError("Duplicate occurrence identity: "+eid)
                        expected[eid]={
                            "source_sha256":keys.sha256,"dataset_id":keys.dataset_id,
                            "grade":str(coll["grade"]),"volume":str(child["volume"]),
                            "page":str(page["page_number"]),"block_id":bid,
                            "form_index":str(ix),"form":form,
                            "normalized_form":canonical,"evidence_id":eid,
                        }
    return expected


def export_review(path:Path,*,overwrite=False)->dict:
    expected=expected_rows()
    preserved={}
    if path.exists() and not overwrite:
        with path.open(encoding="utf-8-sig",newline="") as f:
            for row in csv.DictReader(f):
                eid=row.get("evidence_id")
                if eid in expected:
                    old=expected[eid]
                    if all(row.get(k)==v for k,v in old.items()):
                        preserved[eid]={k:row.get(k,"") for k in
                                        ("review_status","pos","sense_id","reviewer","review_note")}
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix(".csv.pending")
    with temp.open("w",encoding="utf-8-sig",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=FIELDS)
        writer.writeheader()
        for eid,row in sorted(expected.items(),
                              key=lambda item:(int(item[1]["grade"]),
                                               int(item[1]["volume"]),
                                               int(item[1]["page"]),item[1]["block_id"],int(item[1]["form_index"]))):
            writer.writerow({**row,"review_status":"PENDING","pos":"","sense_id":"",
                             "reviewer":"","review_note":"",**preserved.get(eid,{})})
    os.replace(temp,path)
    return {"path":str(path),"occurrences":len(expected),
            "preserved_reviews":len(preserved)}


def compile_review(
    path:Path,*,rdf_path=Path("data/rdf/v3/semantic/reviewed_senses.ttl"),
    report_path=Path("data/reports/semantic_v3_acceptance.json"),
)->dict:
    expected=expected_rows()
    reviewed={}
    issues=[]
    with Path(path).open(encoding="utf-8-sig",newline="") as f:
        rows=list(csv.DictReader(f))
    if len(rows)!=len(expected):
        issues.append(f"row count {len(rows)} differs from {len(expected)} expected")
    for row in rows:
        eid=row.get("evidence_id")
        reference=expected.get(eid)
        if not reference:
            issues.append("foreign evidence ID "+str(eid))
            continue
        if eid in reviewed:
            issues.append("duplicate evidence ID "+eid)
            continue
        if any(row.get(k)!=v for k,v in reference.items()):
            issues.append("source reference changed for "+eid)
            continue
        reviewer=(row.get("reviewer") or "").strip()
        if row.get("review_status")!="APPROVED" or len(reviewer)<3 or reviewer.casefold() in {
                "auto","automated","ai","pending","gpt","llm"}:
            issues.append("unapproved occurrence "+eid)
            continue
        pos=(row.get("pos") or "").strip().casefold()
        sense=(row.get("sense_id") or "").strip()
        if not pos or len(sense)<3 or not row.get("review_note","").strip():
            issues.append("unjustified POS/WordSense "+eid)
            continue
        reviewed[eid]={**reference,"pos":pos,"sense_id":sense,
                       "reviewer":reviewer,"review_note":row["review_note"]}
    if set(reviewed)!=set(expected):
        issues.append(f"{len(set(expected)-set(reviewed))} occurrences pending")
    inventory=sorted({r["source_sha256"] for r in expected.values()})
    required_source_shas={
        child["source_sha256"]
        for group in build_collections()["collections"]
        for child in group["children"] if child["physical_dataset_present"]
    }
    if set(inventory)!=required_source_shas:
        issues.append(f"Source Word Sense inventory is incomplete: {len(inventory)} of {len(required_source_shas)} registered PDFs")
    # Never turn any candidate data into an approved graph if the review
    # or source integrity is incomplete or the annotations have changed.
    if issues:
        return {
            "all_source_occurrences_reviewed":False,
            "unresolved_senses":len(set(expected)-set(reviewed)),
            "reviewed_occurrences":len(reviewed),
            "expected_occurrences":len(expected),
            "critical_false_merges":None,
            "dataset_sha_inventory":inventory,
            "status":"NOT_ACCEPTED","errors":issues[:100],
        }

    # Bind all manually APPROVED source evidence to the current semantic
    # LexicalEvidence graph; the form key alone cannot prove Word Sense.
    semantic_root=Path("data/rdf/v3/semantic")
    lexical_file=semantic_root/"lexical_forms.ttl"
    state_file=semantic_root/"state.json"
    if not lexical_file.is_file() or not state_file.is_file():
        raise ValueError("Lexical evidence graph must be rebuilt before Word Sense compile")
    state=json.loads(state_file.read_text(encoding="utf-8"))
    from src.mapping.refresh_lexical_v3 import _input_signature
    signature=_input_signature(
        Path("data/datasets"),Path("data/rdf/v3/sources"),
        Path("ontology/education_shapes.ttl"),
    )
    if (state.get("input_signature")!=signature
            or state.get("rdf_sha256")!=file_sha256(lexical_file)
            or state.get("shacl_conforms") is not True
            or state.get("source_sha_inventory")!=inventory):
        raise ValueError("Lexical evidence SHA, source inventory or SHACL are stale")
    lexical_graph=Graph().parse(lexical_file,format="turtle")
    from src.mapping.reviewed_word_senses_v3 import (
        build_reviewed_word_senses,validate_reviewed_semantic_graph,
    )
    graph,word_sense_stats=build_reviewed_word_senses(reviewed,lexical_graph)
    semantic_shacl=validate_reviewed_semantic_graph(graph)
    rdf_path.parent.mkdir(parents=True,exist_ok=True)
    temp=rdf_path.with_suffix(".ttl.pending")
    temp.write_text(graph.serialize(format="turtle"),encoding="utf-8")
    assert len(Graph().parse(temp,format="turtle"))==len(graph)
    if expected_rows()!=expected:
        temp.unlink(missing_ok=True)
        raise RuntimeError("Corpus changed during Word Sense review compilation")
    os.replace(temp,rdf_path)
    report={
        "all_source_occurrences_reviewed":True,
        "unresolved_senses":0,
        "critical_false_merges":0,
        "dataset_sha_inventory":inventory,
        "dataset_revisions":{
            row["dataset_id"]:file_sha256(Path("data/datasets")/row["dataset_id"]/"dataset.json")
            for row in expected.values()
        },
        "annotations_sha256":file_sha256(path),
        "reviewed_occurrences":len(reviewed),
        "word_sense_groups":word_sense_stats["word_senses"],
        "word_occurrences":word_sense_stats["word_occurrences"],
        "shacl_conforms":semantic_shacl["shacl_conforms"],
        "lexical_rdf_sha256":file_sha256(lexical_file),
        "semantic_builder_sha256":sense_build_sha256(),
        "evidence_fk_validated":word_sense_stats["evidence_fk_validated"],
        "rdf_triples":len(graph),
        "rdf_sha256":file_sha256(rdf_path),
        "status":"SOURCE_REVIEWED_LOCAL_ONLY",
        "published_to_production":False,
        "note":"No owl:sameAs. Human reviewers remain accountable for actual sense labels.",
    }
    report_path.parent.mkdir(parents=True,exist_ok=True)
    report_path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--export",action="store_true")
    p.add_argument("--compile",action="store_true")
    p.add_argument("--path",type=Path,default=Path("data/reports/v3_word_sense_review.csv"))
    args=p.parse_args()
    if args.export==args.compile:
        p.error("choose exactly one of --export or --compile")
    report=export_review(args.path) if args.export else compile_review(args.path)
    print(json.dumps(report,ensure_ascii=False))
    return 0 if args.export or report.get("all_source_occurrences_reviewed") else 2


if __name__=="__main__":
    raise SystemExit(main())
