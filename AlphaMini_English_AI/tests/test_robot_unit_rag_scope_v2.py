"""Strict RAG-by-Unit: actual Core retrieval + hard source/citation rejection.

Uses temporary SQLite and the project's real indexed KB; no writes to RDF,
Fuseki, production Chat or the user's real robot sessions.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from src.rag.kb_adapter import KBDataReader
from src.rag.pipeline_adapter import KBRagResult
from src.web.chat_unit_scope import (
    valid_unit_evidence, valid_composed_evidence, guard_rag_result,
)
from src.web.app import app
from src.web import db


def _real_source(grade=4, unit=1):
    reader=KBDataReader()
    book=reader.registered_source(grade,1)
    graph="urn:alphamini:kb-v3:source:"+book.source_sha256
    from src.robot.learning_scope import _unit_pdf_ranges
    ranges=_unit_pdf_ranges(grade,unit)
    page=next(s for g,v,s,e in ranges if g==graph and v==1)
    block=(reader._dataset(book)["pages"][page-1]["blocks"][0]["block_id"])
    return dict(grade=grade,volume=1,unit_number=unit,
                source_graph=graph,source_sha256=book.source_sha256,
                pdf_page=page,source_block_ids=[block])


def test_correct_unit_evidence_and_cross_unit_spoof_are_not_equal():
    row=_real_source()
    assert valid_unit_evidence([row],grade=4,unit=1)
    assert valid_composed_evidence([{"raw":row}],"Unit 1 – My friends",grade=4,unit=1)
    assert not valid_unit_evidence([{**row,"unit_number":2}],grade=4,unit=1)
    assert not valid_unit_evidence([{**row,"source_graph":"urn:untrusted:fake"}],grade=4,unit=1)
    assert not valid_unit_evidence([{**row,"source_block_ids":[]}],grade=4,unit=1)
    assert not valid_composed_evidence([{"raw":row}],"Tổng hợp Unit 2",grade=4,unit=1)


def test_forged_unit_tag_on_a_real_other_unit_page_is_rejected():
    from src.robot.learning_scope import _unit_pdf_ranges
    reader=KBDataReader()
    book=reader.registered_source(4,1)
    graph="urn:alphamini:kb-v3:source:"+book.source_sha256
    unit2page=next(start for g,v,start,end in _unit_pdf_ranges(4,2)
                   if g==graph and v==1)
    page=next(x for x in reader._dataset(book)["pages"]
              if x["page_number"]==unit2page)
    forged={
        "grade":4,"volume":1,"unit_number":1,
        "source_graph":graph,"source_sha256":book.source_sha256,
        "pdf_page":unit2page,
        "source_block_ids":[page["blocks"][0]["block_id"]],
    }
    assert not valid_unit_evidence([forged],grade=4,unit=1)


def test_registered_wordlist_appendix_is_allowed_for_selected_unit():
    import json
    from src.question_answering.unit_wordlist_fuseki_reader_v1 import fetch_unit_words
    reader=KBDataReader()
    book=reader.registered_source(4,1)
    graph="urn:alphamini:kb-v3:source:"+book.source_sha256
    profile=json.loads(
        (reader.profiles_root/book.source_sha256/"unit-01.json").read_text("utf8")
    )
    entry=next(x for x in fetch_unit_words(profile) if x["word"]=="america")
    row={
        "grade":4,"volume":1,"unit_number":1,
        "source_graph":graph,"source_sha256":book.source_sha256,
        "pdf_page":entry["source"]["page"],
        "source_block_ids":[entry["source"]["block"]],
    }
    assert valid_unit_evidence([row],grade=4,unit=1)


def test_glossary_cell_must_prove_the_exact_unit_word_and_field():
    from src.rag.source_wordlist_phrase_v1 import rag_wordlist_entry
    result = rag_wordlist_entry(
        "america có nghĩa là gì", "america", "GET_WORD_MEANING",
        grade=4, volume=1, unit=1,
    )
    assert result is not None
    cell = next(item for item in result.sources
                if item.get("evidence_role") == "verified_samebook_glossary_meaning")
    assert valid_unit_evidence([cell], grade=4, unit=1)
    for altered in (
        {**cell, "word": "australia"},
        {**cell, "evidence_role": "verified_samebook_glossary_pronunciation"},
        {**cell, "excerpt": "unrelated meaning"},
        {**cell, "unit_number": 2},
    ):
        assert not valid_unit_evidence([altered], grade=4, unit=1)


def test_malicious_rag_citation_is_rejected_before_answer_composition():
    row=_real_source()
    bad={**row,"unit_number":2}
    result=KBRagResult(
        question="Unit 1 lớp 4",status="answered",intent="unit_overview",
        answer="NỘI DUNG UNIT 2 KHÔNG ĐƯỢC HIỂN THỊ",sources=[bad],
        retrieved_chunks=[{"raw":"out_of_unit"}],
        query_analysis={},retrieval_trace={},warnings=[],
        speech_text="leak",format_mode="deterministic",generation_trace={},
    )
    with patch("src.rag.kb_adapter.validate_rag_citations",return_value=None):
        guarded=guard_rag_result(result,grade=4,unit=1)
    assert guarded.status=="insufficient_evidence"
    assert guarded.sources==[] and guarded.retrieved_chunks==[]
    assert "NỘI DUNG UNIT 2" not in guarded.answer
    assert guarded.speech_text==""


def test_core_native_rag_only_and_mixed_same_locked_unit():
    with TemporaryDirectory(prefix="unit_scoped_rag_core_") as folder:
        with patch.object(db,"DEFAULT_DB_PATH",Path(folder)/"chat.sqlite"):
            with TestClient(app) as client:
                for kb,rag,question in [
                    (False,True,"lấy unit 1 lớp 4"),
                    (True,True,"lấy unit 1 lớp 4"),
                    (True,True,"america có nghĩa là gì"),
                    (False,True,"america có nghĩa là gì"),
                ]:
                    result=client.post("/api/chat",json={
                        "question":question,"grade_scope":4,"unit_scope":1,
                        "session_id":"isolated-"+str(kb)+str(rag)+question[:3],
                        "kb_enabled":kb,"rag_enabled":rag,"ollama_enabled":False,
                    })
                    assert result.status_code==200,result.text
                    data=result.json()
                    assert data["error"] is None,data["answer_text"]
                    assert data["unit_scope"]==1 and data["grade_scope"]==4
                    assert valid_composed_evidence(
                        data["evidence"],data["answer_text"],grade=4,unit=1,
                    ),data
                    assert data["rag_telemetry"]["called"] is True
                off=client.post("/api/chat",json={
                    "question":"Unit 2 lớp 4 học gì?","grade_scope":4,"unit_scope":1,
                    "kb_enabled":False,"rag_enabled":True,
                })
                assert off.status_code==400


@pytest.mark.parametrize("kb,rag",[(True,False),(False,True)])
def test_locked_grade4_vocabulary_reuses_verified_wordlist_citations(kb,rag,tmp_path):
    with patch.object(db,"DEFAULT_DB_PATH",tmp_path/"locked-wordlist.sqlite"):
        with TestClient(app) as client:
            response=client.post("/api/chat",json={
                "question":"Từ vựng Unit 11 lớp 4 tập 2","grade_scope":4,"unit_scope":11,
                "kb_enabled":kb,"rag_enabled":rag,"ollama_enabled":False,
            })
    assert response.status_code==200,response.text
    result=response.json()
    assert result["error"] is None,result["answer_text"]
    assert "**live**" in result["answer_text"]
    assert "sống" in result["answer_text"] and "/lɪv/" in result["answer_text"]
    assert valid_composed_evidence(result["evidence"],result["answer_text"],grade=4,unit=11)


def test_invalid_unscoped_unit_and_no_grade_rejected_by_core():
    with TemporaryDirectory(prefix="unit_scoped_rag_bad_") as folder:
        with patch.object(db,"DEFAULT_DB_PATH",Path(folder)/"chat.sqlite"):
            with TestClient(app) as client:
                invalid=client.post("/api/chat",json={
                    "question":"lấy unit 1 lớp 4","unit_scope":1,
                    "kb_enabled":False,"rag_enabled":True,
                })
                assert invalid.status_code==400
                invalid=client.post("/api/chat",json={
                    "question":"lấy unit 1 lớp 4","grade_scope":4,"unit_scope":29,
                    "kb_enabled":False,"rag_enabled":True,
                })
                assert invalid.status_code==400
