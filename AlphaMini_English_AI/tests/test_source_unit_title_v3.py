"""Dynamic, source-only Unit-name resolution across grades and volumes.

No production Unit-specific rules. Test fixtures simulate authentic PDF
SourceBlocks, ambiguous duplicate headings, and old vocabulary chat context.
"""
from types import SimpleNamespace

import pytest

from src.question_answering.service import ConversationContext
from src.question_answering.source_unit_title_v3 import (
    parse_unit_title_request, answer_unit_by_title, UnitTitleRequest,
)
from src.question_answering.source_unit_catalogue_v3 import answer_source_unit_catalogue
from src.question_answering.entity_linker import link_entities
from src.question_answering.intent_classifier import classify_intent

BASE = "urn:alphamini:kb-v3:source:"
G_A = BASE + "a"*64
G_B = BASE + "b"*64
G_C = BASE + "c"*64


def _source(page, ordinal, label, kind="example_sentence"):
    return {
        "pageNum": str(page), "blockId": f"daaaaaaaa-p{page:04d}-b{ordinal:04d}",
        "label": label, "kind": kind,
    }


class Fuseki:
    def __init__(self):
        self.queries = []

    def query(self, query):
        self.queries.append(query)
        if f"GRAPH <{G_A}>" in query:
            records = [
                _source(40, 1, "UNIT", "heading"),
                _source(40, 2, "My pets", "heading"),
                _source(40, 4, "LESSON 1", "heading"),
                _source(40, 11, "I have two cats."),
                _source(40, 23, "Listen, point and say.", "instruction"),
                _source(42, 4, "LESSON 2", "heading"),
                _source(43, 8, "How many rabbits do you have?", "dialogue"),
                _source(44, 1, "LESSON 3", "heading"),
                _source(44, 12, "Do you have any dogs?", "instruction"),
                _source(44, 20, "I have some goldfish."),
                _source(45, 5, "A pet show", "heading"),
            ]
        elif f"GRAPH <{G_B}>" in query:
            records = [_source(12, 1, "Unit 12 – Jobs", "heading"),
                       _source(12, 2, "What do you do?")]
        elif f"GRAPH <{G_C}>" in query:
            records = [_source(14, 1, "Unit 12 – Jobs", "heading"),
                       _source(14, 2, "What does she do?")]
        else:
            records = []
        return {"results": {"bindings": records}}


def _service():
    context = ConversationContext()
    context.lexical_batch = [
        {"word":"footballer","graph":G_A,
         "block":"daaaaaaaa-p0080-b0001"}]
    context.lexical_term = "footballer"
    context.lexical_grade = 5
    context.lexical_volume = 1
    f = Fuseki()
    return SimpleNamespace(
        context=context, fuseki=f, _bindings_to_rows=lambda rows:rows,
        _graph_index=lambda:SimpleNamespace(
            dataset_graphs=[G_A, G_B, G_C],
            dataset_books={
                G_A:[SimpleNamespace(grade=3,volume=2)],
                G_B:[SimpleNamespace(grade=3,volume=2)],
                G_C:[SimpleNamespace(grade=4,volume=2)],
            },
        ),
    )


def _sections(_svc, graphs, _rdf):
    full = {
        G_A: {
            "sections":[(40,"unit",16,"My pets"),(46,"unit",17,"Our toys")],
            "heading_blocks":{16:"daaaaaaaa-p0040-b0001"},
        },
        G_B: {
            "sections":[(12,"unit",12,"Jobs")],
            "heading_blocks":{12:"daaaaaaaa-p0012-b0001"},
        },
        G_C: {
            "sections":[(14,"unit",12,"Jobs")],
            "heading_blocks":{12:"daaaaaaaa-p0014-b0001"},
        },
    }
    return {graph:full[graph] for graph in graphs}


