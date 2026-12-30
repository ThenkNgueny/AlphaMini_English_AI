"""Regression and live HTTP tests for 4-source QA remediation tasks, Dec 2026.

Read-only to books/Fuseki, and wipes only sessions this test itself created.
"""
from __future__ import annotations

from dataclasses import replace
import json
import re
import sqlite3
import uuid

import pytest
from fastapi.testclient import TestClient

from src.web.app import app
from src.web.chat_published_contract_v1 import published_qa_contract
from src.web.chat_vocab_ordinal_memory import (
    requested_position, anchored_physical_row, verify_physical_row
)
from src.web.chat_session_followups_v1 import _kind
from src.question_answering.source_wordlist_phrase_v1 import find_source_wordlist_entry
from src.question_answering.source_wordlist_glossary_proof_v1 import corroborate_with_pdf_glossary
from src.rag.kb_adapter import KBDataReader


def _start():
    return "qa_remediate_20261214_"+uuid.uuid4().hex


def _post(client, sid, question, mode="hybrid", **scope):
    kb,rag={"hybrid":(True,True),"kb":(True,False),"rag":(False,True)}[mode]
    return client.post("/api/chat",json=dict(
        question=question,session_id=sid,kb_enabled=kb,rag_enabled=rag,
        ollama_enabled=False,use_qwen3=False,**scope))


def _clean(sids):
    from src.web import db
    with sqlite3.connect(db.DEFAULT_DB_PATH,timeout=30) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        for sid in sids:
            assert sid.startswith("qa_remediate_20261214_")
            connection.execute("DELETE FROM chat_session WHERE id=?",(sid,))
        connection.commit()


@pytest.mark.parametrize("question,position",[
    ("Từ thứ ba nghĩa là gì?",3),
    ("Từ số ba nghĩa là gì?",3),
    ("Từ thứ mười hai có nghĩa là gì?",12),
    ("Từ thứ 3",3),
    ("Từ số 3",3),
    ("Unit 3 lớp 3",None),
    ("Cho 3 từ vựng",None),
])
def test_natural_vietnamese_ordinals(question,position):
    assert requested_position(question)==position


@pytest.mark.parametrize("question,kind",[
    ("Còn Unit tiếp theo?","next_unit"),
    ("Unit đó học gì?","current_unit"),
    ("Cho ví dụ của nó","word_example"),
    ("Unit 11 lớp 3 học gì?",None),
])
def test_elliptical_followup_parser(question,kind):
    assert _kind(question)==kind


def test_grammar_metadata_is_promoted_only_with_exact_curated_route():
    from types import SimpleNamespace
    rag=SimpleNamespace(
        status="answered",intent="CURATED_TENSE_FORMULAS",sources=[],
        retrieval_trace={"route":"fuseki_curated_grammar_tenses_v1"},
        generation_trace={"textbook_evidence":False},
    )
    base=SimpleNamespace(
        status={"composition":{"status":"curated_fuseki_grammar_reference",
          "source":"fuseki_curated_grammar_tenses_v1","textbook_verified":False}},
        rag=rag,answer_text="Công thức thì Quá khứ đơn — tham khảo đã chuẩn hóa",
    )
    assert published_qa_contract(base,kb_intent="CLARIFICATION_NEEDED",
            kb_error="unrecognized_intent")[:2]==("CURATED_TENSE_FORMULAS",None)
    assert published_qa_contract(
        SimpleNamespace(status={},rag=rag,answer_text=base.answer_text),
        kb_intent="CLARIFICATION_NEEDED",kb_error="unrecognized_intent"
    )[:2]==("CLARIFICATION_NEEDED","unrecognized_intent")
    injected=replace(rag) if hasattr(rag,"__dataclass_fields__") else SimpleNamespace(
        **{**rag.__dict__,"retrieval_trace":{"route":"unverified_generator"}})
    bad=SimpleNamespace(status=base.status,rag=injected,answer_text=base.answer_text)
    assert published_qa_contract(bad,kb_intent="UNKNOWN",
           kb_error="unrecognized_intent")[:2]==("UNKNOWN","unrecognized_intent")


@pytest.mark.parametrize("grade,word,expected_ipa,expected_gloss,page,blocks",[
    (4,"japan","/dʒəˈpæn/","nước Nhật",81,
      ("p0081-b0014","p0081-b0015","p0081-b0016")),
    (3,"book","/bʊk/","quyển sách",78,
      ("p0078-b0017","p0078-b0018","p0078-b0019")),
])
def test_visual_glossary_source_cells_exist_and_never_cross_senses(
    grade,word,expected_ipa,expected_gloss,page,blocks,
):
    reader=KBDataReader()
    hits=find_source_wordlist_entry(word,grade=grade,volume=1)
    assert len(hits)==1
    hit=hits[0]
    assert hit.ipa==expected_ipa
    assert hit.meaning_vi==expected_gloss
    proof=hit.glossary_proof
    assert proof and proof["page"]==page
    assert all(any(block in proof[f] for f in
        ("headword","pronunciation","meaning")) for block in blocks)
    dataset=reader._dataset(reader.registered_source(grade,1))
    fake=replace(hit,meaning_vi="giả mạo nghĩa",glossary_proof=None)
    assert corroborate_with_pdf_glossary(fake,dataset) is fake
    # An absent original meaning must not be promoted from an unrelated Unit.
    tampered=replace(hit,graph="urn:alphamini:kb-v3:source:"+"0"*64,
                     glossary_proof=None)
    assert corroborate_with_pdf_glossary(tampered,dataset) is tampered


