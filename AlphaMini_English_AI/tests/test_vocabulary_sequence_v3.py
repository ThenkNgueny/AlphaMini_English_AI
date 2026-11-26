"""Source-backed plural vocabulary QA and durable Chat co-reference regression.

The test probes vocabulary list turns, not hardcoded English word->answer
routes. All lexical payloads originate in synthetic glossary/source rows or
live Fuseki through a separate smoke check.
"""
from __future__ import annotations

import re
from types import SimpleNamespace

import pytest

from src.question_answering.service import ConversationContext
from src.question_answering.source_glossary_v3 import GlossaryRow
from src.question_answering.vocabulary_sequence_v3 import (
    VocabRequest, _explicit_numbered_words, parse_vocabulary_request,
    _choose_glossary_sample, _provenance_query, recovered_vocab_referents,
    answer_vocabulary_sequence,
)
from src.web.chat_context_v3 import context_to_metadata, restore_chat_context

GRAPH="urn:alphamini:kb-v3:source:"+"a"*64
BLOCK="daaaaaaa-p0036-b0001"
WORDS=("firefighter","reporter","gardener","writer","theatre",
       "school","garden","doctor","teacher","actor")
LIST=" ".join(
    f"{i}. {word} — Lớp 5, tập 1, trang PDF {36 if i<=4 else 44 if i<=8 else 45}."
    for i,word in enumerate(WORDS,1)
)+" phát âm là gì"


@pytest.mark.parametrize("q,mode,count,facet,books",[
    ("Lấy 10 từ ngẫu nhiên trong 5 cuốn sách","sample",10,"entry",5),
    ("Liệt kê 10 từ vựng","sample",10,"entry",None),
    ("5 lớp mỗi lớp lấy 2 từ vựng ngẫu nhiên","sample",2,"entry",None),
    ("Từ khác","next",3,"entry",None),
    ("Nghĩa","previous",3,"meaning",None),
    ("nghĩa tiếng việt cuar 10 từ này đâu","previous",3,"meaning",None),
    ("Phiên âm của các từ trên","previous",3,"pronunciation",None),
])
def test_lexical_plural_intents(q,mode,count,facet,books):
    ctx=ConversationContext(lexical_batch=[{"word":w,"graph":GRAPH,"block":BLOCK} for w in WORDS[:3]])
    req=parse_vocabulary_request(q,ctx)
    assert req is not None
    assert (req.mode,req.count,req.facet,req.books_count)==(mode,count,facet,books)


def test_numbered_10_words_parsed_without_polluting_with_pdf_page_numbers():
    parsed=parse_vocabulary_request(LIST,ConversationContext())
    assert parsed and parsed.mode=="explicit"
    assert parsed.words==WORDS and parsed.facet=="pronunciation"
    assert len(_explicit_numbered_words(LIST))==10


@pytest.mark.parametrize("q",[
    "garden có phát âm là gì", "Nghĩa của apple là gì?",
    "Unit 5 lớp 5 có 10 từ vựng nào?", "Lấy 5 bài tập ngẫu nhiên từ 5 lớp",
    "Trang 44 lớp 5 có 10 từ không?",
    "So sánh nghĩa của từ garden và school",
])
def test_unrelated_or_unit_scoped_queries_keep_existing_routes(q):
    assert parse_vocabulary_request(q,ConversationContext()) is None


def test_bare_meaning_after_single_word_keeps_single_word_flow():
    ctx=ConversationContext(lexical_term="garden",lexical_batch=[{
        "word":"school","graph":GRAPH,"block":BLOCK,
    }])
    assert parse_vocabulary_request("Nghĩa",ctx) is None
    assert parse_vocabulary_request("Nghĩa của 10 từ này",ctx).mode=="previous"


def test_reference_state_persists_after_clarification_and_reload():
    ctx=ConversationContext(
        lexical_batch=[{
            "word":"garden","label":"garden","graph":GRAPH,"block":BLOCK,
            "grade":"5","volume":"1","page":"44","meaning":"vườn",
            "pronunciation":"/'ga:dn/","source_type":"verified_glossary_row",
        }],
        lexical_seen=["garden","school"],
    )
    previous=[
        {"role":"assistant","meta":{
            "intent":"GET_VOCAB","row_count":10,**{"qa_context_v3":context_to_metadata(ctx)}
        }},
        {"role":"user","content":"Nghĩa"},
        {"role":"assistant","meta":{
            "intent":"CLARIFICATION_NEEDED","error":"lexical_referent_missing",
            "qa_context_v3":context_to_metadata(ctx)
        }},
    ]
    recovered=restore_chat_context(previous)
    assert [r["word"] for r in recovered.lexical_batch]==["garden"]
    assert recovered.lexical_seen==["garden","school"]


