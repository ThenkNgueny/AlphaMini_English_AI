"""Regression: legacy-v3 links require exact PDF SHA and evidence node identity."""
from __future__ import annotations

from rdflib import Graph, Literal, RDF, URIRef
from rdflib.namespace import OWL

from src.kb.legacy_v3_bridge import (
    BRIDGE_URI, EX, RES, SOURCE_PREFIX, build_bridge,
)


SHA = "a" * 64
SHA2 = "b" * 64
OLD = "urn:alphamini:kb:ds-" + SHA[:16] + ":kb-v11:old"
V3 = SOURCE_PREFIX + SHA
B = URIRef(f"urn:alphamini:source:{SHA[:16]}:block:b001")
P = URIRef(f"urn:alphamini:source:{SHA[:16]}:page:0001")


def corpus():
    source = Graph()
    source.add((B, RDF.type, EX.SourceBlock))
    source.add((P, RDF.type, EX.SourcePage))
    cat = Graph()
    cat.add((RES["GS-SOURCE-DATASET-" + SHA], EX.sourceSha256, Literal(SHA)))
    legacy = Graph()
    entity = URIRef("urn:old:term")
    legacy.add((entity, EX.sourceBlock, B))
    legacy.add((entity, EX.sourcePage, P))
    return source, cat, legacy


def test_verified_sha_connects_legacy_graph_to_v3_and_source_nodes():
    source, cat, legacy = corpus()
    bridge, report = build_bridge(
        {OLD: legacy}, {V3: source}, cat, full_hashes={SHA: (1, 1)}
    )
    assert (URIRef(OLD), EX.hasVerifiedSourceDataset,
            RES["GS-SOURCE-DATASET-" + SHA]) in bridge
    assert (URIRef(OLD), EX.hasVerifiedSourceGraph, URIRef(V3)) in bridge
    assert (URIRef("urn:old:term"), EX.verifiedSourceBlock, B) in bridge
    assert (URIRef("urn:old:term"), EX.verifiedSourcePage, P) in bridge
    assert len(report["linked_legacy_graphs"]) == 1
    assert report["verified_block_links"] == 1
    assert report["verified_page_links"] == 1
    assert not list(bridge.triples((None, OWL.sameAs, None)))


def test_old_filename_mismatch_does_not_mislink_sha():
    source, cat, legacy = corpus()
    old = "urn:alphamini:canonical:G4-Tap-1"
    bridge, report = build_bridge(
        {old: legacy}, {V3: source}, cat, full_hashes={SHA: (1, 1)}
    )
    assert len(report["name_scope_mismatches"]) == 1
    assert report["name_scope_mismatches"][0]["verified"] == [1, 1]
    assert (URIRef(old), EX.hasVerifiedSourceGraph, URIRef(V3)) in bridge


def test_unresolved_mixed_and_source_free_graphs_are_not_guessed():
    source, cat, legacy = corpus()
    legacy.add((URIRef(f"urn:alphamini:source:{SHA2[:16]}:page:1"),
                RDF.type, EX.SourcePage))
    bridge, report = build_bridge(
        {"urn:legacy:mixed": legacy, "urn:legacy:none": Graph()},
        {V3: source}, cat, full_hashes={SHA: (1, 1)}
    )
    assert len(report["linked_legacy_graphs"]) == 0
    assert len(report["unmapped_legacy_graphs"]) == 2
    assert not list(bridge.triples((None, EX.hasVerifiedSourceGraph, None)))


def test_only_exact_sourceblock_and_page_uri_may_be_asserted():
    source, cat, legacy = corpus()
    legacy.add((URIRef("urn:old:wrong"), EX.sourceBlock,
                URIRef(f"urn:alphamini:source:{SHA[:16]}:block:not-in-source")))
    bridge, report = build_bridge(
        {OLD: legacy}, {V3: source}, cat, full_hashes={SHA: (1, 1)}
    )
    assert report["verified_block_links"] == 1
    assert not list(bridge.triples(
        (URIRef("urn:old:wrong"), EX.verifiedSourceBlock, None)
    ))




def test_tonghop_curriculum_scope_mapped_without_fake_single_pdf_identity():
    source, cat, _legacy = corpus()
    cat.add((RES.GlobalSuccess, EX.hasGrade, RES["GS-G1"]))
    aggregate = Graph()
    aggregate.add((RES.GlobalSuccess, RDF.type, EX.CurriculumSeries))
    aggregate.add((RES.GlobalSuccess, EX.labelEn, Literal("Global Success")))
    bridge, report = build_bridge(
        {"urn:alphamini:tonghop:global-success": aggregate},
        {V3: source}, cat, full_hashes={SHA:(1,1)},
    )
    graph = URIRef("urn:alphamini:tonghop:global-success")
    assert (graph, EX.hasVerifiedCurriculum, RES.GlobalSuccess) in bridge
    assert len(report["curriculum_only_legacy_graphs"]) == 1
    assert report["unmapped_legacy_graphs"] == []
    assert not list(bridge.triples((graph, EX.hasVerifiedSourceDataset, None)))