def test_http_grammar_and_cross_source_wordlist_proof():
    sessions=[]
    try:
        with TestClient(app) as client:
            s=_start();sessions.append(s)
            response=_post(client,s,"Thì hiện tại đơn")
            assert response.status_code==200
            ans=response.json()
            assert ans["intent"]=="CURATED_TENSE_FORMULAS"
            assert ans["error"] is None
            assert "S + do/does + not + V" in ans["answer_text"]
            for word,grade,ipa,gloss,block_id in (
                ("Japan",4,"/dʒəˈpæn/","nước Nhật","p0081-b0015"),
                ("book",3,"/bʊk/","quyển sách","p0078-b0018"),
            ):
                for mode in ("kb","rag","hybrid"):
                    sid=_start();sessions.append(sid)
                    result=_post(client,sid,
                        f'Từ "{word}" lớp {grade} tập 1 có nghĩa và cách đọc là gì?',
                        mode=mode)
                    assert result.status_code==200
                    data=result.json()
                    assert data["error"] is None
                    assert ipa in data["answer_text"] and gloss in data["answer_text"]
                    raw=[e.get("raw") or {} for e in data["evidence"]]
                    assert any(block_id in str(e.get("block") or e.get("source_block_ids"))
                               for e in raw), (word,mode,raw)
    finally:
        _clean(sessions)


def test_http_four_consecutive_followups_and_same_session_source_proofs():
    sid=_start()
    try:
        with TestClient(app) as client:
            listing=_post(client,sid,"Cho danh sách từ vựng Unit 10 lớp 3 tập 1")
            assert listing.status_code==200 and listing.json()["intent"]=="GET_VOCAB"
            third=_post(client,sid,"Từ thứ ba nghĩa là gì?").json()
            assert third["intent"]=="GET_WORD_ENTRY"
            assert third["route"]=="source_vocab_ordinal_followup"
            assert "**play**" in third["answer_text"] and "chơi" in third["answer_text"]
            assert "/pleɪ/" in third["answer_text"]
            assert third["evidence"] and third["evidence"][0]["raw"]["block"].endswith("p0005-b0080")
            example=_post(client,sid,"Cho ví dụ của nó").json()
            assert example["intent"]=="GET_ENGLISH_SENTENCES"
            assert "I play basketball." in example["answer_text"]
            assert "trang PDF 68" in example["answer_text"]
            assert example["evidence"]
            next_unit=_post(client,sid,"Còn Unit tiếp theo?").json()
            assert next_unit["intent"]=="GET_UNIT_INFO"
            assert "Unit 11" in next_unit["answer_text"]
            assert "My family" in next_unit["answer_text"]
            assert "Lớp 3, tập 2" in next_unit["answer_text"]
            assert "170 Unit" not in next_unit["answer_text"]
            current=_post(client,sid,"Unit đó học gì?").json()
            assert "Unit 11" in current["answer_text"]
            assert current["error"] is None
            # Auditable raw user utterances must be retained in history.
            from src.web import db as webdb
            stored=webdb.list_recent_chat_messages(sid)
            user_texts=[m["content"] for m in stored if m["role"]=="user"]
            assert "Còn Unit tiếp theo?" in user_texts
            assert "Unit đó học gì?" in user_texts
    finally:
        _clean([sid])


def test_missing_history_does_not_leak_another_session_or_list_all_units():
    source_sid=_start()
    alien_sid=_start()
    try:
        with TestClient(app) as client:
            _post(client,source_sid,"Cho danh sách từ vựng Unit 10 lớp 3 tập 1")
            after=_post(client,alien_sid,"Còn Unit tiếp theo?").json()
            assert after["intent"]=="CLARIFICATION_NEEDED"
            assert after["evidence"]==[]
            assert "170 Unit" not in after["answer_text"]
            user=_post(client,alien_sid,"Cho ví dụ của nó").json()
            assert user["intent"]=="CLARIFICATION_NEEDED"
            assert not user["evidence"]
    finally:
        _clean([source_sid,alien_sid])


def test_qa_source_sentence_can_only_be_claimed_if_pdf_contains_it():
    from src.question_answering.source_sentence_recovery_v2 import recover_registered_sentences
    reader=KBDataReader()
    for grade,word in ((1,"school"),(2,"home"),(4,"family")):
        assert recover_registered_sentences(
            reader=reader,word=word,grade=grade,volume=1,max_sentences=5,
        )==[]
