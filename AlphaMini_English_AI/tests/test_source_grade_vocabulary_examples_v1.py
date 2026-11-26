"""Exhaustive Grade Wordlist + exact source sentences, with safe paging.

No fixed vocabulary/sample sentences inside production parser. Corpus tests use
the true grade 3 volumes and independent per-headword SourceBlock verification.
"""
from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from src.question_answering.source_grade_vocabulary_examples_v1 import (
    GradeVocabularyAllExamplesRequest,
    parse_grade_vocabulary_all_examples,
    _catalogue,
    _PAGE_SIZE,
)
from src.question_answering.service import ConversationContext
from src.web import db as webdb
from src.web.app import app
from src.web.qa_backend_v3 import create_web_qa
from src.web.chat_context_v3 import (
    _validated_grade_vocab_listing, context_to_metadata,
)


@pytest.mark.parametrize("question,grade,volume", [
    ("Cho tui tất cả từ vựng có thể học ở lớp 3 mỗi từ lấy 1 câu có chưa nó",3,None),
    ("Cho tui tất cả từ vựng có thể học ở lớp 3 mỗi từ lấy 1 câu có chứa nó",3,None),
    ("Liệt kê toàn bộ từ vựng lớp 3, mỗi từ cho một câu ví dụ",3,None),
    ("Lấy tất cả từ vựng lớp 3 tập 2, mỗi từ 1 câu chứa từ đó",3,2),
    ("Lấy hết từ vựng lớp 1 tập 1, mỗi từ một câu ví dụ",1,1),
    ("All vocabulary words from grade 3, one example sentence per word",3,None),
    ("Give me all vocabulary in grade 5, one sentence for each word",5,None),
])
def test_parser_keeps_all_grade_each_word_one_sentence(question,grade,volume):
    assert parse_grade_vocabulary_all_examples(question) == (
        GradeVocabularyAllExamplesRequest(grade,volume))


@pytest.mark.parametrize("question", [
    "Đặt 10 câu tiếng Anh lớp 3",
    "Cho tui mỗi từ lấy 1 câu có chứa nó",
    "Cho 10 từ vựng lớp 3, mỗi từ lấy 1 câu",
    "Lấy tất cả từ vựng lớp 3",
    "Liệt kê tất cả Unit lớp 3",
    "Lấy tất cả từ vựng Unit 1 lớp 3 mỗi từ 1 câu",
    "Từ Japan phát âm và xuất hiện ở những Unit nào?",
    "Chọn hai nhóm Unit trùng tên",
    "Lớp 3 có bao nhiêu Unit?",
    "Lấy tất cả từ vựng lớp 3 và lớp 5 mỗi từ lấy 1 câu",
    "Next time will you sing with me?",
])
def test_other_intents_are_not_stolen(question):
    assert parse_grade_vocabulary_all_examples(question) is None


def _post(client,question,session_id=None,rag=True):
    req={
        "question":question,"kb_enabled":True,
        "rag_enabled":rag,"ollama_enabled":False,
    }
    if session_id:
        req["session_id"]=session_id
    resp=client.post("/api/chat",json=req)
    assert resp.status_code==200,resp.text[:500]
    return resp.json()


def _assert_verified_page(data):
    assert data["intent"]=="LIST_GRADE_VOCAB_WITH_SENTENCES"
    assert data["error"] is None
    vocab=[x for x in data["rows"] if x["kind"]=="vocabulary"]
    examples=[x for x in data["rows"] if x["kind"]=="usage_example"]
    assert 1<=len(vocab)<=_PAGE_SIZE
    assert all(row["source_validation"]=="rdf_sourceblock_exact_readback"
               and row["graph"] and row["block"] and row["page"]
               for row in vocab + examples)
    assert all(row["grade"]=="3" for row in vocab+examples)
    by_vocab={v["word"]:v for v in vocab}
    for ex in examples:
        assert ex["word"] in by_vocab
        assert ex["sentence_origin"]=="source_pdf"
        assert ex["display_label"]
        assert re.search(
            r"(?<![A-Za-z])"+re.escape(ex["word"])+r"(?![A-Za-z])",
            ex["display_label"],re.I,
        ),(ex["word"],ex["display_label"])
    assert {r["word"] for r in examples}<=set(by_vocab)
    assert len(examples)==len(set(r["word"] for r in examples))
    return vocab,examples


