"""Cross-generation lexical mapping is provenance-only, never WordSense approval."""
from __future__ import annotations

import pytest
from rdflib import Graph, Literal, RDF, RDFS, URIRef
from rdflib.namespace import OWL

from src.kb.legacy_v3_bridge import BRIDGE_URI, EX, RES, SOURCE_PREFIX, build_bridge
from src.mapping.corpus_lexical_links_v3 import normalize_form

SHA = "a" * 64
OTHER = "b" * 64
V3_URI = SOURCE_PREFIX + SHA
LEGACY_URI = "urn:alphamini:kb:ds-" + SHA[:16] + ":kb-v11:immutable"
BLOCK = URIRef("urn:alphamini:source:" + SHA[:16] + ":block:0005")
ENTITY = URIRef("urn:legacy:vocabulary:book")
EVIDENCE = RES["GS-LEXICAL-EVIDENCE-test-evidence-id"]


def corpus():
    source = Graph()
    source.add((BLOCK, RDF.type, EX.SourceBlock))
    cat = Graph()
    cat.add((RES["GS-SOURCE-DATASET-" + SHA], EX.sourceSha256, Literal(SHA)))
    legacy = Graph()
    legacy.add((ENTITY, RDF.type, EX.VocabularyItem))
    legacy.add((ENTITY, EX.sourceBlock, BLOCK))
    legacy.add((ENTITY, EX.labelEn, Literal("BOOK")))
    lexical = Graph()
    lexical.add((EVIDENCE, RDF.type, EX.LexicalEvidence))
    lexical.add((EVIDENCE, EX.sourceBlock, BLOCK))
    lexical.add((EVIDENCE, EX.inSourceDataset,
                 RES["GS-SOURCE-DATASET-" + SHA]))
    lexical.add((EVIDENCE, RDFS.label, Literal("book")))
    form = RES["GS-LEXICAL-FORM-book-demo"]
    lexical.add((form, RDF.type, EX.LexicalForm))
    lexical.add((form, EX.normalizedLexicalForm, Literal("book")))
    lexical.add((form, EX.hasLexicalEvidence, EVIDENCE))
    lexical.add((EVIDENCE, EX.evidenceOfLexicalForm, form))
    return source, cat, legacy, lexical


def build(legacy, lexical, source=None, cat=None):
    actual_source, actual_cat, _, _ = corpus()
    return build_bridge(
        {LEGACY_URI: legacy}, {V3_URI: source or actual_source}, cat or actual_cat,
        full_hashes={SHA: (1, 1)}, lexical=lexical,
    )


def test_possessive_exercise_pair_only_links_headword_when_source_raw_text_matches():
    source, cat, legacy, lexical = corpus()
    legacy.set((ENTITY, EX.labelEn, Literal("glue stick / Mary's")))
    lexical.set((EVIDENCE, RDFS.label, Literal("glue stick")))
    form = RES["GS-LEXICAL-FORM-book-demo"]
    lexical.set((form, EX.normalizedLexicalForm, Literal("glue stick")))
    source.add((BLOCK, EX.sourceRawText, Literal("glue stick / Mary's")))
    bridge, report = build(legacy, lexical, source, cat)
    assert (ENTITY, EX.hasVerifiedLexicalEvidence, EVIDENCE) in bridge
    assert report["lexical_source_verified_possessive_pairs"] == 1
    assert not report["lexical_rejection_review_queue"]
    assert not list(bridge.triples((None, OWL.sameAs, None)))


@pytest.mark.parametrize("pdf_text", [
    "glue stick / Mary's", "glue stick / Marys",
    "glue stick / someone", "glue stick / Mary's and Nam's",
])
def test_possessive_needs_original_raw_source_and_owner_grammar(pdf_text):
    source, cat, legacy, lexical = corpus()
    legacy.set((ENTITY, EX.labelEn, Literal("glue stick / Mary's")))
    lexical.set((EVIDENCE, RDFS.label, Literal("glue stick")))
    form = RES["GS-LEXICAL-FORM-book-demo"]
    lexical.set((form, EX.normalizedLexicalForm, Literal("glue stick")))
    source.add((BLOCK, EX.sourceRawText, Literal(pdf_text)))
    bridge, report = build(legacy, lexical, source, cat)
    expected = pdf_text == "glue stick / Mary's"
    assert ((ENTITY, EX.hasVerifiedLexicalEvidence, EVIDENCE) in bridge) == expected
    assert report["lexical_source_verified_possessive_pairs"] == int(expected)


def test_source_block_sha_exact_normalized_form_emits_evidence_not_sense():
    _, _, legacy, lexical = corpus()
    bridge, report = build(legacy, lexical)
    assert (ENTITY, EX.hasVerifiedLexicalEvidence, EVIDENCE) in bridge
    assert report["verified_lexical_evidence_links"] == 1
    assert report["lexical_source_block_candidates_rejected"] == 0
    assert report["word_sense_merged"] == 0
    assert not list(bridge.triples((None, OWL.sameAs, None)))
    assert normalize_form(" BOOK ") == normalize_form("book")


def test_same_block_with_different_label_stays_unmapped():
    _, _, legacy, lexical = corpus()
    lexical.set((EVIDENCE, RDFS.label, Literal("cook")))
    form = RES["GS-LEXICAL-FORM-book-demo"]
    lexical.set((form, EX.normalizedLexicalForm, Literal("cook")))
    bridge, report = build(legacy, lexical)
    assert not list(bridge.triples((None, EX.hasVerifiedLexicalEvidence, None)))
    assert report["verified_lexical_evidence_links"] == 0
    assert report["lexical_source_block_candidates_rejected"] == 1
    assert report["lexical_rejection_review_queue"][0]["reason"] == (
        "NO_EXACT_FORM_IN_THIS_SOURCE_BLOCK")