def test_bad_catalogue_or_source_inventory_rejected():
    import pytest
    source, cat, legacy = corpus()
    with pytest.raises(ValueError, match="Catalogue"):
        build_bridge({OLD:legacy}, {V3:source}, Graph(),
                     full_hashes={SHA:(1,1)})
    with pytest.raises(ValueError, match="missing"):
        build_bridge({OLD:legacy}, {}, cat, full_hashes={SHA:(1,1)})

def test_entity_representation_link_requires_exact_sha_type_label_and_provenance():
    source, cat, legacy = corpus()
    entity = URIRef(f"urn:alphamini:source:{SHA[:16]}:entity:row0001")
    source.add((entity, RDF.type, EX.VocabularyItem))
    source.add((entity, EX.labelEn, Literal("book")))
    source.add((entity, EX.pageNumber, Literal(7)))
    legacy.add((entity, RDF.type, EX.VocabularyItem))
    legacy.add((entity, EX.labelEn, Literal("book")))
    legacy.add((entity, EX.pageNumber, Literal(7)))
    bridge, report = build_bridge({OLD: legacy}, {V3: source}, cat,
                                  full_hashes={SHA: (1, 1)})
    assert (entity, EX.hasVerifiedEntityInSourceGraph, URIRef(V3)) in bridge
    assert report["verified_entity_links"] == 1
    assert report["owl_same_as_triples"] == 0
    assert not list(bridge.triples((None, OWL.sameAs, None)))


def test_entity_link_rejects_same_label_different_pdf_or_page_conflict():
    source, cat, legacy = corpus()
    good = URIRef(f"urn:alphamini:source:{SHA[:16]}:entity:same")
    source.add((good, RDF.type, EX.VocabularyItem))
    source.add((good, EX.labelEn, Literal("book")))
    legacy.add((good, RDF.type, EX.VocabularyItem))
    legacy.add((good, EX.labelEn, Literal("book")))
    source.add((good, EX.pageNumber, Literal(9)))
    legacy.add((good, EX.pageNumber, Literal(8)))
    bridge, report = build_bridge({OLD: legacy}, {V3: source}, cat,
                                  full_hashes={SHA: (1, 1)})
    assert report["verified_entity_links"] == 0
    assert report["entity_link_conflicts"] == 1
    assert not list(bridge.triples((None, EX.hasVerifiedEntityInSourceGraph, None)))


def test_entity_link_rejects_different_type_label_or_word_sense():
    source, cat, legacy = corpus()
    for idx, old_label, new_label, old_kind, new_kind in (
        (1, "book", "books", EX.VocabularyItem, EX.VocabularyItem),
        (2, "school", "school", EX.VocabularyItem, EX.SentencePattern),
        (3, "can", "can", EX.WordSense, EX.WordSense),
    ):
        uri = URIRef(f"urn:alphamini:source:{SHA[:16]}:entity:{idx}")
        legacy.add((uri, RDF.type, old_kind))
        legacy.add((uri, EX.labelEn, Literal(old_label)))
        source.add((uri, RDF.type, new_kind))
        source.add((uri, EX.labelEn, Literal(new_label)))
    bridge, report = build_bridge({OLD: legacy}, {V3: source}, cat,
                                  full_hashes={SHA: (1, 1)})
    assert report["verified_entity_links"] == 0
    assert not list(bridge.triples((None, EX.hasVerifiedEntityInSourceGraph, None)))

def test_generic_othergs_pdf_label_is_not_a_conflicting_source_sha():
    source, cat, legacy = corpus()
    entity = URIRef(f"urn:alphamini:source:{SHA[:16]}:page:0070")
    for graph in (source, legacy):
        graph.add((entity, RDF.type, EX.SourcePage))
        graph.add((entity, EX.labelEn, Literal("Page 70")))
        graph.add((entity, EX.pageNumber, Literal(70)))
    legacy.add((entity, EX.sourcePdf, Literal("OtherGS")))
    source.add((entity, EX.sourcePdf, Literal("TiengAnh3GS-T1")))
    bridge, report = build_bridge({OLD: legacy}, {V3: source}, cat,
                                  full_hashes={SHA: (3, 1)})
    assert (entity, EX.hasVerifiedEntityInSourceGraph, URIRef(V3)) in bridge
    assert report["source_pdf_alias_reconciled"] == 1
    assert report["entity_link_conflicts"] == 0

def test_non_generic_source_pdf_conflict_must_not_be_merged():
    source, cat, legacy = corpus()
    entity = URIRef(f"urn:alphamini:source:{SHA[:16]}:page:0070")
    for graph in (source, legacy):
        graph.add((entity, RDF.type, EX.SourcePage))
        graph.add((entity, EX.labelEn, Literal("Page 70")))
    legacy.add((entity, EX.sourcePdf, Literal("OtherNamedBook")))
    source.add((entity, EX.sourcePdf, Literal("TiengAnh3GS-T1")))
    bridge, report = build_bridge({OLD: legacy}, {V3: source}, cat,
                                  full_hashes={SHA: (3, 1)})
    assert not list(bridge.triples((entity, EX.hasVerifiedEntityInSourceGraph, None)))
    assert report["entity_link_conflicts"] == 1
    assert report["source_pdf_alias_reconciled"] == 0
