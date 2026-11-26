"""Regressions for ambiguous same-key mapping into distinct RDF resources."""
from dataclasses import replace
from src.mapping.linking import link
from src.mapping.entity_extractor import EntitySuggestion
from src.ontology.loader import ONTOLOGY_NS, RESOURCE_NS
from src.mapping.triple_builder import build_triples
from rdflib import RDF, URIRef
from tests.test_linking import _node


def entry(*, block="b1", page=1, translation="quyen sach", source="book. quyen sach", related=None):
    key = "GS-VOCAB-book"
    return EntitySuggestion(
        kind="vocabulary", class_uri=f"{ONTOLOGY_NS}VocabularyItem",
        label="book", label_alt=translation, stable_key=key,
        instance_uri=f"{RESOURCE_NS}{key}", source_text=source,
        page_number=page, reading_order=2, related_node_uri=related,
        confidence=0.95, block_id=block,
    )


def test_conflicting_glosses_remain_distinct_and_source_traceable():
    original = entry()
    conflicting = entry(block="b2", page=9, translation="dat truoc", source="book. dat truoc")
    stats = {}
    _, entities = link([], [original, conflicting], stats=stats)
    assert len(entities) == 2
    assert entities[0].instance_uri != entities[1].instance_uri
    assert {e.block_id for e in entities} == {"b1", "b2"}
    assert stats["ambiguous_collision_count"] == 1
    assert stats["ambiguous_collisions"][0]["decision"] == "UNKNOWN"
    assert stats["deduplicated"] == 0


def test_cross_unit_same_label_does_not_produce_one_identity():
    a = entry(related=f"{RESOURCE_NS}GS-UNIT-1")
    b = entry(block="b2", page=8, related=f"{RESOURCE_NS}GS-UNIT-2")
    u1 = _node(sk="GS-UNIT-1", page=1, ro=1, class_name="Unit")
    u2 = _node(sk="GS-UNIT-2", page=8, ro=1, class_name="Unit")
    _, entities = link([u1, u2], [a, b], unit_context={1: 1, 8: 2})
    assert len(entities) == 2
    assert entities[0].instance_uri != entities[1].instance_uri


def test_unattached_same_headword_in_different_units_does_not_merge():
    u1 = _node(sk="GS-UNIT-1", page=1, ro=1, class_name="Unit")
    u2 = _node(sk="GS-UNIT-2", page=8, ro=1, class_name="Unit")
    a = entry()
    b = entry(block="b2", page=8)
    _, entities = link([u1, u2], [a, b], unit_context={1: 1, 8: 2})
    assert len(entities) == 2
    assert {e.related_node_uri for e in entities} == {u1.instance_uri, u2.instance_uri}


def test_matching_evidence_retains_legacy_identity_and_page_coverage():
    a = entry()
    b = entry(block="b2", page=8)
    stats = {}
    _, entities = link([], [a, b], stats=stats)
    assert len(entities) == 1
    assert entities[0].instance_uri == f"{RESOURCE_NS}GS-VOCAB-book"
    assert entities[0].page_numbers == (1, 8)
    assert stats["deduplicated"] == 1


def test_collision_uri_is_deterministic_across_repeated_runs():
    a = entry()
    b = entry(block="b2", page=8, translation="dat truoc")
    _, first = link([], [a, b])
    _, second = link([], [a, b])
    assert [(x.stable_key, x.instance_uri) for x in first] == [
        (x.stable_key, x.instance_uri) for x in second
    ]



def test_collision_rdf_retains_two_typed_resources():
    original = entry()
    conflict = entry(block="b2", page=9, translation="dat truoc", source="book. dat truoc")
    _, entities = link([], [original, conflict])
    graph = build_triples([], entities)
    subjects = {URIRef(e.instance_uri) for e in entities}
    assert len(subjects) == 2
    for subject in subjects:
        assert (subject, RDF.type, URIRef(f"{ONTOLOGY_NS}VocabularyItem")) in graph
    assert len({e.label_alt for e in entities}) == 2



def test_reviewed_pos_disagreement_blocks_false_merge():
    a = replace(entry(), pos="NOUN", sense_id="container")
    b = replace(entry(block="b2", page=9), pos="VERB", sense_id="reserve")
    stats = {}
    _, entities = link([], [a, b], stats=stats)
    assert len(entities) == 2
    assert stats["ambiguous_collision_count"] == 1


def test_partial_sense_evidence_remains_unknown():
    a = replace(entry(), pos="NOUN", sense_id="container")
    b = replace(entry(block="b2", page=9), pos="NOUN")
    _, entities = link([], [a, b])
    assert len(entities) == 2


def test_identical_reviewed_word_sense_may_coalesce_in_same_scope():
    a = replace(entry(), pos="NOUN", sense_id="container")
    b = replace(entry(block="b2", page=9), pos="NOUN", sense_id="container")
    _, entities = link([], [a, b])
    assert len(entities) == 1
    assert entities[0].page_numbers == (1, 9)
