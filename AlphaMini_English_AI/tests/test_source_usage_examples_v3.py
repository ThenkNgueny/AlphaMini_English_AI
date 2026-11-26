"""General NLP usage/sentence examples and source-scoped book vocabulary tests.

No hardcoded English word in production routing. Example output must derive
from existing source blocks, with optional SHA/block-bound translation.
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.question_answering.question_understanding_v3 import analyze_question
from src.question_answering.source_usage_examples_v3 import (
    _source_sentence, answer_word_usage,
)
from src.question_answering.source_glossary_v3 import (
    glossary_rows_for_term, _visually_checked_overrides,
)
from src.question_answering.intent_classifier import IntentDecision
from src.question_answering.entity_linker import link_entities
from src.question_answering.service import ConversationContext
import json
import re


@pytest.mark.parametrize("question,term,n", [
    ('5 English sentences using the word "school"', "school", 5),
    ("Lây 5 câu tiếng Anh có sử dụng từ school", "school", 5),
    ("Lấy 3 câu tiếng Anh dùng từ apple", "apple", 3),
    ("Give me 5 sentences with dog", "dog", 5),
    ("Give me five sentences using the word cat", "cat", 5),
    ("Cho 2 câu tiếng Anh với từ river", "river", 2),
    ("10 English sentences using the word family", "family", 10),
])
def test_generic_usage_question_is_not_vocab_list(question,term,n):
    analysis=analyze_question(question)
    assert analysis.intent.intent=="GET_WORD_USAGE", question
    assert analysis.route=="source_glossary",question
    assert analysis.lexical and analysis.lexical.term==term,question
    assert analysis.entities.requested_count==n,question


@pytest.mark.parametrize("question,n",[
    ("Lấy 5 câu có sử dụng từ này",5),
    ("5 English sentences using it",5),
    ("Lấy 2 câu tiếng Anh có sử dụng từ đó",2),
])
def test_generic_source_word_anaphora_and_number(question,n):
    analysis=analyze_question(question,previous_lexical_term="elephant")
    assert analysis.contextual
    assert analysis.lexical and analysis.lexical.term=="elephant"
    assert analysis.intent.intent=="GET_WORD_USAGE"
    assert analysis.entities.requested_count==n
    without_context=analyze_question(question)
    assert without_context.issue=="lexical_referent_missing"


@pytest.mark.parametrize("question,grade,volume",[
    ("lấy từ của sách lớp 5 tập 1",5,1),
    ("Cho tôi các từ trong sách lớp 4 tập 2",4,2),
    ("Liệt kê các từ trong sách lớp 3 tập 1",3,1),
    ("Cho các từ ở lớp 2 tập 1",2,1),
])
def test_book_vocabulary_phrases_route_to_vocabulary_not_book_info(question,grade,volume):
    analysis=analyze_question(question)
    assert analysis.intent.intent=="GET_VOCAB"
    assert analysis.route=="source_typed_listing"
    assert analysis.entities.grades==[grade]
    assert analysis.entities.volumes==[volume]


def test_book_info_without_vocabulary_request_keeps_original_route():
    analysis=analyze_question("Sách lớp 5 tập 1 nói về gì?")
    assert analysis.intent.intent=="GET_BOOK_INFO"


@pytest.mark.parametrize("sample,valid",[
    ("Is this our school?",True),
    ("This is my school.",True),
    ("A: I like school.",True),
    ("1. Do you like school?",True),
    ("Our school",False),
    ("Back to school.",False),
    ("school very much.",False),
    ("Unit8 -My school things",False),
    ("The school is very big (1)",False),
    ("This is a schoolbag.",False),
    ("D, d, dog.",False),
    ("A duck and a dog.",False),
])
def test_source_sentence_rejects_ocr_fragment_and_false_word_boundary(sample,valid):
    pattern=re.compile(r"(?<![A-Za-z])school(?![A-Za-z])",re.I)
    assert (_source_sentence(sample,pattern) is not None)==valid


class _FakeFuseki:
    def __init__(self, bindings):
        self.bindings=bindings
        self.queries=[]

    def query(self,query):
        self.queries.append(query)
        return {"results":{"bindings":self.bindings}}


def _binding(graph,block,text,page):
    return {k:{"value":v} for k,v in {
        "g":graph,"blockId":block,"label":text,"pageNum":str(page)
    }.items()}


def test_usage_sourced_examples_deduplicated_not_invented(monkeypatch):
    graph="urn:alphamini:kb-v3:source:"+("f"*64)
    entries=[
        _binding(graph,"id1","Is this our school?",44),
        _binding(graph,"id2","Is this our school?",45),
        _binding(graph,"id3","This is my school.",45),
        _binding(graph,"id4","school very much.",49),
        _binding(graph,"id5","This is a schoolbag.",50),
        _binding(graph,"id6","Our school",50),
        _binding(graph,"id7","I like my school.",45),
    ]
    fake=_FakeFuseki(entries)
    book=SimpleNamespace(grade=3,volume=1)
    index=SimpleNamespace(dataset_graphs=[graph],dataset_books={graph:[book]})
    service=SimpleNamespace(
        context=ConversationContext(),
        _graph_index=lambda:index,
        _apply_context=lambda ent:ent,
        _bindings_to_rows=lambda bindings:[
            {k:v["value"] for k,v in row.items()} for row in bindings
        ],
        fuseki=fake,
    )
    import src.question_answering.source_usage_examples_v3 as usage
    monkeypatch.setattr(usage,"_source_example_translations",lambda:{
        ("f"*64,"id1","Is this our school?"):"Đây có phải là trường của chúng ta không?"
    })
    result=answer_word_usage(
        service,"3 sentences using school",term="school",
        entities=link_entities("3 sentences using school"),
        intent=IntentDecision("GET_WORD_USAGE",.95),
    )
    assert result.error is None
    assert len(result.rows)==3
    assert [x["label"] for x in result.rows]==[
        "Is this our school?","This is my school.","I like my school.",
    ]
    assert all(x["block"] and x["graph"]==graph for x in result.rows)
    assert "Dịch tham khảo" not in result.answer_text
    assert all(not row.get("translation_vi") for row in result.rows)
    assert "trang PDF 44" in result.answer_text
    assert result.sparql_query and 'ex:sourceContentType ?kind' in result.sparql_query


def test_school_pdf_checked_overlay_matches_exact_ocr_cells():
    # A source-derived overlay must not silently rewrite the OCR Dataset.
    from src.ingestion.grade_collections import build_collections
    source=next(x for group in build_collections()["collections"]
                if group["grade"]==3 for x in group["children"] if x["volume"]==1)
    data=json.loads((Path("data/datasets")/source["dataset_id"]/"dataset.json").read_text(encoding="utf-8"))
    row=next(r for r in glossary_rows_for_term(data,"school",grade=3,volume=1)
             if r.page==79)
    assert row.meaning_ocr=="trưng hc"
    meaning,ipa,checked=_visually_checked_overrides(row)
    assert checked and meaning=="trường học" and ipa is None
    raw_changed=replace(
        row,parts=tuple((field,block, "wrong" if field=="meaning" else value)
                        for field,block,value in row.parts))
    assert _visually_checked_overrides(raw_changed)==(None,None,False)


def test_source_usage_page_filter_is_bound_in_sparql_and_enforced_locally(monkeypatch):
    """A page-44 request cannot be padded with sentences from page 45."""
    from src.question_answering.source_glossary_v3 import _examples_sparql
    graph="urn:alphamini:kb-v3:source:"+("a"*64)
    entries=[
        _binding(graph,"a1","Is this our school?",44),
        _binding(graph,"a2","Is this your school?",44),
        _binding(graph,"a3","I like my school.",45),
    ]
    fake=_FakeFuseki(entries)  # intentionally ignores SPARQL filters
    book=SimpleNamespace(grade=3,volume=1)
    index=SimpleNamespace(dataset_graphs=[graph],dataset_books={graph:[book]})
    service=SimpleNamespace(
        context=ConversationContext(), _graph_index=lambda:index,
        _apply_context=lambda ent:ent,
        _bindings_to_rows=lambda bindings:[
            {k:v["value"] for k,v in row.items()} for row in bindings
        ],
        fuseki=fake,
    )
    import src.question_answering.source_usage_examples_v3 as usage
    monkeypatch.setattr(usage,"_source_example_translations",lambda:{})
    entities=link_entities("Give me 3 example sentences on page 44 containing school")
    result=answer_word_usage(
        service,"Give me 3 example sentences on page 44 containing school",
        term="school",entities=entities,
        intent=IntentDecision("GET_WORD_USAGE",.95),
    )
    assert result.error is None
    assert len(result.rows)==2
    assert all(item["page"]=="44" for item in result.rows)
    assert "Chỉ tìm được 2/3 câu" in result.answer_text
    assert "?pageNum >= 44" in result.sparql_query
    assert "?pageNum < 45" in result.sparql_query
    assert "I like my school." not in result.answer_text
    with pytest.raises(ValueError,match="Untrusted source"):
        _examples_sparql("school",[graph],page_ranges=[
            ("urn:other:source:invalid",44,45),
        ])


def test_source_usage_unit_filter_cannot_return_other_units(monkeypatch):
    graph="urn:alphamini:kb-v3:source:"+("b"*64)
    entries=[
        _binding(graph,"a1","Is this our school?",44),
        _binding(graph,"a2","This school is very large.",65),
    ]
    fake=_FakeFuseki(entries)
    book=SimpleNamespace(grade=3,volume=1)
    index=SimpleNamespace(dataset_graphs=[graph],dataset_books={graph:[book]})
    service=SimpleNamespace(
        context=ConversationContext(), _graph_index=lambda:index,
        _apply_context=lambda ent:ent,
        _bindings_to_rows=lambda bindings:[
            {k:v["value"] for k,v in row.items()} for row in bindings
        ],
        fuseki=fake,
    )
    import src.question_answering.source_usage_examples_v3 as usage
    import src.question_answering.source_typed_listing_v3 as listing
    monkeypatch.setattr(usage,"_source_example_translations",lambda:{})
    monkeypatch.setattr(listing,"_source_ranges",lambda service,graphs:{
        graph:[
            {"number":3,"first":40,"lessons":{}},
            {"number":4,"first":60,"lessons":{}},
        ],
    })
    entities=link_entities("Give me 5 sentences using school Unit 3")
    result=answer_word_usage(
        service,"Give me 5 sentences using school Unit 3",
        term="school",entities=entities,
        intent=IntentDecision("GET_WORD_USAGE",.95),
    )
    assert result.error is None
    assert len(result.rows)==1 and result.rows[0]["page"]=="44"
    assert "?pageNum >= 40" in result.sparql_query
    assert "?pageNum < 60" in result.sparql_query
