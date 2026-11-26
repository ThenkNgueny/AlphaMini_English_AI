"""Source-evidenced book-wide supplements are not Lesson children."""
import json
from pathlib import Path
from types import SimpleNamespace

from rdflib import Literal, Namespace, RDF, URIRef

from src.mapping.source_zones_v3 import source_context_zones
from src.mapping.unplaced_headings_v3 import preserve_unplaced_headings

EX=Namespace("https://alphamini.edu.vn/ontology#")


def test_real_grade_four_has_starter_and_wordlist_source_context():
    data=json.loads(Path("data/datasets/ds-363b9c046091818d/dataset.json").read_text(encoding="utf-8"))
    zones=source_context_zones(data)
    assert {9,10}<=zones["book_starter_pages"]
    assert 80 in zones["book_wordlist_pages"]
    assert 82 in zones["book_wordlist_pages"]
    assert 7 in zones["book_map_pages"]


def test_wordlist_algorithm_error_resolves_only_with_source_zone_evidence():
    sha="a"*64
    b="d"+sha[:24]+"-p0080-b0001"
    inst="urn:proof:wordlist"
    prov=SimpleNamespace(block_uri_by_id={b:URIRef("urn:proof:block")},
                         page_uri_by_number={80:URIRef("urn:proof:page")})
    stats={
        "unplaced_heading_nodes":[{"block_id":b,"page_number":80,
              "classification":"wordlist","instance":inst,
              "canonical_label_en":"Wordlist"}],
        "parent_status":{"gaps":[{"instance_uri":inst,
              "verdict":"algorithm_error","missing_targets":["Lesson"]}]},
    }
    graph,reports=preserve_unplaced_headings(
        stats,source_sha256=sha,book_uri="urn:proof:book",provenance=prov,
        source_zones={"book_wordlist_pages":{80}},
    )
    uri=next(graph.subjects(RDF.type,EX.BookWordlist))
    assert (uri,EX.partOfBook,URIRef("urn:proof:book")) in graph
    assert (uri,EX.sourceBlock,URIRef("urn:proof:block")) in graph
    assert reports["remaining_hierarchy_issues"]==0
    assert not list(graph.triples((None,EX.partOfUnit,None)))

    graph2,reports2=preserve_unplaced_headings(
        stats,source_sha256=sha,book_uri="urn:proof:book",provenance=prov,
        source_zones={"book_wordlist_pages":set()},
    )
    assert reports2["remaining_hierarchy_issues"]==1
    assert not list(graph2.subjects(RDF.type,EX.BookWordlist))


def test_starter_track_in_pdf_no_unit_requires_real_starter_cue():
    sha="b"*64
    b="d"+sha[:24]+"-p0009-b0005"
    inst="urn:proof:track"
    prov=SimpleNamespace(block_uri_by_id={b:URIRef("urn:proof:track-block")},
                         page_uri_by_number={9:URIRef("urn:proof:page")})
    stats={
        "unplaced_heading_nodes":[{"block_id":b,"page_number":9,
              "classification":"track","instance":inst,
              "canonical_label_en":"Track"}],
        "parent_status":{"gaps":[{"instance_uri":inst,
              "verdict":"missing_source_data","missing_targets":["Lesson"]}]},
    }
    graph,reports=preserve_unplaced_headings(
        stats,source_sha256=sha,book_uri="urn:proof:book",provenance=prov,
        source_zones={"book_starter_pages":{9}},
    )
    assert len(list(graph.subjects(RDF.type,EX.BookStarterElement)))==1
    assert reports["remaining_hierarchy_issues"]==0
    assert not list(graph.triples((None,EX.partOfUnit,None)))