def test_actual_grade_3_corpus_is_not_one_unrelated_sentence():
    qa=create_web_qa(ConversationContext()).service
    catalog, shas=_catalogue(qa,GradeVocabularyAllExamplesRequest(3))
    assert len(shas)==2
    assert len(catalog)==175
    assert sum(x[2] is not None for x in catalog)==120
    words=[term for term,_,_ in catalog]
    assert len(words)==len(set(words))
    assert words==sorted(words)
    for term, head, example in catalog:
        assert head.grade==3
        if example is not None:
            assert int(example["grade"])==3
            assert re.search(
                r"(?<![A-Za-z])"+re.escape(term)+r"(?![A-Za-z])",
                example["display_label"],re.I,
            )


def test_paged_chat_retrieves_all_words_without_repetitions(
        tmp_path,monkeypatch):
    monkeypatch.setattr(webdb,"DEFAULT_DB_PATH",tmp_path/"grade3-all.sqlite")
    monkeypatch.setenv("ALPHAMINI_SOURCE_PDF_ROOT",
                       str(tmp_path/"removed-TaiLieu"))
    question="Cho tui tất cả từ vựng có thể học ở lớp 3 mỗi từ lấy 1 câu có chưa nó"
    with TestClient(app) as client:
        first=_post(client,question)
        assert first["source_mode"]=="kb_rag"
        assert "mục 1–15/175" in first["answer_text"]
        assert "120 mục" in first["answer_text"]
        assert "55 mục" in first["answer_text"]
        session=first["session_id"]
        words=[]
        sentence_total=0
        for page in range(12):
            data=first if page==0 else _post(client,"tiếp",session_id=session)
            assert data["session_id"]==session
            vocab,examples=_assert_verified_page(data)
            words.extend(x["word"] for x in vocab)
            sentence_total+=len(examples)
            if page<11:
                assert "Trả lời **“tiếp”**" in data["answer_text"]
            else:
                assert "Đã xem hết" in data["answer_text"]
        assert len(words)==175
        assert len(set(words))==175
        assert sentence_total==120
        # After last page, short 'tiếp' is not an old pending action.
        terminal=_post(client,"tiếp",session_id=session)
        assert terminal["intent"]!="LIST_GRADE_VOCAB_WITH_SENTENCES"


def test_volume_filter_and_other_request_cancel_paging(tmp_path,monkeypatch):
    monkeypatch.setattr(webdb,"DEFAULT_DB_PATH",tmp_path/"vol-filter.sqlite")
    with TestClient(app) as client:
        start=_post(client,"Lấy tất cả từ vựng lớp 3 tập 2, mỗi từ 1 câu chứa nó",
                    rag=False)
        assert start["intent"]=="LIST_GRADE_VOCAB_WITH_SENTENCES"
        assert "tập 2" in start["answer_text"]
        assert all(x["volume"]=="2" for x in start["rows"]
                   if x["kind"]=="vocabulary")
        unrelated=_post(client,"Từ Japan xuất hiện ở các Unit nào?",
                        session_id=start["session_id"],rag=False)
        assert unrelated["intent"]=="FIND_UNITS_BY_WORD"
        last=_post(client,"tiếp",session_id=start["session_id"],rag=False)
        assert last["intent"]!="LIST_GRADE_VOCAB_WITH_SENTENCES"


def test_grade_vocab_continuation_is_session_private(tmp_path,monkeypatch):
    monkeypatch.setattr(webdb,"DEFAULT_DB_PATH",tmp_path/"session-isolation.sqlite")
    with TestClient(app) as client:
        a=_post(client,"Liệt kê toàn bộ từ vựng lớp 3, mỗi từ cho một câu ví dụ",
                rag=False)
        assert a["intent"]=="LIST_GRADE_VOCAB_WITH_SENTENCES"
        other=_post(client,"tiếp",rag=False)
        assert other["intent"]!="LIST_GRADE_VOCAB_WITH_SENTENCES"
        own=_post(client,"tiếp",session_id=a["session_id"],rag=False)
        assert own["intent"]=="LIST_GRADE_VOCAB_WITH_SENTENCES"
        assert "mục 16–30" in own["answer_text"]


def test_pagination_metadata_rejects_external_and_malformed_source_identities():
    state={
        "v":1,"grade":3,"volume":None,"next_offset":15,
        "sha":["a"*64,"b"*64],
    }
    assert _validated_grade_vocab_listing(state)==state
    assert _validated_grade_vocab_listing({**state,"grade":13}) is None
    assert _validated_grade_vocab_listing({**state,"next_offset":"15"}) is None
    assert _validated_grade_vocab_listing({**state,"sha":["http://evil"]}) is None
    assert _validated_grade_vocab_listing({**state,"sha":["a"*64]*2}) is None
    ctx=ConversationContext(grade_vocab_listing=state)
    meta=context_to_metadata(ctx)
    assert meta["grade_vocab_listing"]==state
    assert ConversationContext(grade_vocab_listing=state).is_empty() is False
    ctx.clear()
    assert ctx.grade_vocab_listing is None
