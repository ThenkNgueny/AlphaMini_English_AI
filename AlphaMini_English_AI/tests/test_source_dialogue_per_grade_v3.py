"""Per-grade dialogues are genuine two-turn source evidence, not one random sentence.

Offline fixtures cover parser and read-only Fuseki routing. The real-corpus
smoke test is run separately to avoid a live service dependency in pytest.
"""
from __future__ import annotations

import re

import pytest

from src.question_answering.entity_linker import link_entities
from src.question_answering.graph_scope import BookIndex, GraphIndex
from src.question_answering.intent_classifier import classify_intent
from src.question_answering.question_understanding_v3 import analyze_question
from src.question_answering.semantic_qa_v3 import SourceBackedV3QA
from src.question_answering.service import ConversationContext
from src.question_answering.source_dialogue_v3 import (
    _find_source_exchanges, _parse_turn, _requested_grade_scope,
)


GRAPHS = {
    grade: "urn:alphamini:kb-v3:source:" + str(grade)*64
    for grade in range(1, 6)
}


def _source_row(grade, page, block, label, *, kind="dialogue"):
    return dict(
        g=GRAPHS[grade],pageNum=str(page),
        blockId=f"d{grade}-p{page:04d}-b{block:04d}",
        label=label,kind=kind,pdf=f"g{grade}.pdf",
    )


SOURCES = [
    # Grade 1: no two-turn dialogue; never fill a missing grade by invention.
    _source_row(2,23,6,"A: Is she flying a kite?"),
    _source_row(2,23,7,"B: I like noodles."),  # mismatched answer
    _source_row(2,57,8,"A: What do you want?"),
    _source_row(2,57,9,"on the table."),   # OCR fragment from picture/table
    _source_row(2,57,10,"B: I want some yogurt."),
    _source_row(3,39,2,"Teacher: What's your hobby?"),
    _source_row(3,39,3,"Ben: It's cooking."),
    _source_row(3,39,4,"Lucy: It's dancing."),
    _source_row(3,54,8,"A: Is it blue?"),
    _source_row(3,54,9,"B: Yes, it is."),
    _source_row(4,23,14,"2.A: Do you have a sister, Bill?"),
    _source_row(4,23,15,"B: Yes, I do."),
    _source_row(5,55,13,"A: Why does she like it?"),
    _source_row(5,55,14,"B: Because she thinks it's interesting."),
    _source_row(5,55,15,"A: What school activities doesn't your brother like?"),
    _source_row(5,55,16,"B: He doesn't like"),  # incomplete
]


def _binding(**kwargs):
    return {k: {"type":"literal","value":str(v)} for k,v in kwargs.items()}


class FakeFuseki:
    def __init__(self, sources=None):
        self.sources = sources if sources is not None else SOURCES
        self.queries = []

    def query(self, sparql):
        assert "SELECT DISTINCT ?g ?pageNum ?blockId" in sparql
        assert 'FILTER(?kind = "dialogue")' in sparql
        assert "VALUES ?g" in sparql
        assert "LIMIT 6500" in sparql
        assert "UPDATE" not in sparql and "INSERT" not in sparql
        self.queries.append(sparql)
        allowed = {
            graph for graph in GRAPHS.values() if f"<{graph}>" in sparql
        }
        pages = re.search(r"FILTER\(\?pageNum IN \(([^)]+)\)\)", sparql)
        page_filter = ({int(x.strip()) for x in pages.group(1).split(",")}
                       if pages else None)
        records = [
            r for r in self.sources
            if r["g"] in allowed and r["kind"]=="dialogue"
            and (page_filter is None or int(r["pageNum"]) in page_filter)
        ]
        return {"results":{"bindings":[_binding(**r) for r in records]}}


def _qa(context=None, source_rows=None):
    fake=FakeFuseki(source_rows)
    service=SourceBackedV3QA(
        fuseki_client=fake,context=context or ConversationContext(),
    )
    service._index=GraphIndex(
        dataset_graphs=list(GRAPHS.values()),
        dataset_books={
            graph: [BookIndex(uri=f"urn:book:{grade}",grade=grade,volume=1)]
            for grade,graph in GRAPHS.items()
        },
    )
    return service,fake


@pytest.mark.parametrize("utterance,scope,grades",[
    ("cho tui mỗi lớp có 1 mẫu câu chuyện",True,(1,2,3,4,5)),
    ("5 lớp mỗi lớp lấy 1 câu chuyên đối thoại",True,(1,2,3,4,5)),
    ("5 lớp mỗi lớp lấy 1 câu chuyện đối thoại",True,(1,2,3,4,5)),
    ("Cho mỗi lớp từ lớp 1 đến lớp 5 một đoạn hội thoại",True,(1,2,3,4,5)),
    ("Cho mỗi lớp từ 2 đến 4 một hội thoại",True,(2,3,4)),
    ("Give one dialogue for each grade from 1 to 5",True,(1,2,3,4,5)),
    ("One conversation per grade",True,(1,2,3,4,5)),
    ("Cho một đoạn hội thoại lớp 3",False,(3,)),
    ("Cho 5 đoạn hội thoại lớp 3",False,(3,)),
])
def test_bilingual_dialogue_intent_grade_scope(utterance,scope,grades):
    analysis=analyze_question(utterance)
    assert analysis.intent.intent=="GET_DIALOGUE",utterance
    assert analysis.route=="source_dialogue_listing"
    assert analysis.issue is None
    parsed=_requested_grade_scope(
        utterance,analysis.entities,set(range(1,6)),
    )
    assert parsed.per_grade is scope
    assert parsed.grades==grades