@pytest.fixture
def grounded(monkeypatch, tmp_path):
    monkeypatch.setenv('ALPHAMINI_UNIT_PROFILE_DIR', str(tmp_path / 'derived_profiles'))
    monkeypatch.setattr(
        "src.question_answering.source_unit_title_v3._source_ranges",
        lambda _svc, graphs:{g:[] for g in graphs},
    )
    monkeypatch.setattr(
        "src.question_answering.source_unit_title_v3._unit_sections",
        _sections,
    )
    return _service()


@pytest.mark.parametrize("text", [
    "My pets day ve cai gi z",
    "My pets ?",
    "My pets",
    '"my pets" dạy về cái gì',
    "Unit My pets nói về gì?",
    "Unit 16 lớp 3 tập 2 dạy về gì?",
])
def test_unit_request_parsed_without_headword_hardcoding(text):
    request = parse_unit_title_request(text)
    assert request is not None


@pytest.mark.parametrize("text", [
    "Cho tui 10 Unit lớp 3",
    "Liệt kê tất cả unit của sách lớp 3",
    'Tìm 5 Unit có từ "pets"',
    "Hello?",
])
def test_non_topic_requests_not_hijacked(text):
    assert parse_unit_title_request(text) is None


@pytest.mark.parametrize("question", [
    "My pets day ve cai gi z",
    "My pets ?",
    '"my pets" dạy về cái gì',
    "Unit My pets nói về gì?",
    "Unit 16 lớp 3 tập 2 dạy về gì?",
])
def test_source_grounded_title_answer_clears_old_headwords(grounded, question):
    req = parse_unit_title_request(question)
    result = answer_unit_by_title(grounded, question, req)
    assert result.error is None
    assert result.intent.intent == "GET_UNIT_INFO"
    assert result.rows
    assert len(grounded.fuseki.queries) == 1
    assert f"GRAPH <{G_A}>" in result.sparql_query
    assert "Unit 16 – My pets" in result.answer_text
    assert "Lớp 3, tập 2" in result.answer_text
    assert "trang PDF 40–45" in result.answer_text
    assert "Hỏi và trả lời về số lượng" in result.answer_text
    assert "Hỏi người khác có" in result.answer_text
    assert "How many rabbits do you have?" in result.answer_text
    assert all(row["grade"]=="3" and row["volume"]=="2"
               and row["page"] and row["block"] and row["graph"]==G_A
               for row in result.rows)
    assert grounded.context.grade == 3
    assert grounded.context.volume == 2
    assert grounded.context.unit == 16
    assert grounded.context.lexical_batch == []
    assert grounded.context.lexical_term is None
    assert not any("Unit 17" in r.get("label","") for r in result.rows)


def test_homonymous_title_exposes_choices_not_guessed(grounded):
    q = "Jobs dạy về cái gì?"
    result = answer_unit_by_title(grounded, q, parse_unit_title_request(q))
    assert result.error == "ambiguous_unit_title"
    assert "lớp 3, tập 2" in result.answer_text
    assert "lớp 4, tập 2" in result.answer_text
    assert result.rows == []
    assert not grounded.fuseki.queries


def test_homonymous_title_scope_filters_usable_graph(grounded):
    q = "Jobs lớp 3 tập 2 dạy về cái gì"
    result = answer_unit_by_title(grounded, q, parse_unit_title_request(q))
    assert result.error is None
    assert all(r["graph"] == G_B for r in result.rows)
    assert G_C not in result.sparql_query
    assert "What do you do?" in result.answer_text


def test_malformed_grade_is_not_silent_all_92(grounded):
    q = "Lấy cho tui tất cả unit của sách lớp ̀ . Nếu không đủ thì chỉ trả kết quả."
    result = answer_source_unit_catalogue(
        grounded, q, entities=link_entities(q), intent=classify_intent(q),
    )
    assert result.error == "missing_grade"
    assert result.rows == []


def test_title_lookup_with_explicit_missing_grade_is_rejected(grounded):
    q = "My pets lớp ̀ dạy về cái gì"
    result = answer_unit_by_title(grounded,q,parse_unit_title_request(q))
    assert result.error == "missing_grade"
