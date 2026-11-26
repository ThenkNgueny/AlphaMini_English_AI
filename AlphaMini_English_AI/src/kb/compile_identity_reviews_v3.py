"""Compile independently approved identity collision review into RDF.

Review policy:
- Earlier NO_MATCH remains physically distinct; do not re-merge.
- UNKNOWN requires a human source-backed verdict KEEP_DISTINCT_OCCURRENCES.
- If reviewer believes two physical occurrences are the SAME structural
  entity, this implementation must be corrected at Mapping, not hidden
  by a CSV flag.
- WordSense is adjudicated separately by approved POS+sense_id evidence.
No reviewer name or decision is filled by the assistant/automatic system.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
from pathlib import Path

from rdflib import Graph, Literal, Namespace, RDF, RDFS
from rdflib.namespace import OWL, XSD

from src.kb.incremental_v3 import file_sha256
from src.kb.review_fingerprints_v3 import identity_review_build_sha256
from src.mapping.reviewed_word_senses_v3 import EX, RES
from src.ontology.shacl_validator import validate_graph
from scripts.review_identity_collisions_v3 import expected_collisions

REVIEWED_IDENTITIES_URI="urn:alphamini:kb-v3:reviewed-identity-resolutions"


def compile_identity_reviews(
    *,csv_path:Path=Path("data/reports/v3_identity_collision_review.csv"),
    rdf_root:Path=Path("data/rdf/v3/sources"),
    dataset_root:Path=Path("data/datasets"),
    out_ttl:Path=Path("data/rdf/v3/semantic/reviewed_identities.ttl"),
    report_path:Path=Path("data/reports/identity_v3_acceptance.json"),
    shapes_path:Path=Path("ontology/education_shapes.ttl"),
)->dict:
    expected=expected_collisions(dataset_root=dataset_root,rdf_root=rdf_root)
    with csv_path.open(encoding="utf-8-sig",newline="") as f:
        rows=list(csv.DictReader(f))
    if len(rows)!=len(expected):
        raise ValueError(f"Identity reviewer CSV has {len(rows)} rows; expected {len(expected)}")
    approved={}
    issues=[]
    for row in rows:
        key=hashlib.sha256(
            (row.get("source_sha256","")+"|"+row.get("first_block_id","")+"|"+
             row.get("block_id","")+"|"+row.get("candidate_key","")).encode("utf-8")
        ).hexdigest()
        source=expected.get(key)
        if source is None or key in approved:
            issues.append(f"unknown or duplicate collision record {key}")
            continue
        if any(row.get(k)!=value for k,value in source.items()):
            issues.append(f"tampered collision evidence {key}")
            continue
        # Real contradictions are NO_MATCH already; they need no new
        # identity-reconciliation claim and cannot become MATCH.
        if source["original_decision"]!="UNKNOWN":
            approved[key]=(source,None,None,None)
            continue
        reviewer=row.get("reviewer","").strip()
        decision=row.get("reviewed_decision","").strip()
        rationale=row.get("review_note","").strip()
        if (row.get("review_status")!="APPROVED" or
            len(reviewer)<3 or reviewer.casefold() in
            ("ai","auto","automated","pending","gpt","llm") or
            decision!="KEEP_DISTINCT_OCCURRENCES" or len(rationale)<10):
            issues.append(f"human identity decision missing/unsupported for {key}")
            continue
        approved[key]=(source,decision,reviewer,rationale)
    if issues or len(approved)!=len(expected):
        return {
            "status":"AWAITING_HUMAN_IDENTITY_REVIEW",
            "total_collisions":len(expected),
            "reviewed":len(approved),
            "unresolved_unknown_count":sum(
                row["original_decision"]=="UNKNOWN"
                for key,row in expected.items() if key not in approved
            ),
            "errors":issues[:60],
            "approved_by_automatic_system":0,
        }
    graph=Graph()
    block_index={}
    for source in {row["source_sha256"] for row in expected.values()}:
        ttl=rdf_root/source/"source.ttl"
        state=rdf_root/source/"state.json"
        if not (ttl.exists() and state.exists()):
            raise ValueError(f"RDF source graph incomplete: {source}")
        snapshot=json.loads(state.read_text(encoding="utf-8"))
        if snapshot.get("rdf_sha256")!=file_sha256(ttl):
            raise ValueError(f"Source graph changed since identity review: {source}")
        g=Graph().parse(ttl,format="turtle")
        blocks={}
        for subject in g.subjects(RDF.type,EX.SourceBlock):
            ids=set(g.objects(subject,EX.sourceBlockId))
            if len(ids)!=1:
                raise ValueError(f"Ambiguous SourceBlock RDF PK: {source}")
            key=str(next(iter(ids)))
            if key in blocks:
                raise ValueError(f"Duplicate SourceBlock RDF PK: {source}/{key}")
            blocks[key]=subject
        block_index[source]=blocks
    for key,(source,decision,reviewer,rationale) in sorted(approved.items()):
        if source["original_decision"]!="UNKNOWN":
            continue
        sha=source["source_sha256"]
        first=block_index[sha].get(source["first_block_id"])
        second=block_index[sha].get(source["block_id"])
        if first is None or second is None or first==second:
            raise ValueError(f"Unverifiable pair of physical source blocks: {key}")
        instance=RES[f"GS-IDENTITY-REVIEW-{key[:32]}"]
        graph.add((instance,RDF.type,EX.ReviewedIdentityResolution))
        graph.add((instance,EX.identityReviewId,Literal(key,datatype=XSD.string)))
        graph.add((instance,EX.identityReviewDecision,Literal(decision,datatype=XSD.string)))
        graph.add((instance,EX.identityReviewer,Literal(reviewer,datatype=XSD.string)))
        graph.add((instance,EX.identityReviewSha256,Literal(sha,datatype=XSD.string)))
        graph.add((instance,EX.firstEvidenceBlock,first))
        graph.add((instance,EX.secondEvidenceBlock,second))
        graph.add((instance,RDFS.label,Literal(source["candidate_key"])))
        graph.add((instance,RDFS.comment,Literal(rationale)))
    shapes=Graph().parse(shapes_path,format="turtle")
    check=validate_graph(graph,shapes_graph=shapes)
    if not check.conforms:
        raise ValueError("Reviewed identity graph SHACL FAIL: "+check.violations_text[:900])
    if list(graph.triples((None,OWL.sameAs,None))):
        raise ValueError("Refusing owl:sameAs for reviewed identity decisions")
    if len(approved)!=len(expected):
        raise ValueError("Identity evidence changed during validation")
    out_ttl.parent.mkdir(parents=True,exist_ok=True)
    pending=out_ttl.with_suffix(".ttl.pending")
    pending.write_text(graph.serialize(format="turtle"),encoding="utf-8")
    if len(Graph().parse(pending,format="turtle"))!=len(graph):
        pending.unlink(missing_ok=True)
        raise ValueError("Reviewed identity RDF roundtrip failed")
    # Changes in the originating SHA Dataset or collision ledgers
    # invalidate all previously authored reviewer decisions.
    if expected_collisions(dataset_root=dataset_root,rdf_root=rdf_root)!=expected:
        pending.unlink(missing_ok=True)
        raise RuntimeError("Identity evidence changed during compilation")
    os.replace(pending,out_ttl)
    dataset_revisions={
        p.parent.name:file_sha256(p)
        for p in dataset_root.glob("ds-*/dataset.json")
    }
    ledgers={
        data["source_sha256"]:file_sha256(rdf_root/data["source_sha256"]/"identity_collisions.json")
        for data in (
            json.loads(p.read_text(encoding="utf-8"))
            for p in dataset_root.glob("ds-*/dataset.json")
        )
    }
    result={
        "status":"INDEPENDENT_SOURCE_IDENTITY_REVIEWED",
        "all_unknown_reviewed":True,
        "unresolved_unknown_count":0,
        "reviewed_unknown_count":len(list(graph.subjects(RDF.type,EX.ReviewedIdentityResolution))),
        "total_collision_count":len(expected),
        "source_sha_inventory":sorted(ledgers),
        "dataset_revisions":dataset_revisions,
        "ledger_revisions":ledgers,
        "annotations_sha256":file_sha256(csv_path),
        "rdf_sha256":file_sha256(out_ttl),
        "rdf_triples":len(graph),
        "shacl_conforms":True,
        "identity_builder_sha256":identity_review_build_sha256(),
        "ontology_shapes_sha256":file_sha256(shapes_path),
        "production_written":False,
        "unknowns_preserved_as_distinct_occurrences":True,
        "no_semantic_merge_without_word_sense":True,
    }
    report_path.parent.mkdir(parents=True,exist_ok=True)
    report_path.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return result
