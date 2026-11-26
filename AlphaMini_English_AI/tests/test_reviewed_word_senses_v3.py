"""Reviewed Word Sense graph: same spelling never proves identical meaning."""
import hashlib

import pytest
from rdflib import Graph, Literal, Namespace, RDF, URIRef
from rdflib.namespace import OWL

from src.mapping.reviewed_word_senses_v3 import (
    EX, RES, build_reviewed_word_senses, validate_reviewed_semantic_graph,
)


def _sample(sha, block, index, form, pos, sense):
    evidence_id=hashlib.sha256(f"{sha}|{block}|{index}".encode()).hexdigest()[:32]
    return evidence_id,{
        "evidence_id":evidence_id,"source_sha256":sha,
        "block_id":block,"form_index":str(index),"normalized_form":form,
        "pos":pos,"sense_id":sense,
    }


def _lexical(*samples):
    graph=Graph()
    for evidence_id,record in samples:
        evidence=RES[f"GS-LEXICAL-EVIDENCE-{evidence_id}"]
        lexical_form=URIRef("urn:lexical:"+evidence_id)
        graph.add((evidence,RDF.type,EX.LexicalEvidence))
        graph.add((evidence,EX.sourceBlock,URIRef("urn:block:"+record["block_id"])))
        graph.add((evidence,EX.inSourceDataset,
                   RES[f"GS-SOURCE-DATASET-{record['source_sha256']}"]))
        graph.add((evidence,EX.evidenceOfLexicalForm,lexical_form))
        graph.add((lexical_form,EX.normalizedLexicalForm,
                   Literal(record["normalized_form"])))
    return graph


def test_same_spelling_different_word_senses_do_not_false_merge():
    sha1="a"*64
    sha2="b"*64
    bank_fin=_sample(sha1,"block1",0,"bank","noun","bank-financial")
    bank_river=_sample(sha2,"block2",0,"bank","noun","bank-river")
    graph,counts=build_reviewed_word_senses(
        dict([bank_fin,bank_river]),_lexical(bank_fin,bank_river))
    assert validate_reviewed_semantic_graph(graph)["shacl_conforms"] is True
    assert counts["word_senses"]==2
    assert counts["word_occurrences"]==2
    assert len(set(graph.subjects(RDF.type,EX.WordSense)))==2
    assert len(set(graph.subjects(RDF.type,EX.WordOccurrence)))==2
    assert list(graph.triples((None,OWL.sameAs,None)))==[]


def test_same_reviewed_pos_and_sense_links_cross_book_occurrences():
    a=_sample("a"*64,"b1",0,"book","noun","book-paper-reading")
    b=_sample("b"*64,"b2",0,"book","noun","book-paper-reading")
    graph,counts=build_reviewed_word_senses(dict([a,b]),_lexical(a,b))
    assert counts["word_senses"]==1
    assert counts["word_occurrences"]==2
    sense=next(graph.subjects(RDF.type,EX.WordSense))
    assert len(set(graph.objects(sense,EX.hasOccurrence)))==2


def test_cross_book_source_fk_tampering_rejected():
    a=_sample("a"*64,"b1",0,"book","noun","book-paper-reading")
    lexical=_lexical(a)
    evidence=RES[f"GS-LEXICAL-EVIDENCE-{a[0]}"]
    lexical.remove((evidence,EX.inSourceDataset,
                    RES["GS-SOURCE-DATASET-"+"a"*64]))
    lexical.add((evidence,EX.inSourceDataset,
                 RES["GS-SOURCE-DATASET-"+"b"*64]))
    with pytest.raises(ValueError,match="cross-source"):
        build_reviewed_word_senses(dict([a]),lexical)
