"""Source-backed lesson knowledge must not silently approve OCR/WordSense."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from rdflib import Graph, RDF, URIRef, OWL

from scripts import publish_source_lesson_knowledge_v3 as publisher
from scripts.sync_v3_isolated import LEXICAL_URI, SOURCE_URI_PREFIX
from scripts.sync_v3_primary import _validated_candidates
from src.ingestion.grade_collections import build_collections
from src.kb.publication_guard import ProductionPublishBlocked
from src.kb.source_lesson_knowledge_v3 import (
    EX, GRAPH_URI, _add_schema, build, verify_lesson_shacl,
)


@pytest.fixture(scope="module")
def real_source_evidence():
    ready = _validated_candidates()
    books = {
        child["source_sha256"]: (g["grade"], child["volume"])
        for g in build_collections()["collections"]
        for child in g["children"]
    }
    datasets = {
        sha: json.loads(
            (Path("data/datasets") / ("ds-" + sha[:16]) /
             "dataset.json").read_text(encoding="utf-8")
        ) for sha in books
    }
    graph, report = build(
        datasets=datasets,
        sources={sha: ready[SOURCE_URI_PREFIX+sha] for sha in books},
        lexical=ready[LEXICAL_URI], books=books,
    )
    return graph, report, books, datasets, ready


def test_source_only_evidence_covers_all_books(real_source_evidence):
    graph, report, books, _, _ = real_source_evidence
    assert len(books) == 8
    assert report["source_pdfs"] == 8
    assert report["vocabulary_occurrences"] == 2751
    assert report["sentence_pattern_excerpts"] == 709
    assert report["grammar_excerpts"] == 179
    assert report["wordlist_rows"] == 545
    assert report["wordlist_rows_with_vi_ocr"] == 539
    assert report["ambiguous_ipa_candidates_omitted"] == 4
    assert report["wordlist_lexical_links"] == 541
    assert len(graph) == 48756
    assert report["shacl_conforms"] is True
    assert report["validated_node_shapes"] == 9
    assert report["exercise_excerpts"] == 338
    assert report["instruction_excerpts"] == 1443
    assert report["review_excerpts"] == 74


def test_unreviewed_ipa_keeps_original_cell_and_review_status(real_source_evidence):
    graph = real_source_evidence[0]
    entries = set(graph.subjects(RDF.type, EX.SourceWordlistEntry))
    pronunciations = set(graph.subjects(RDF.type, EX.SourcePronunciationEvidence))
    assert len(entries) == len(pronunciations) == 545
    assert all(len(list(graph.objects(e, EX.headwordSourceBlock))) == 1
               and len(list(graph.objects(e, EX.hasSourcePronunciationEvidence))) == 1
               and len(list(graph.objects(e, EX.evidenceReviewLevel))) == 1
               for e in entries)
    assert all(len(list(graph.objects(p, EX.sourceIPAOriginalOCR))) == 1
               and len(list(graph.objects(p, EX.pronunciationSourceBlock))) == 1
               and len(list(graph.objects(p, EX.fromWordlistRow))) == 1
               for p in pronunciations)
    assert not list(graph.triples((None, OWL.sameAs, None)))
    assert not list(graph.triples((None, RDF.type, EX.WordSense)))
    assert not list(graph.triples((None, EX.phonetic, None)))
    assert not list(graph.triples((None, EX.labelVi, None)))


def test_grammar_pattern_are_source_excerpts_not_fabricated_rules(real_source_evidence):
    graph = real_source_evidence[0]
    for kind, expected in (
        (EX.SourceSentencePatternEvidence, 709),
        (EX.SourceGrammarExcerptEvidence, 179),
    ):
        entries = set(graph.subjects(RDF.type, kind))
        assert len(entries) == expected
        assert all(
            len(list(graph.objects(e, EX.sourceExcerptText))) == 1 and
            len(list(graph.objects(e, EX.sourceBlock))) == 1 and
            len(list(graph.objects(e, EX.inSourceDataset))) == 1
            for e in entries
        )


def test_source_sha_mismatch_fails_without_any_kb_write(real_source_evidence):
    _, _, books, datasets, ready = real_source_evidence
    sha = next(iter(books))
    modified = {**datasets, sha: {**datasets[sha], "source_sha256": "0" * 64}}
    with pytest.raises(ValueError, match="incorrect SHA identity"):
        build(datasets=modified,
              sources={s: ready[SOURCE_URI_PREFIX+s] for s in books},
              lexical=ready[LEXICAL_URI], books=books)


def test_shacl_rejects_wordlist_missing_original_ipa_link():
    graph = Graph()
    entry = URIRef("urn:unreviewed:broken-wordlist")
    graph.add((entry, RDF.type, EX.SourceWordlistEntry))
    with pytest.raises(ValueError, match="SHACL FAILED"):
        verify_lesson_shacl(graph)


def test_graph_uri_is_one_fixed_primary_dataset():
    assert GRAPH_URI == "urn:alphamini:kb-v3:lesson-source-knowledge"
    assert publisher.PRIMARY_DATASET == "AlphaminiEnglishAi"
    assert publisher.BASE == "http://127.0.0.1:3030"
    g = Graph()
    _add_schema(g)
    assert (EX.SourceWordlistEntry, RDF.type, OWL.Class) in g
    assert (EX.SourcePronunciationEvidence, RDF.type, OWL.Class) in g


def test_publisher_refuses_to_write_without_explicit_operator_approval(
        monkeypatch, tmp_path):
    g = Graph()
    _add_schema(g)
    monkeypatch.setattr(publisher, "_local_graph",
                        lambda: (g, {"source_pdfs":8}, {"urn:a":g}))
    monkeypatch.setattr(publisher, "_counts", lambda ds: {
        **{f"urn:source:{i}": 1 for i in range(9)}, "urn:a":len(g)
    })
    monkeypatch.setattr(publisher, "_default_count", lambda ds: 7)
    monkeypatch.setattr(publisher, "verify_primary_exact_rdf_readback",
                        lambda *args: None)
    monkeypatch.setattr(publisher, "require_production_publish_approval",
                        lambda *args: (_ for _ in ()).throw(ProductionPublishBlocked(
                            "operator has not approved")))

    class FakeFuseki:
        def __init__(self, endpoint, dataset, timeout):
            assert endpoint == "http://127.0.0.1:3030"
            assert dataset == "AlphaminiEnglishAi"

        def ping(self):
            return True

        def upload_turtle(self, *args, **kwargs):
            pytest.fail("Unexpected Fuseki PUT")

    monkeypatch.setattr(publisher, "FusekiClient", FakeFuseki)
    monkeypatch.setattr(publisher, "_get_rdf",
                        lambda *args: pytest.fail("No production read of unknown graph"))
    file = tmp_path / "source_evidence.ttl"
    plan = publisher.publish(candidate=file)
    assert plan["status"] == "READ_ONLY_READY_TO_PUBLISH"
    assert plan["production_modified"] is False
    assert len(Graph().parse(file, format="turtle")) == len(g)
    with pytest.raises(ProductionPublishBlocked):
        publisher.publish(execute=True, candidate=file)
    assert not list(tmp_path.glob("*backups*"))
