"""Book-level appendix is not a Unit; source provenance must remain intact."""
from types import SimpleNamespace
from rdflib import URIRef, Namespace, RDF, Literal
from src.mapping.unplaced_headings_v3 import preserve_unplaced_headings

EX=Namespace("https://alphamini.edu.vn/ontology#")

def test_wordlist_appendix_uses_book_fk_not_fake_unit():
    sha="a"*64
    b="d"+sha[:24]+"-p0074-b0001"
    resource="urn:proof:sourceblock"
    p="urn:proof:sourcepage"
    ev="urn:proof:heading"
    provenance=SimpleNamespace(block_uri_by_id={b:URIRef(resource)},
                               page_uri_by_number={74:URIRef(p)})
    graph,report=preserve_unplaced_headings(
        {"unplaced_heading_nodes":[{"block_id":b,"page_number":74,
              "instance":ev,"classification":"wordlist",
              "canonical_label_en":"Wordlist"}],
         "parent_status":{"gaps":[{"instance_uri":ev,
             "verdict":"missing_source_data","missing_targets":["Unit","Lesson"]}]}},
        source_sha256=sha,book_uri="https://alphamini.edu.vn/resource/GS-G3-B2",
        provenance=provenance,
    )
    uri=next(graph.subjects(RDF.type,EX.BookWordlist))
    assert (uri,EX.partOfBook,URIRef("https://alphamini.edu.vn/resource/GS-G3-B2")) in graph
    assert (uri,EX.sourceBlock,URIRef(resource)) in graph
    assert (uri,EX.originalHeadingScopeStatus,Literal("missing_source_data")) in graph
    assert report["remaining_hierarchy_issues"]==0
    assert not list(graph.triples((None,EX.partOfUnit,None)))
