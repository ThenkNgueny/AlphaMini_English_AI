"""Protect reviewed identity decisions during isolated Fuseki publication.

This graph records justified decisions to KEEP DISTINCT source occurrences.
It is not an owl:sameAs graph or a substitute for approved WordSense labels.
Cross-graph SourceBlock FKs are verified against the exact eight source graphs.
"""
from __future__ import annotations

import json
from pathlib import Path

from rdflib import Graph, RDF
from rdflib.namespace import OWL

from src.kb.compile_identity_reviews_v3 import REVIEWED_IDENTITIES_URI
from src.kb.incremental_v3 import file_sha256
from src.kb.review_fingerprints_v3 import identity_review_build_sha256
from src.mapping.reviewed_word_senses_v3 import EX
from src.ontology.shacl_validator import validate_graph

SOURCE_URI_PREFIX="urn:alphamini:kb-v3:source:"


def candidate_identity_resolution(
    *,source_graphs:dict[str,Graph],
    dataset_root:Path=Path("data/datasets"),
    rdf_root:Path=Path("data/rdf/v3/sources"),
    reviewed_ttl:Path=Path("data/rdf/v3/semantic/reviewed_identities.ttl"),
    report_path:Path=Path("data/reports/identity_v3_acceptance.json"),
    review_csv:Path=Path("data/reports/v3_identity_collision_review.csv"),
    shapes_path:Path=Path("ontology/education_shapes.ttl"),
)->tuple[str,Graph]|None:
    if not all(p.is_file() for p in (reviewed_ttl,report_path,review_csv,shapes_path)):
        return None
    report=json.loads(report_path.read_text(encoding="utf-8"))
    if not all((
        report.get("status")=="INDEPENDENT_SOURCE_IDENTITY_REVIEWED",
        report.get("all_unknown_reviewed") is True,
        report.get("unresolved_unknown_count")==0,
        report.get("shacl_conforms") is True,
        report.get("identity_builder_sha256")==identity_review_build_sha256(),
        report.get("ontology_shapes_sha256")==file_sha256(shapes_path),
        report.get("unknowns_preserved_as_distinct_occurrences") is True,
        report.get("rdf_sha256")==file_sha256(reviewed_ttl),
        report.get("annotations_sha256")==file_sha256(review_csv),
    )):
        return None
    dataset_revisions={
        p.parent.name:file_sha256(p)
        for p in dataset_root.glob("ds-*/dataset.json")
    }
    source_shas={
        json.loads(p.read_text(encoding="utf-8"))["source_sha256"]
        for p in dataset_root.glob("ds-*/dataset.json")
    }
    if len(dataset_revisions)!=8 or (
        report.get("dataset_revisions")!=dataset_revisions or
        report.get("source_sha_inventory")!=sorted(source_shas) or
        set(source_graphs)!={SOURCE_URI_PREFIX+sha for sha in source_shas}
    ):
        return None
    ledgers={
        sha:file_sha256(rdf_root/sha/"identity_collisions.json")
        for sha in source_shas
    }
    if report.get("ledger_revisions")!=ledgers:
        return None
    graph=Graph().parse(reviewed_ttl,format="turtle")
    if len(graph)!=report.get("rdf_triples"):
        raise ValueError("Reviewed identity RDF triple count mismatch")
    if list(graph.triples((None,OWL.sameAs,None))):
        raise ValueError("Unsafe identity merge: owl:sameAs forbidden")
    validate=validate_graph(
        graph,shapes_graph=Graph().parse(shapes_path,format="turtle")
    )
    if not validate.conforms:
        raise ValueError("Reviewed identity graph SHACL violation")
    decisions=list(graph.subjects(RDF.type,EX.ReviewedIdentityResolution))
    if len(decisions)!=report.get("reviewed_unknown_count"):
        raise ValueError("Reviewed identity node count mismatch")
    ids=set()
    for node in decisions:
        keys=set(graph.objects(node,EX.identityReviewId))
        verdict=set(graph.objects(node,EX.identityReviewDecision))
        sources=set(graph.objects(node,EX.identityReviewSha256))
        reviewers=set(graph.objects(node,EX.identityReviewer))
        left=set(graph.objects(node,EX.firstEvidenceBlock))
        right=set(graph.objects(node,EX.secondEvidenceBlock))
        if not all(len(x)==1 for x in (keys,verdict,sources,reviewers,left,right)):
            raise ValueError(f"Incomplete reviewed identity PK/FK: {node}")
        if str(next(iter(verdict)))!="KEEP_DISTINCT_OCCURRENCES":
            raise ValueError("Unsupported identity merge decision")
        review_id=str(next(iter(keys)))
        if review_id in ids:
            raise ValueError("Duplicate identity review key")
        ids.add(review_id)
        sha=str(next(iter(sources)))
        parent=source_graphs.get(SOURCE_URI_PREFIX+sha)
        if parent is None:
            raise ValueError("Missing physical source graph for identity")
        a=next(iter(left))
        b=next(iter(right))
        if a==b or (a,RDF.type,EX.SourceBlock) not in parent or (
                b,RDF.type,EX.SourceBlock) not in parent:
            raise ValueError(f"Identity points to missing SourceBlock: {node}")
    return REVIEWED_IDENTITIES_URI,graph
