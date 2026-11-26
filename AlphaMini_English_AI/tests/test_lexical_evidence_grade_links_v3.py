"""Grade/Book/SourcePage provenance and noisy OCR quarantine for LexicalForms."""
from __future__ import annotations
import json
from pathlib import Path
from types import SimpleNamespace

from rdflib import Graph, Literal, RDF
from rdflib.namespace import OWL

from src.kb.incremental_v3 import file_sha256, mapping_build_sha256
from src.mapping import corpus_lexical_links_v3 as mapping

EX=mapping.EX
RES=mapping.RES


def test_lexical_evidence_linked_only_to_verified_source_grade_book_page(tmp_path,monkeypatch):
    sha="e"*64
    ds=tmp_path/"datasets"/("ds-"+sha[:16])
    ds.mkdir(parents=True)
    root=tmp_path/"rdf"/sha
    root.mkdir(parents=True)
    page=RES["SYNTHETIC_PAGE_001"]
    block=RES["SYNTHETIC_BLOCK_001"]
    block2=RES["SYNTHETIC_BLOCK_002"]
    source=Graph()
    source.add((page,RDF.type,EX.SourcePage))
    for uri,key in [(block,"db001"),(block2,"db002")]:
        source.add((uri,RDF.type,EX.SourceBlock))
        source.add((uri,EX.partOfPage,page))
        source.add((uri,EX.sourceBlockId,Literal(key)))
    rdf=root/"source.ttl"
    rdf.write_text(source.serialize(format="turtle"),encoding="utf8")
    dataset={
        "source_filename":"Tieng Anh 7 Global Success Tap 1.pdf",
        "source_sha256":sha,
        "pages":[{"page_number":1,"blocks":[
            {"block_id":"db001","normalized_text":"apple","content_type":"vocabulary"},
            {"block_id":"db002","normalized_text":"(1)","content_type":"vocabulary"},
        ]}],
    }
    path=ds/"dataset.json"
    path.write_text(json.dumps(dataset),encoding="utf8")
    shape=tmp_path/"shapes.ttl"
    shape.write_text("@prefix ex: <https://alphamini.edu.vn/ontology#> .",encoding="utf8")
    state={
        "dataset_sha256":file_sha256(path),
        "shapes_sha256":file_sha256(shape),
        "mapping_builder_sha256":mapping_build_sha256(),
        "rdf_sha256":file_sha256(rdf),
        "shacl_conforms":True,
    }
    (root/"state.json").write_text(json.dumps(state),encoding="utf8")
    monkeypatch.setattr(mapping,"validate_disk_dataset",lambda p:SimpleNamespace(
        dataset_id="ds-"+sha[:16],sha256=sha,seen_blocks=("db001","db002")
    ))
    graph,report=mapping.build_lexical_links(
        datasets_root=ds.parent,rdf_root=root.parent,shapes=shape
    )
    lexical=list(graph.subjects(RDF.type,EX.LexicalForm))
    evidences=list(graph.subjects(RDF.type,EX.LexicalEvidence))
    assert len(lexical)==1 and len(evidences)==1
    evidence=evidences[0]
    assert (evidence,EX.lexicalEvidenceInBook,RES["GS-G7-B1"]) in graph
    assert (evidence,EX.lexicalEvidenceInGrade,RES["GS-G7"]) in graph
    assert (evidence,EX.lexicalEvidenceSourcePage,page) in graph
    assert (evidence,EX.sourceBlock,block) in graph
    assert report["ambiguous_block_evidence_count"]==1
    assert report["suppressed_unverified_surface_forms"]==1
    assert report["unlinked_review_occurrences"][0]["block_id"]=="db002"
    assert not list(graph.triples((None,OWL.sameAs,None)))


def test_lexical_evidence_owl_and_shape_contract():
    from rdflib.namespace import SH
    ont=Graph().parse("ontology/education.ttl",format="turtle")
    shape=Graph().parse("ontology/education_shapes.ttl",format="turtle")
    for prop in (
        EX.lexicalEvidenceInBook,EX.lexicalEvidenceInGrade,
        EX.lexicalEvidenceSourcePage,
    ):
        assert (prop,RDF.type,OWL.ObjectProperty) in ont
        assert list(shape.subjects(SH.path,prop))
