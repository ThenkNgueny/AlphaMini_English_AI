"""No dropped heading is silently lost in v3; unknown Lesson is not invented."""
from __future__ import annotations

from types import SimpleNamespace

from rdflib import Literal, Namespace, RDF, URIRef
from src.mapping.unplaced_headings_v3 import preserve_unplaced_headings

EX=Namespace("https://alphamini.edu.vn/ontology#")


def _case(block_id:str,reason="algorithm_error"):
    instance="https://alphamini.edu.vn/resource/GS-TRACK-P0006-R0007"
    return {
        "orphan_instances":[instance],
        "unplaced_heading_nodes":[{
            "block_id":block_id,"page_number":6,
            "instance":instance,"classification":"track",
            "canonical_label_en":"Track",
        }],
        "parent_status":{"gaps":[{
            "instance_uri":instance,"page_number":6,
            "verdict":reason,"missing_targets":["Lesson"],
        }]},
    }


def test_virtual_heading_fragment_points_to_original_ocr_sourceblock():
    sha="a"*64
    base="d"+sha[:24]+"-p0006-b0003"
    block_uri="urn:alphamini:source:aaa:block:"+base
    page_uri="urn:alphamini:source:aaa:page:0006"
    provenance=SimpleNamespace(
        block_uri_by_id={base:URIRef(block_uri)},
        page_uri_by_number={6:URIRef(page_uri)},
    )
    graph, report=preserve_unplaced_headings(
        _case(base+"/frag1"),source_sha256=sha,
        book_uri="https://alphamini.edu.vn/resource/GS-G2-B1",
        provenance=provenance,
    )
    nodes=list(graph.subjects(RDF.type,EX.UnplacedHeading))
    assert len(nodes)==1
    assert (nodes[0],EX.sourceBlock,URIRef(block_uri)) in graph
    assert (nodes[0],EX.headingScopeStatus,Literal("algorithm_error")) in graph
    assert report["source_headings_preserved"]==1
    assert report["remaining_hierarchy_issues"]==1
    assert not list(graph.triples((None,EX.partOfUnit,None)))
    assert not list(graph.triples((None,EX.belongsTo,None)))


def test_source_missing_is_never_replaced_with_fake_parent():
    sha="a"*64
    base="d"+sha[:24]+"-p0006-b0003"
    provenance=SimpleNamespace(block_uri_by_id={base:URIRef("urn:block")},
                               page_uri_by_number={6:URIRef("urn:page")})
    graph, report=preserve_unplaced_headings(
        _case(base,"no_parent_in_source"),source_sha256=sha,
        book_uri="https://alphamini.edu.vn/resource/GS-G2-B1",
        provenance=provenance,
    )
    assert report["remaining_hierarchy_issues"]==0
    assert report["source_headings_preserved"]==1
    assert not list(graph.triples((None,EX.partOfUnit,None)))

def test_complete_source_ocr_missing_container_is_preserved_and_flagged():
    """Missing unit banner is not a parser crash nor a fake Unit link."""
    sha="a"*64
    block_id="d"+sha[:24]+"-p0006-b0003"
    block_uri=URIRef("urn:source:block:"+block_id)
    provenance=SimpleNamespace(block_uri_by_id={block_id:block_uri},
                               page_uri_by_number={6:URIRef("urn:source:page:6")})
    graph, report=preserve_unplaced_headings(
        _case(block_id,"missing_source_data"),source_sha256=sha,
        book_uri="https://alphamini.edu.vn/resource/GS-G3-B1",
        provenance=provenance,
    )
    headings=list(graph.subjects(RDF.type,EX.UnplacedHeading))
    assert len(headings)==1
    assert (headings[0],EX.headingScopeStatus,Literal("missing_source_data")) in graph
    assert (headings[0],EX.sourceBlock,block_uri) in graph
    assert report["remaining_hierarchy_issues"]==1
    assert report["unresolved_items"][0]["reason"]=="missing_source_data"
    assert not list(graph.triples((None,EX.partOfUnit,None)))

