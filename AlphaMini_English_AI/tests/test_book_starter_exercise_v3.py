"""Book Starter Exercise has source PK/FK but never guessed Unit/Lesson."""
from types import SimpleNamespace
from rdflib import Graph,URIRef,RDF,Namespace
from src.mapping.unplaced_entities_v3 import preserve_unplaced_entities

EX=Namespace("https://alphamini.edu.vn/ontology#")


def _details(page:int=8):
    return [{"stable_key":"GS-EXERCISE-1","block_id":"block-test-1",
             "page_number":page,"label":"1.",
             "class_uri":str(EX.Exercise)}]


def test_starter_exercise_source_backed_without_part_of_unit():
    uri=URIRef("urn:block:1")
    page_uri=URIRef("urn:page:8")
    provenance=SimpleNamespace(block_uri_by_id={"block-test-1":uri},
                               page_uri_by_number={8:page_uri})
    graph,stats=preserve_unplaced_entities(
        _details(),source_sha256="a"*64,
        book_uri="urn:book:g3v1",
        provenance=provenance,
        source_zones={"book_starter_pages":{7,8,9}},
    )
    assert len(list(graph.subjects(RDF.type,EX.BookStarterExercise)))==1
    assert stats["book_starter_exercises"]==1
    assert stats["remaining_unplaced_entity_count"]==0
    assert not list(graph.triples((None,EX.partOfUnit,None)))
    assert list(graph.objects(None,EX.sourceBlock))==[uri]


def test_no_starter_evidence_stays_unplaced():
    provenance=SimpleNamespace(block_uri_by_id={"block-test-1":URIRef("urn:block:1")},
                               page_uri_by_number={8:URIRef("urn:page:8")})
    graph,stats=preserve_unplaced_entities(
        _details(),source_sha256="a"*64,
        book_uri="urn:book:g3v1",provenance=provenance,
        source_zones={"book_starter_pages":set()},
    )
    assert len(list(graph.subjects(RDF.type,EX.UnplacedEntity)))==1
    assert stats["remaining_unplaced_entity_count"]==1


def test_duplicate_physical_occurrences_are_rejected_not_merged():
    provenance=SimpleNamespace(block_uri_by_id={"block-test-1":URIRef("urn:block:1")},
                               page_uri_by_number={8:URIRef("urn:page:8")})
    import pytest
    with pytest.raises(ValueError,match="same physical block"):
        preserve_unplaced_entities(
            _details()*2,source_sha256="a"*64,book_uri="urn:book",
            provenance=provenance,source_zones={"book_starter_pages":{8}},
        )