def test_same_word_but_different_pdf_sha_is_never_linked():
    _, _, legacy, lexical = corpus()
    lexical.set((EVIDENCE, EX.inSourceDataset,
                 RES["GS-SOURCE-DATASET-" + OTHER]))
    bridge, report = build(legacy, lexical)
    assert not list(bridge.triples((None, EX.hasVerifiedLexicalEvidence, None)))
    assert report["verified_lexical_evidence_links"] == 0


def test_same_word_but_different_block_does_not_link():
    _, _, legacy, lexical = corpus()
    lexical.set((EVIDENCE, EX.sourceBlock, URIRef("urn:wrong:block")))
    bridge, report = build(legacy, lexical)
    assert not list(bridge.triples((None, EX.hasVerifiedLexicalEvidence, None)))
    assert report["verified_lexical_evidence_links"] == 0


def test_multiple_words_in_same_source_block_do_not_create_fake_review_error():
    _, _, legacy, lexical = corpus()
    extra = RES["GS-LEXICAL-EVIDENCE-other-word"]
    form = RES["GS-LEXICAL-FORM-other-word"]
    lexical.add((extra, RDF.type, EX.LexicalEvidence))
    lexical.add((extra, EX.sourceBlock, BLOCK))
    lexical.add((extra, EX.inSourceDataset, RES["GS-SOURCE-DATASET-" + SHA]))
    lexical.add((extra, RDFS.label, Literal("car")))
    lexical.add((extra, EX.evidenceOfLexicalForm, form))
    lexical.add((form, RDF.type, EX.LexicalForm))
    lexical.add((form, EX.normalizedLexicalForm, Literal("car")))
    lexical.add((form, EX.hasLexicalEvidence, extra))
    bridge, report = build(legacy, lexical)
    assert (ENTITY, EX.hasVerifiedLexicalEvidence, EVIDENCE) in bridge
    assert (ENTITY, EX.hasVerifiedLexicalEvidence, extra) not in bridge
    assert report["verified_lexical_evidence_links"] == 1
    assert report["lexical_source_block_candidates_rejected"] == 1
    assert report["lexical_alternate_forms_ignored"] == 1
    assert report["lexical_rejection_review_queue"] == []


def test_only_legacy_vocabulary_entity_links():
    _, _, legacy, lexical = corpus()
    legacy.remove((ENTITY, RDF.type, EX.VocabularyItem))
    legacy.add((ENTITY, RDF.type, EX.WordSense))
    bridge, report = build(legacy, lexical)
    assert not list(bridge.triples((None, EX.hasVerifiedLexicalEvidence, None)))
    assert report["verified_lexical_evidence_links"] == 0


@pytest.mark.parametrize("field", ["block", "dataset", "form"])
def test_ambiguous_or_missing_lexical_foreign_keys_fail_closed(field):
    _, _, legacy, lexical = corpus()
    property_name = {
        "block": EX.sourceBlock, "dataset": EX.inSourceDataset,
        "form": RDFS.label,
    }[field]
    lexical.add((EVIDENCE, property_name, Literal("ambiguous")))
    with pytest.raises(ValueError, match="LexicalEvidence"):
        build(legacy, lexical)


def test_missing_bidirectional_lexical_form_foreign_key_is_rejected():
    _, _, legacy, lexical = corpus()
    lexical.remove((EVIDENCE, EX.evidenceOfLexicalForm, None))
    with pytest.raises(ValueError, match="LexicalEvidence"):
        build(legacy, lexical)


def test_tampered_normalized_lexical_form_is_rejected():
    _, _, legacy, lexical = corpus()
    form = RES["GS-LEXICAL-FORM-book-demo"]
    lexical.set((form, EX.normalizedLexicalForm, Literal("wrong")))
    with pytest.raises(ValueError, match="LexicalEvidence"):
        build(legacy, lexical)


def test_optional_lexical_graph_keeps_old_bridge_backward_compatible():
    _, _, legacy, _ = corpus()
    bridge, report = build_bridge(
        {LEGACY_URI: legacy},
        {V3_URI: corpus()[0]},
        corpus()[1],
        full_hashes={SHA: (1, 1)},
    )
    assert report["verified_lexical_evidence_links"] == 0
    assert not list(bridge.triples((None, EX.hasVerifiedLexicalEvidence, None)))


def test_candidate_turtle_export_is_offline_without_any_fuseki_write(
        monkeypatch, tmp_path):
    import scripts.publish_legacy_v3_bridge as publisher
    expected, report = build(corpus()[2], corpus()[3])
    report = {**report, "lexical_graph_exact_verified": True}
    monkeypatch.setattr(publisher, "build_primary_bridge",
                        lambda: (expected, report))
    monkeypatch.setattr(publisher, "_counts", lambda ds: {})
    monkeypatch.setattr(publisher, "_get_rdf",
                        lambda *args: pytest.fail("Cannot contact Fuseki for a new bridge"))
    monkeypatch.setattr(publisher, "FusekiClient",
                        lambda *args, **kwargs: pytest.fail("No Fuseki writes"))
    target = tmp_path / "mapping_evidence.ttl"
    outcome = publisher.publish_bridge(candidate_rdf=target)
    assert outcome["publish_status"] == "READ_ONLY_PLAN"
    assert outcome["writes"] is False
    assert len(Graph().parse(target, format="turtle")) == len(expected)
    assert outcome["local_candidate_sha256"]