def test_untrusted_graph_not_admitted_as_saved_batch():
    messages=[{"role":"assistant","meta":{"qa_context_v3":{
        "v":1,"lexical_batch":[{
            "word":"cat","graph":"urn:another:graph","block":BLOCK
        }],
        "lexical_seen":["cat"],
    }}}]
    assert restore_chat_context(messages).lexical_batch==[]


def test_get_vocab_legacy_rows_recovered_from_evidence_not_assistant_prose():
    e=[{
        "subject":BLOCK,"predicate":"vocabulary",
        "object":"THE AI INVENTED apple",
        "raw":{
            "label":"firefighter","grade":"5","volume":"1","page":"36",
            "graph":GRAPH,"block":BLOCK,
        },
    }]
    saved=recovered_vocab_referents(e)
    assert len(saved)==1 and saved[0]["word"]=="firefighter"
    assert "apple" not in repr(saved)


def test_exact_provenance_query_is_one_readonly_select_with_source_cells():
    q=_provenance_query([{
        "graph":GRAPH,"block":BLOCK,
        "glossary_graph":GRAPH,"glossary_blocks":["daaaaaaa-p0080-b0003"],
    }])
    assert q.count("SELECT")==1
    assert "VALUES (?g ?blockId)" in q
    assert BLOCK in q
    assert "daaaaaaa-p0080-b0003" in q
    assert not any(op in q.upper() for op in ("INSERT", "DELETE WHERE", "DROP GRAPH"))


def _mock_book(grade,volume,word,block):
    return GlossaryRow(
        word=word,ipa_ocr="/sku:l/",meaning_ocr="trường học",
        unit_text=None,grade=grade,volume=volume,page=74,
        source_sha256="a"*64,
        parts=(("headword",block,word),
               ("pronunciation",block.replace("b0001","b0002"),"/sku:l/"),
               ("meaning",block.replace("b0001","b0003"),"trường học")),
        pdf="book.pdf",
    )


def test_cross_five_books_random_sampling_does_not_repeat_prior_batch():
    books=[(f"urn:alphamini:kb-v3:source:{n:064x}",n,1) for n in range(1,9)]
    glossary=[]
    for g,grade,volume in books:
        for index in range(1,9):
            glossary.append(_mock_book(grade,volume,
                f"{chr(96+grade)}thing{chr(96+index)}",f"d{grade:07d}-p0074-b0001"))
    req=VocabRequest("sample",10,"entry",books_count=5)
    picked=_choose_glossary_sample(glossary,books,req,set())
    assert len(picked)==10
    assert len({(x.grade,x.volume) for x in picked})==5
    assert len({x.word for x in picked})==10
    next_words={x.word for x in picked}
    second=_choose_glossary_sample(glossary,books,req,next_words)
    assert len(second)==10
    assert not next_words.intersection(x.word for x in second)


def test_wordlist_selection_returns_provenance_even_for_empty_translation():
    rows=recovered_vocab_referents([{
        "raw":{"label":"firefighter","grade":"5","volume":"1",
               "page":"36","graph":GRAPH,"block":BLOCK}
    }])
    assert rows[0]["meaning"]==""
    assert rows[0]["pronunciation"]==""
    assert rows[0]["source_type"]=="exact_vocabulary_source_block"


def test_combined_meaning_and_pronunciation_keeps_both_facets():
    ctx=ConversationContext(lexical_batch=[{"word":"garden","graph":GRAPH,"block":BLOCK}])
    request=parse_vocabulary_request("Nghĩa và phiên âm của các từ này?",ctx)
    assert request is not None and request.facet=="entry"


def test_compact_vocab_output_without_ocr_warning_in_visible_text():
    from src.question_answering.vocabulary_sequence_v3 import _report_row
    row = {
        "word": "dog", "meaning": "con chó", "pronunciation": "/dpg/",
        "meaning_status": "source_ocr_unchecked",
        "pronunciation_status": "source_ocr_unchecked",
        "grade": "1", "volume": "1", "page": "74",
        "graph": GRAPH, "block": BLOCK,
    }
    assert _report_row(row, 1, "entry") == "1. **dog** — con chó — /dpg/"
    assert _report_row(row, 1, "pronunciation") == "1. **dog** — /dpg/"
    assert _report_row(row, 1, "meaning") == "1. **dog** — con chó"
    assert row["pronunciation_status"] == "source_ocr_unchecked"
    missing = {**row, "pronunciation": ""}
    assert _report_row(missing, 1, "pronunciation") == "1. **dog** — —"
