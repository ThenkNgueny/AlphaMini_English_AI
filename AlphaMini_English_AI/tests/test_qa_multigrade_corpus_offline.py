"""Corpus-backed QA tests across grades and page scopes (offline SPARQL, no Fuseki writes)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from rdflib import Dataset, URIRef
from rdflib.term import BNode, Literal

from src.kb.pipeline import run_pipeline
from src.question_answering.graph_scope import BookIndex, GraphIndex
from src.question_answering.service import QAService

ROOT = Path(__file__).resolve().parents[1]
CASES = (
    ("ds-16c56ba97ee9c2a2", 1, 1, 65, "What vocabulary is on page 65 in grade 1?", "GET_VOCAB", "football"),
    ("ds-0d20233d637d6d93", 3, 1, 72, "What vocabulary is on page 72 in grade 3 - Tap 1?", "GET_VOCAB", "football"),
    ("ds-1d6dbee9a76bcd48", 5, 2, 65, "What is on page 65 in grade 5 - Tap 2?", "GET_PAGE_CONTENT", None),
)


class _LocalRdfQueryClient:
    """Actual RDFLib SPARQL execution; adapter returns Fuseki-shaped binding JSON."""

    def __init__(self, graph_store: Dataset):
        self.graph_store = graph_store
        self.executed: list[str] = []

    def query(self, sparql: str):
        self.executed.append(sparql)
        return json.loads(self.graph_store.query(sparql).serialize(format="json"))


@pytest.fixture(scope="module")
def corpus_qa():
    store = Dataset()
    books = []
    graph_books = {}
    graph_pages = {}
    graph_uris = []
    for dsid, grade, volume, page, *_ in CASES:
        data = json.loads((ROOT/"data/datasets"/dsid/"dataset.json").read_text(encoding="utf-8"))
        assert page in [p["page_number"] for p in data["pages"]]
        source_page = next(p for p in data["pages"] if p["page_number"] == page)
        result = run_pipeline(
            source_page["blocks"], pdf_filename=data["source_filename"],
            total_pages=data.get("total_pages"), dry_run=True, run_shacl=True,
        )
        assert result["shacl_report"]["conforms"] is True
        uri = f"urn:alphamini:kb:{dsid}:kb-v23:qa-fixture"
        ctx = store.graph(URIRef(uri))
        for triple in result["graph"]:
            ctx.add(triple)
        book = BookIndex(
            uri=f"https://alphamini.edu.vn/resource/GS-G{grade}-B{volume}",
            slug=f"gs-g{grade}-b{volume}",
            grade=grade, volume=volume,
        )
        books.append(book)
        graph_books[uri] = [book]
        graph_pages[uri] = [page]
        graph_uris.append(uri)
    index = GraphIndex(
        books=books, dataset_books=graph_books, pages=graph_pages,
        dataset_graphs=graph_uris,
    )
    client = _LocalRdfQueryClient(store)
    service = QAService(fuseki_client=client, graphs=graph_uris)
    service._index = index
    return service, client, graph_uris


@pytest.mark.parametrize("dsid,grade,volume,page,question,intent,keyword", CASES)
def test_real_corpus_question_uses_correct_dataset_graph(
    corpus_qa, dsid, grade, volume, page, question, intent, keyword
):
    service, client, all_graphs = corpus_qa
    # Isolate conversational context: no accidental inheritance between cases.
    service.context.clear()
    answer = service.ask(question)
    target = f"urn:alphamini:kb:{dsid}:kb-v23:qa-fixture"
    assert answer.intent.intent == intent
    assert answer.entities.grades == [grade]
    assert target in answer.graphs
    # QA deliberately includes catalogue for titles; content must only use
    # the selected Dataset graph, never another book's RDF graph.
    data_graphs = [g for g in answer.graphs if g.startswith('urn:alphamini:kb:')]
    assert data_graphs == [target], answer.graphs
    assert answer.sparql_query and f"<{target}>" in answer.sparql_query
    assert answer.error is None
    assert answer.rows, f"no evidence from {dsid} page {page}"
    if keyword:
        assert keyword in json.dumps(answer.rows,ensure_ascii=False).lower()
    assert answer.verification is not None


def test_empty_question_never_invents_a_fact(corpus_qa):
    service, *_ = corpus_qa
    result = service.ask("   ")
    assert result.error == "empty_question"
    assert not result.rows


def test_wrong_grade_page_scope_does_not_leak_other_books(corpus_qa):
    service, _, _ = corpus_qa
    service.context.clear()
    answer = service.ask("What vocabulary is on page 72 in grade 1?")
    assert not answer.rows
    assert not answer.verification or not answer.verification.passed


@pytest.mark.parametrize(
    "question,expected_grade,expected_unit,expected_intent",
    [
        ("What is Unit 15 about in grade 1?", 1, 15, "GET_UNIT_INFO"),
        ("What is Unit 10 about in grade 3 - Tap 1?", 3, 10, "GET_UNIT_INFO"),
        ("What is Unit 20 about in grade 5 - Tap 2?", 5, 20, "GET_UNIT_INFO"),
        ("What dialogues are on page 65 in grade 5 - Tap 2?", 5, None, "GET_DIALOGUE"),
        ("What exercises are on page 65 in grade 5 - Tap 2?", 5, None, "GET_EXERCISE"),
        ("What activities are on page 72 in grade 3 - Tap 1?", 3, None, "GET_ACTIVITY"),
    ],
)
def test_multigrade_intent_unit_and_content_type_scopes(
    corpus_qa, question, expected_grade, expected_unit, expected_intent,
):
    service, _, graph_uris = corpus_qa
    service.context.clear()
    result = service.ask(question)
    assert result.intent.intent == expected_intent
    assert result.entities.grades == [expected_grade]
    if expected_unit is not None:
        assert result.entities.units == [expected_unit]
    dataset_graphs = [g for g in result.graphs if g in graph_uris]
    assert len(dataset_graphs) == 1, result.graphs
    target_grade = next(case[1] for case in CASES if case[0] in dataset_graphs[0])
    assert target_grade == expected_grade
    assert result.sparql_query is not None
    assert result.error is None


def test_book_scoped_page_not_in_dataset_never_falls_back_to_other_grade(corpus_qa):
    service, _, _ = corpus_qa
    service.context.clear()
    result = service.ask("What vocabulary is on page 72 in grade 5 - Tap 2?")
    assert not result.rows
    assert not [g for g in result.graphs if g.startswith("urn:alphamini:kb:")]


def test_unknown_book_must_not_use_unrelated_graph(corpus_qa):
    service, _, _ = corpus_qa
    service.context.clear()
    result = service.ask("What vocabulary is on page 65 in grade 4 - Tap 1?")
    assert not result.rows
    assert not [g for g in result.graphs if g.startswith("urn:alphamini:kb:")]

