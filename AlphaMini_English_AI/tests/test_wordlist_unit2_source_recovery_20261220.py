from __future__ import annotations

import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from src.robot.education_client import Session
from src.question_answering.source_sentence_quality_v3 import sentence_quality_score
from src.question_answering.unit_wordlist_image_meanings_v1 import _matches_printed_headword
from src.question_answering import unit_wordlist_lesson_context_v1 as context_gloss
from src.question_answering.unit_wordlist_shared_source_v1 import source_bound_unit_candidates
from src.rag.kb_adapter import KBDataReader
from src.web import db, routes_robot
from src.web.app import app
from src.web.chat_language import practice_request


def test_checked_vietnamese_words_are_not_treated_as_stray_ocr_letters():
    from src.question_answering.unit_student_presentation_v5 import meaningful_gloss
    assert meaningful_gloss("y tá")=="y tá"
    assert meaningful_gloss("băng, gạc y tế")=="băng, gạc y tế"
    assert meaningful_gloss("bò u")=="bò u"
    assert meaningful_gloss("q, gạc") is None


def test_phrase_intent_and_ocr_guard():
    for q in ("Đặt câu với cụm từ go to school","dat cau voi cum tu go to school"):
        req=practice_request(q)
        assert req and req.target_word=="go to school" and req.count==1
    assert practice_request("Tìm câu có cụm từ go to school trong sách") is None
    assert sentence_quality_score("I go to school at What about you?") is None
    assert sentence_quality_score("What time do you go to school?") is not None
    assert sentence_quality_score("I go to school at six thirty.") is not None
    assert _matches_printed_headword("go (to school)","go to school")
    assert not _matches_printed_headword("go (to bed)","go to school")
    assert not _matches_printed_headword("go (to school or work)","go to school")


def test_context_rejects_mismatched_physical_proof(tmp_path,monkeypatch):
    reader=KBDataReader()
    book=reader.registered_source(4,1)
    profile=json.loads((reader.profiles_root/book.source_sha256/"unit-02.json").read_text("utf8"))
    rows=source_bound_unit_candidates(profile,reader)
    source=next(row for row in rows if row["word"]=="at")
    assert source["reviewed_lesson_context"]["page"]==20
    row={**source,"meaning_vi":"","display_meaning_origin":""}
    folder=tmp_path/book.source_sha256;folder.mkdir()
    ledger=json.loads((context_gloss.DIR/book.source_sha256/"unit-02.json").read_text("utf8"))
    ledger["entries"][0]["raw"]="At seven fifteen."
    (folder/"unit-02.json").write_text(json.dumps(ledger),"utf8")
    monkeypatch.setattr(context_gloss,"DIR",tmp_path)
    assert context_gloss.apply_lesson_context_glosses(profile,[row],reader)==[row]


@pytest.mark.parametrize("surface",["nlp","robot"])
def test_screenshot_wordlist_and_followup(surface,tmp_path,monkeypatch):
    monkeypatch.setattr(db,"DEFAULT_DB_PATH",tmp_path/"test.sqlite")
    robot=Session(require_lesson_scope=True)
    monkeypatch.setattr(routes_robot.s,"start_runtime",lambda:None)
    monkeypatch.setattr(routes_robot.s,"_auth_required",lambda:False)
    monkeypatch.setattr(routes_robot.s,"_education_busy",lambda rid:False)
    monkeypatch.setattr(routes_robot.s,"_education_session",lambda rid:robot)
    def no_audio(*args,**kwargs):
        pytest.fail("Robot hardware not used")
    monkeypatch.setattr(routes_robot,"_perform_education_tts",no_audio)
    with TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",50100)) as c:
        if surface=="robot":
            url="/api/robot/education/chat"
            options=dict(robot_id="web",speak=False)
        else:
            url="/api/chat"
            options=dict(session_id=uuid4().hex,kb_enabled=True,rag_enabled=True,ollama_enabled=False)
        def ask(q):
            rr=c.post(url,json=dict(question=q,**options))
            assert rr.status_code==200,rr.text
            return rr.json()
        assert ask("Tui học lớp 4")["grade_scope"]==4
        out=ask("Unit 2 dạy những từ vựng gì")
        answer=out.get("display_text") or out["answer_text"]
        assert not out["error"] and out["evidence"]
        assert all(part in answer for part in ["vào (trước giờ cụ thể)","mười lăm","ba mươi","bốn mươi lăm","đi ngủ","đi học","bữa sáng","ˈskuːl"])
        assert "chưa có nguồn đối chiếu" not in answer
        example=ask("Đặt câu với cụm từ go to school")
        assert not example["error"] and example["evidence"],example
        assert "What time do you go to school?" in (example.get("display_text") or example["answer_text"])
        if surface=="nlp":
            direct=ask("Tìm câu có cụm từ go to school trong Unit 2 lớp 4")
            assert "I go to school at What about you?" not in direct["answer_text"]
            assert not direct["error"] and direct["evidence"]
