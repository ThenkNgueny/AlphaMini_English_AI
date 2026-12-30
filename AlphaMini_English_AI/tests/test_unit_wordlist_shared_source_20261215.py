"""Shared printed Wordlist provider regression, independent of QA formatting.

Uses exact registered per-book source SHA and hard Unit scope. This is
machine source matching, not human/teacher-Gold IPA validation.
"""
from __future__ import annotations

from copy import deepcopy
import json
import re
from functools import lru_cache

import pytest

from src.question_answering.source_unit_vocabulary_v3 import verified_unit_vocabulary
from src.question_answering.student_wordlist_visibility_v1 import visible_unit_wordlist as display
from src.question_answering.unit_wordlist_shared_source_v1 import (
    visible_unit_wordlist,source_bound_unit_candidates,
)
from src.question_answering.unit_wordlist_fuseki_reader_v1 import fetch_unit_words
from src.rag.kb_adapter import KBDataReader


@lru_cache(maxsize=10)
def source_profile(grade,volume,unit):
    reader=KBDataReader()
    source=reader.registered_source(grade,volume)
    profile=json.loads((
        reader.profiles_root/source.source_sha256/f"unit-{unit:02d}.json"
    ).read_text("utf8"))
    return source,profile


@pytest.mark.parametrize("grade,volume,unit,word",[
    (3,1,10,"badminton"),
    (7,1,1,"belong to"),
    (9,1,10,"pole"),
    (10,1,3,"trumpet"),
])
def test_same_wordlist_source_in_explicit_and_unit_study(grade,volume,unit,word):
    source,profile=source_profile(grade,volume,unit)
    reader=KBDataReader()
    explicit=verified_unit_vocabulary(
        profile,"Các từ vựng nào cần học?",reader=reader,maximum=250
    )
    unified=visible_unit_wordlist(profile,reader=reader,maximum=250)
    assert explicit is not None and unified is not None
    assert unified[0]==display(explicit[0])
    assert unified[1]==explicit[1]
    assert ("**"+word+"**") in unified[0]
    assert "IPA: chưa có nguồn đối chiếu" not in unified[0]
    assert "Nghĩa: OCR chưa đối chiếu" not in unified[0]
    assert all(
        row["graph"]=="urn:alphamini:kb-v3:source:"+source.source_sha256
        and int(row["grade"])==grade
        and int(row["volume"])==volume
        and int(row["unit_number"])==unit
        for row in unified[1]
    )


def test_hobbies_full_source_wordlist_no_silent_13_item_limit():
    source,profile=source_profile(7,1,1)
    text,proofs=visible_unit_wordlist(profile,reader=KBDataReader())
    words=re.findall(r"(?m)^- \*\*([^*]+)\*\*",text)
    assert len(words)>=21,words
    assert "belong to" in words and "valuable" in words
    assert len(proofs)==len(words)
    assert all(int(p["page"])==138 for p in proofs)
    assert "nguồn" in text.casefold() or "wordlist" in text.casefold()


def test_shared_candidate_provider_keeps_same_fuseki_bookmap_rows():
    reader=KBDataReader()
    _,profile=source_profile(7,1,1)
    published=fetch_unit_words(profile)
    shared=source_bound_unit_candidates(profile,reader,published=published)
    assert len(shared)>=21
    assert any(row["word"]=="belong to" for row in shared)
    assert len({(row["source"]["page"],row["source"]["block"],row["word"])
                for row in shared})==len(shared)


def test_wrong_book_source_sha_is_rejected_not_merged():
    reader=KBDataReader()
    _,profile=source_profile(7,1,1)
    _,other=source_profile(10,1,3)
    forged=dict(profile,source_graph=other["source_graph"])
    with pytest.raises(ValueError,match="source graph"):
        source_bound_unit_candidates(forged,reader,published=[])


def test_wrong_unit_does_not_leak_hobbies_wordlist():
    reader=KBDataReader()
    _,profile=source_profile(7,1,2)
    text,_=visible_unit_wordlist(profile,reader=reader)
    words=re.findall(r"(?m)^- \*\*([^*]+)\*\*",text)
    assert "belong to" not in words


def test_live_source_modes_list_all_21_grade7_words_without_truncation():
    """KB + RAG must use the same source-backed printed Wordlist vocabulary."""
    import uuid,re,sqlite3
    from fastapi.testclient import TestClient
    from src.web.app import app
    from src.web import db
    answers={}
    sessions=[]
    try:
        with TestClient(app) as client:
            for kb,rag,name in [
                (True,False,"kb"),
                (False,True,"rag"),
                (True,True,"hybrid"),
            ]:
                session="qa_wordlist_parity_"+uuid.uuid4().hex
                sessions.append(session)
                response=client.post("/api/chat",json={
                    "question":"Cho từ vựng Unit 1 lớp 7 tập 1",
                    "session_id":session,"grade_scope":7,
                    "kb_enabled":kb,"rag_enabled":rag,
                    "ollama_enabled":False,
                })
                assert response.status_code==200,response.text[:320]
                result=response.json()
                assert result["intent"]=="GET_VOCAB"
                assert result["error"] is None
                words=re.findall(r"(?m)^\d+\. \*\*([^*]+)\*\*",
                                 result["answer_text"])
                assert len(words)==21,(name,words)
                assert len(set(words))==21
                assert "belong to" in words
                assert len(result["evidence"])>=21
                answers[name]=set(words)
        assert answers["kb"]==answers["rag"]==answers["hybrid"]
    finally:
        with sqlite3.connect(db.DEFAULT_DB_PATH,timeout=30) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            for session in sessions:
                conn.execute("DELETE FROM chat_session WHERE id=?",(session,))
            conn.commit()

@pytest.mark.parametrize("grade,volume,unit,expected",[
    (3,1,10,10),(7,1,1,21),(9,1,10,10),(10,1,3,16),
])
def test_scoped_wordlist_exact_parity_and_no_duplicate_corrected_headwords(
        grade,volume,unit,expected):
    from src.question_answering.source_scoped_learning_v1 import (
        parse_learning,collect
    )
    reader=KBDataReader()
    _,profile=source_profile(grade,volume,unit)
    direct_text,_=visible_unit_wordlist(profile,reader=reader)
    direct=set(re.findall(r"(?m)^- \*\*([^*]+)\*\*",direct_text))
    request=parse_learning(f"Cho từ vựng Unit {unit} lớp {grade} tập {volume}")
    rows,error=collect(request,reader)
    assert error is None,error
    words=[r["word"] for r in rows]
    assert len(direct)==len(words)==expected
    assert len(set(words))==len(words)
    assert set(words)==direct
    assert all(r["graph"]==profile["source_graph"] for r in rows)
