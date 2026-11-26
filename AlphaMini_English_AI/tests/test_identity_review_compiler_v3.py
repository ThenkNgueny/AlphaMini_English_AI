"""Approved collision decisions have source FKs; no sameAs or silent merging."""
import csv
import hashlib
import json
from pathlib import Path

from rdflib import Graph, Literal, RDF, URIRef
from rdflib.namespace import OWL

from scripts.review_identity_collisions_v3 import FIELDS
from src.kb.compile_identity_reviews_v3 import compile_identity_reviews
from src.kb.incremental_v3 import file_sha256
from src.mapping.reviewed_word_senses_v3 import EX


def setup(tmp_path,monkeypatch):
    sha="a"*64
    folder=tmp_path/"datasets"/("ds-"+sha[:16])
    folder.mkdir(parents=True)
    (folder/"dataset.json").write_text(json.dumps({"source_sha256":sha}),encoding="utf-8")
    rdf_root=tmp_path/"rdf"
    container=rdf_root/sha
    container.mkdir(parents=True)
    g=Graph()
    for n in ("block-a","block-b"):
        node=URIRef("urn:sourceblock:"+n)
        g.add((node,RDF.type,EX.SourceBlock))
        g.add((node,EX.sourceBlockId,Literal(n)))
    g.serialize(destination=container/"source.ttl",format="turtle")
    (container/"state.json").write_text(json.dumps({
        "rdf_sha256":file_sha256(container/"source.ttl"),
    }),encoding="utf-8")
    (container/"identity_collisions.json").write_text("{}",encoding="utf-8")
    source={
        "source_sha256":sha,"dataset_id":folder.name,
        "first_block_id":"block-a","block_id":"block-b",
        "first_page_number":"1","page_number":"2",
        "candidate_key":"word-unknown","scoped_key":"word-unknown-occ2",
        "original_decision":"UNKNOWN","original_reason":"insufficient evidence",
        "first_source_text":"bank","second_source_text":"bank",
    }
    evidence_sha=hashlib.sha256(json.dumps(
        source,ensure_ascii=False,sort_keys=True
    ).encode("utf-8")).hexdigest()
    source["evidence_sha256"]=evidence_sha
    key=hashlib.sha256(
        (sha+"|block-a|block-b|word-unknown").encode("utf-8")
    ).hexdigest()
    import src.kb.compile_identity_reviews_v3 as compiler
    monkeypatch.setattr(compiler,"expected_collisions",lambda **kwargs:{key:source})
    reviewer=tmp_path/"review.csv"
    with reviewer.open("w",encoding="utf-8-sig",newline="") as stream:
        writer=csv.DictWriter(stream,fieldnames=FIELDS)
        writer.writeheader()
        writer.writerow({
            **source,"reviewed_decision":"KEEP_DISTINCT_OCCURRENCES",
            "review_status":"APPROVED","reviewer":"Teacher Nguyen",
            "review_note":"These are distinct source block occurrences.",
        })
    return reviewer,folder,rdf_root


def test_approved_collision_has_two_real_sourceblocks_without_merging(tmp_path,monkeypatch):
    reviewer,folder,rdf_root=setup(tmp_path,monkeypatch)
    args={
        "csv_path":reviewer,"rdf_root":rdf_root,
        "dataset_root":folder.parent,
        "out_ttl":tmp_path/"reviewed_identities.ttl",
        "report_path":tmp_path/"identity_report.json",
        "shapes_path":Path("ontology/education_shapes.ttl"),
    }
    report=compile_identity_reviews(**args)
    assert report["all_unknown_reviewed"] is True
    assert report["reviewed_unknown_count"]==1
    assert report["shacl_conforms"] is True
    graph=Graph().parse(args["out_ttl"],format="turtle")
    assert len(set(graph.subjects(RDF.type,EX.ReviewedIdentityResolution)))==1
    assert not list(graph.triples((None,OWL.sameAs,None)))


def test_identity_compiler_rejects_unreviewed_or_unsupported_merge(tmp_path,monkeypatch):
    reviewer,folder,rdf_root=setup(tmp_path,monkeypatch)
    with reviewer.open(encoding="utf-8-sig",newline="") as stream:
        rows=list(csv.DictReader(stream))
    rows[0]["reviewed_decision"]="MERGE_SAME_AS"
    with reviewer.open("w",encoding="utf-8-sig",newline="") as stream:
        writer=csv.DictWriter(stream,fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    report=compile_identity_reviews(
        csv_path=reviewer,rdf_root=rdf_root,dataset_root=folder.parent,
        out_ttl=tmp_path/"reviewed_identities.ttl",
        report_path=tmp_path/"identity_report.json",
        shapes_path=Path("ontology/education_shapes.ttl"),
    )
    assert report["status"]=="AWAITING_HUMAN_IDENTITY_REVIEW"
    assert report["unresolved_unknown_count"]==1
    assert not (tmp_path/"reviewed_identities.ttl").exists()
