"""G2 Track 66 may attach verified Unit 15, never an inferred Lesson."""
from types import SimpleNamespace
from rdflib import Graph,Namespace,RDF,URIRef
from src.mapping.unplaced_headings_v3 import preserve_unplaced_headings
from src.mapping.source_zones_v3 import unambiguous_unit_for_page

EX=Namespace("https://alphamini.edu.vn/ontology#")


def test_one_real_unit_on_page_allows_unit_direct_track_without_lesson():
    sha="a"*64
    blockid="d"+sha[:24]+"-p0066-b0006"
    source_page=URIRef("urn:page:66")
    source_block=URIRef("urn:block:66")
    unit=URIRef("urn:real:unit:15")
    graph=Graph()
    graph.add((unit,RDF.type,EX.Unit))
    graph.add((unit,EX.sourcePage,source_page))
    prov=SimpleNamespace(block_uri_by_id={blockid:source_block},
                         page_uri_by_number={66:source_page})
    mapping=unambiguous_unit_for_page(graph,prov)
    assert mapping=={66:str(unit)}
    stats={
        "unplaced_heading_nodes":[{"block_id":blockid,
            "page_number":66,"instance":"urn:test:track",
            "classification":"track","canonical_label_en":"Track"}],
        "parent_status":{"gaps":[{"instance_uri":"urn:test:track",
            "verdict":"algorithm_error","missing_targets":["Lesson"]}]},
    }
    restored,report=preserve_unplaced_headings(
        stats,source_sha256=sha,book_uri="urn:book:grade2",
        provenance=prov,unambiguous_unit_for_page=mapping,
    )
    node=next(restored.subjects(RDF.type,EX.UnitDirectTrack))
    assert (node,EX.partOfUnit,unit) in restored
    assert not list(restored.triples((None,EX.belongsTo,None)))
    assert report["remaining_hierarchy_issues"]==0


def test_two_units_on_same_page_disallow_any_parent_guess():
    graph=Graph()
    page=URIRef("urn:page:66")
    for n in (14,15):
        unit=URIRef(f"urn:unit:{n}")
        graph.add((unit,RDF.type,EX.Unit))
        graph.add((unit,EX.sourcePage,page))
    prov=SimpleNamespace(page_uri_by_number={66:page})
    assert unambiguous_unit_for_page(graph,prov)=={}