def test_mixed_story_sentence_example_not_misread_as_independent_requests():
    assert classify_intent("Mỗi lớp lấy 1 mẫu câu chuyện").intent=="GET_DIALOGUE"
    assert classify_intent("Mỗi lớp lấy 1 mẫu câu").intent=="GET_SENTENCE"
    assert classify_intent("Cho 5 từ của sách lớp 3 tập 1").intent=="GET_VOCAB"
    assert classify_intent("Cho mỗi lớp từ lớp 1 đến lớp 5 một hội thoại").intent=="GET_DIALOGUE"


def test_grade_count_is_not_utterance_count_or_grade_five():
    q="5 lớp mỗi lớp lấy 1 câu chuyên đối thoại"
    entities=link_entities(q)
    assert entities.grades==[]
    parsed=_requested_grade_scope(q,entities,set(range(1,6)))
    assert parsed.grades==(1,2,3,4,5)
    assert parsed.per_grade_count==1
    assert _requested_grade_scope(
        "mỗi lớp lấy 2 đoạn hội thoại",link_entities("mỗi lớp lấy 2 đoạn hội thoại"),
        set(range(1,6)),
    ).per_grade_count==2


def test_realistic_ocr_dialogue_pairing_rejects_unrelated_and_fragments():
    pairs=_find_source_exchanges(SOURCES)
    blocks={(a["blockId"],b["blockId"]) for _,a,b in pairs}
    assert (SOURCES[2]["blockId"], SOURCES[4]["blockId"]) in blocks
    assert (SOURCES[0]["blockId"], SOURCES[1]["blockId"]) not in blocks
    assert not any("He doesn't like" in b["label"] for _,a,b in pairs)
    assert _parse_turn("B: Yes.") is None  # no stand-alone answer
    assert _parse_turn("B: Yes, I do.") is not None
    assert _parse_turn("A: Where are you") is None


@pytest.mark.parametrize("query",[
    "cho tui mỗi lớp có 1 mẫu câu chuyện",
    "5 lớp mỗi lớp lấy 1 câu chuyên đối thoại",
    "Cho mỗi lớp từ lớp 1 đến lớp 5 một đoạn hội thoại",
    "Give one dialogue for each grade from 1 to 5",
])
def test_exact_user_requests_return_one_source_pair_per_available_grade(query):
    context=ConversationContext(grade=3,volume=2,unit=4)
    qa,fake=_qa(context)
    result=qa.ask(query)
    assert result.error is None
    assert result.intent.intent=="GET_DIALOGUE"
    assert len(fake.queries)==1
    assert result.entities.grades==[1,2,3,4,5]
    assert len(result.rows)==8
    assert {int(r["grade"]) for r in result.rows}=={2,3,4,5}
    assert "4/5 lớp" in result.answer_text
    assert "Lớp 1" in result.answer_text and "không tự tạo" in result.answer_text
    for grade in (2,3,4,5):
        grade_rows=[r for r in result.rows if r["grade"]==str(grade)]
        assert len(grade_rows)==2
        assert len({r["graph"] for r in grade_rows})==1
        assert len({r["page"] for r in grade_rows})==1
        assert all(r["block"] and r["label"] and r["kind"]=="dialogue"
                   and r["graph"]==GRAPHS[grade] for r in grade_rows)
        # Provenance IDs belong in trace rows, not in learner-visible dialogue.
        assert all(r["block"] not in result.answer_text for r in grade_rows)
    assert "OCR" in result.answer_text
    assert not any("I like noodles."==r["label"][3:] for r in result.rows)


def test_single_grade_and_page_do_not_pull_other_books():
    qa,fake=_qa()
    result=qa.ask("Cho 1 đoạn hội thoại lớp 3 trang 39")
    assert result.intent.intent=="GET_DIALOGUE"
    assert result.error is None
    assert len(result.rows)==2
    assert {r["grade"] for r in result.rows}=={"3"}
    assert {r["page"] for r in result.rows}=={"39"}
    assert GRAPHS[3] in fake.queries[0]
    assert GRAPHS[2] not in fake.queries[0]
    assert "FILTER(?pageNum IN (39))" in fake.queries[0]


def test_no_evidence_never_assembles_two_different_pages_or_books():
    rows=[
        _source_row(2,23,5,"A: What do you want?"),
        _source_row(2,24,6,"B: I want some yogurt."),
        _source_row(3,23,6,"B: I want some yogurt."),
    ]
    qa,fake=_qa(source_rows=rows)
    response=qa.ask("5 lớp mỗi lớp lấy 1 câu chuyên đối thoại")
    assert response.error=="dialogue_source_pairs_not_found"
    assert not response.rows
    assert "0/5 lớp" in response.answer_text


def test_missing_grade_six_not_mapped_to_another_grade():
    qa,fake=_qa()
    response=qa.ask("Cho 1 đoạn hội thoại lớp 6")
    assert response.error=="source_scope_not_found"
    assert not response.rows


def test_grade_one_missing_is_explicit_not_false_success():
    qa,fake=_qa()
    response=qa.ask("Cho 1 đoạn hội thoại lớp 1")
    assert response.error=="dialogue_source_pairs_not_found"
    assert response.rows==[]
    assert "chưa tìm được" in response.answer_text
    assert "không tự tạo câu" in response.answer_text
