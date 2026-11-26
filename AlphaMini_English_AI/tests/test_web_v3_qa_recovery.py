"""Regression of three real 2026-11-11 web QA screenshot failures.

Checks routing to full v3 source graphs, dialogue source-type retrieval,
Vietnamese source-backed Word Sense comparisons, and no false merge.
"""
from __future__ import annotations

import re

import pytest
from rdflib import Graph, Literal, Namespace, RDF, URIRef
from rdflib.namespace import XSD

from src.ingestion.grade_collections import build_collections
from src.question_answering.grade_collection_scope import build_v3_graph_index
from src.question_answering.semantic_qa_v3 import _term_for_question, SourceBackedV3QA
from src.question_answering.query_planner import _T_DIALOGUE_SOURCE_BY_PAGE
from src.question_answering.service import ConversationContext
from src.web import qa_backend_v3


EX = Namespace("https://alphamini.edu.vn/ontology#")


def _binding(**fields):
    return {key: {"type": "literal", "value": str(val)}
            for key, val in fields.items()}


class FakeStageClient:
    def __init__(self, *args, **kwargs):
        self.dataset = kwargs.get("dataset", "AlphaminiEnglishAi")

    def ping(self):
        return True

    def query(self, query):
        if query.startswith("SELECT DISTINCT ?g"):
            idx = build_v3_graph_index(build_collections())
            return {"results": {"bindings": [
                _binding(g=g) for g in idx.dataset_graphs + [idx.catalogue_graph]
            ]}}
        raise RuntimeError("Unexpected live query in simple backend fixture")


def test_web_auto_reads_8_sha_graphs_not_legacy_upload_table(monkeypatch):
    monkeypatch.setenv("ALPHAMINI_QA_BACKEND", "auto")
    monkeypatch.setattr(qa_backend_v3, "FusekiClient", FakeStageClient)
    selection = qa_backend_v3.create_web_qa(ConversationContext(), legacy_graphs=[
        "urn:alphamini:kb:old-stale-upload"
    ])
    assert selection.backend == "v3-read-only"
    assert selection.dataset == "AlphaminiEnglishAi"
    # Since Grade 6–12 sources were published, the fixed 8-book baseline
    # must remain included but is no longer the *whole* published corpus.
    complete = build_v3_graph_index(build_collections()).dataset_graphs
    assert len(selection.service._graph_index().dataset_graphs) == len(complete)
    assert len(complete) >= 8
    assert not any("old-stale-upload" in g
                   for g in selection.service._graph_index().dataset_graphs)


def test_web_no_false_no_data_when_fuseki_staging_missing(monkeypatch):
    class DownStage(FakeStageClient):
        def ping(self):
            return False
    monkeypatch.setenv("ALPHAMINI_QA_BACKEND", "v3")
    monkeypatch.setattr(qa_backend_v3, "FusekiClient", DownStage)
    with pytest.raises(RuntimeError, match="không thể coi 0 kết quả"):
        qa_backend_v3.create_web_qa(ConversationContext())


def test_vietnamese_book_word_sense_question_recognised():
    question = ('Tất cả những lần xuất hiện của từ "book" trong bộ sách '
                'có cùng một nghĩa không? Hãy dẫn chứng theo ngữ cảnh.')
    assert _term_for_question(question) == "book"
    assert _term_for_question("Từ book nghĩa là gì?") is None


def test_reviewed_sense_not_inferred_from_shared_spelling(monkeypatch):
    # Exercise the legacy source-occurrence fallback specifically. A newer
    # cross-grade WordSense router now intercepts this question first.
    from src.question_answering import cross_grade_query_v1
    monkeypatch.setattr(cross_grade_query_v1, 'parse_cross_grade_request',
                        lambda text: None)
    idx = build_v3_graph_index(build_collections())
    source = idx.dataset_graphs[0]
    class SemanticStage:
        def query(self, query):
            assert "SELECT ?g ?block ?blockId ?pageNum ?label" in query
            return {"results": {"bindings": [
                _binding(g=source, block="urn:proof:one", blockId="block-1",
                         pageNum=12, label="I have a book."),
                _binding(g=source, block="urn:proof:two", blockId="block-2",
                         pageNum=22, label="She opens the book."),
            ]}}
    service = SourceBackedV3QA(fuseki_client=SemanticStage(), graphs=[])
    service._index = idx
    answer = service.ask('Các lần xuất hiện của từ "book" có cùng nghĩa không?')
    assert answer.intent.intent == "COMPARE_WORD_SENSE"
    assert len(answer.rows) == 2
    assert "CHƯA THỂ XÁC NHẬN" in answer.answer_text
    assert "trang 12" in answer.answer_text
    assert "trang 22" in answer.answer_text


def test_grade5_dialogues_return_raw_dialogue_and_speaker_labeled_grammar():
    graph = Graph()
    page = URIRef("urn:page:8")
    graph.add((page, RDF.type, EX.SourcePage))
    graph.add((page, EX.pageNumber, Literal(8, datatype=XSD.integer)))
    rows = [
        ("urn:block:a", "dialogue", "A: Where were you?", True),
        ("urn:block:b", "grammar", "B: I was at home.", True),
        ("urn:block:c", "grammar", "Past simple regular verbs.", False),
        ("urn:block:d", "other", "Hello!", False),
    ]
    for uri, kind, text, _ in rows:
        block = URIRef(uri)
        graph.add((block, RDF.type, EX.SourceBlock))
        graph.add((block, EX.partOfPage, page))
        graph.add((block, EX.labelEn, Literal(text)))
        graph.add((block, EX.sourceContentType, Literal(kind)))
    got = list(graph.query(_T_DIALOGUE_SOURCE_BY_PAGE.replace("{page}", "8")))
    returned = {str(row.label) for row in got}
    assert returned == {"A: Where were you?", "B: I was at home."}
