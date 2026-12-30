"""Student robot teacher scope: grade required, Unit optional, never leak other Units."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from src.robot.education_client import Session, EducationError, normalize_scope
from src.robot.learning_scope import (
    registered_units, explicitly_other_unit, evidence_matches_unit,
)
from src.robot import service as robot_service
from src.web.app import app
from src.web import db
from src.web.routes_robot import Scope


def test_source_catalogue_comes_from_registered_profile_not_static_list():
    rows=registered_units(4)
    assert len(rows)==20
    assert (rows[0]["grade"],rows[0]["volume"],rows[0]["unit"])==(4,1,1)
    assert rows[0]["title"]=="My friends"
    assert rows[-1]["unit"]==20
    assert any(row["unit"]==11 and row["volume"]==2 for row in rows)


def test_strict_scope_rejects_unselected_and_invalid_unit():
    session=Session(require_lesson_scope=True)
    # Local simulator preserves normal conversation before a lesson is
    # chosen; the Core receives tutor_only and no textbook evidence.
    from src.robot import education_client as ed
    notice={"session_id":session.sid,"answer_text":"Em muốn học lớp mấy?","intent":"CLARIFICATION_NEEDED","route":"learning_scope_prompt","evidence":[],"rows":[]}
    with patch.object(ed,"request",return_value=notice) as core:
        result=session.ask("Unit 1 lớp 4 học gì")
    assert core.call_args.args[1]["tutor_only"] is True
    assert not result["evidence"]
    with pytest.raises(ValueError,match="Hãy chọn"):
        session.configure({})
    with pytest.raises(ValueError,match="Chọn một lớp"):
        normalize_scope({"unit_scope":1})
    with pytest.raises(ValueError,match="chưa có nguồn sách"):
        normalize_scope({"grade_scope":4,"unit_scope":29})
    with pytest.raises(ValueError):
        normalize_scope({"grade_scope":4,"unit_scope":"1"})
    rag_only=normalize_scope({"grade_scope":4,"unit_scope":1,
                               "kb_enabled":False,"rag_enabled":True})
    assert rag_only["rag_enabled"] is True and rag_only["kb_enabled"] is False
    limited=normalize_scope({"grade_scope":4,"unit_scope":1,"kb_enabled":True,
                             "rag_enabled":True,"ollama_enabled":True})
    assert limited["rag_enabled"] is True and limited["ollama_enabled"] is False
    assert session.scope["grade_scope"] is None


def test_scoped_grade_and_unit_change_force_new_chat_session():
    s=Session(require_lesson_scope=True)
    original=s.sid
    s.configure({"grade_scope":4,"unit_scope":1,"ollama_enabled":False})
    assert s.sid!=original
    sid=s.sid
    s.configure({"grade_scope":4,"unit_scope":1,"ollama_enabled":False})
    assert s.sid==sid
    s.configure({"grade_scope":4,"unit_scope":2,"ollama_enabled":False})
    assert s.sid!=sid
    sid=s.sid
    s.configure({"grade_scope":5,"unit_scope":None,"ollama_enabled":False})
    assert s.sid!=sid
    with pytest.raises(ValueError):
        s.configure({})
    assert s.scope["grade_scope"]==5


def test_explicit_wrong_unit_detected_before_core():
    assert explicitly_other_unit("Unit 2 lớp 4 học gì?",1)
    assert explicitly_other_unit("Bài học 9 có những từ gì?",1)
    assert not explicitly_other_unit("lấy Unit 1 lớp 4",1)
    assert not explicitly_other_unit("america nghĩa là gì?",1)


def test_unit_evidence_requires_matching_source():
    def e(number):
        return {"raw":{"unit_number":number,"source_type":"verified_source_block"}}
    assert evidence_matches_unit({"answer_text":"Unit 1 học gì","evidence":[e("1"),e(None)]},1)
    assert not evidence_matches_unit({"answer_text":"Unit 1 học gì","evidence":[e("1"),e("2")]},1)
    assert not evidence_matches_unit({"answer_text":"Unit 2 học gì","evidence":[e("1")]},1)
    assert not evidence_matches_unit({"answer_text":"Hello world","evidence":[{"raw":{}}]},1)


def test_unknown_unit_rag_citations_on_other_pdf_pages_are_rejected():
    from src.rag.kb_adapter import KBDataReader
    book=KBDataReader().registered_source(4,1)
    graph="urn:alphamini:kb-v3:source:"+book.source_sha256
    valid={"answer_text":"Unit 1 — My friends", "evidence":[
        {"raw":{"grade":4,"volume":1,"unit_number":1,"graph":graph,"page":6}},
        {"raw":{"grade":4,"volume":1,"graph":graph,"pdf_page":13}}]}
    assert evidence_matches_unit(valid,1,grade=4)
    outside={"answer_text":"Unit 1 — My friends", "evidence":[
        {"raw":{"grade":4,"volume":1,"unit_number":1,"graph":graph,"page":6}},
        {"raw":{"grade":4,"volume":1,"graph":graph,"pdf_page":80}}]}
    assert not evidence_matches_unit(outside,1,grade=4)


def test_robot_service_creates_teacher_locked_sessions():
    # Isolate the test from real persisted teacher scope; never erase a
    # student's or teacher's existing web robot session on disk.
    with TemporaryDirectory(prefix="alphamini_teacher_scope_test_") as folder:
        original = robot_service.education.Session
        def test_session(identity, **options):
            return original(identity, state_root=folder, **options)
        with patch.object(robot_service,"_education_sessions",{}), \
             patch.object(robot_service.education,"Session",side_effect=test_session):
            session=robot_service._education_session("web")
            assert session.require_lesson_scope is True
            assert not session.lesson_ready()


def test_scope_model_and_route_are_explicit():
    body=Scope(robot_id="web",grade_scope=4,unit_scope=1)
    assert body.unit_scope==1
    from src.web.routes_robot import available_units
    with patch("src.web.routes_robot.require_local"):
        listing=available_units(request=None,grade=4)
    assert listing["grade"]==4
    assert listing["units"][0]["title"]=="My friends"


def test_real_chat_answer_in_scope_and_outside_unit_refused_in_history():
    with TemporaryDirectory(prefix="robot_lesson_scope_e2e_") as folder:
        with patch.object(db,"DEFAULT_DB_PATH",Path(folder)/"robot.sqlite"):
            with TestClient(app):
                s=Session(require_lesson_scope=True)
                s.configure({
                    "grade_scope":4,"unit_scope":1,
                    "kb_enabled":True,"rag_enabled":True,"ollama_enabled":False,
                })
                allowed=s.ask("Lấy Unit 1 lớp 4")
                assert allowed["intent"]=="GET_UNIT_INFO"
                assert len(allowed["evidence"])>=1
                denied=s.ask("Unit 2 lớp 4 học gì?")
                assert denied["error"]=="robot_scope_blocked"
                assert not denied["evidence"]
                assert denied["spoken_text"] == ""
                stored=s.history()["messages"]
                assert stored[-1]["content"]==denied["answer_text"]
                assert "Time and daily routines" not in stored[-1]["content"]
                # Ambiguous unit-agnostic questions must not show content
                # until the original Core evidence establishes Unit 1.
                s.ask("america có nghĩa là gì")
                last=s.history()["messages"][-1]
                assert "nước ngoài Unit 1" not in last["content"]
                assert last["meta"]["intent"] in {"GET_WORD_MEANING","ROBOT_SCOPE_BLOCKED","UNIT_SCOPE_NO_VERIFIED_RESULT"}
                if last["meta"]["intent"] == "UNIT_SCOPE_NO_VERIFIED_RESULT":
                    assert not last["meta"].get("evidence")


def test_retrieval_cross_unit_is_replaced_in_sqlite_not_merely_hidden():
    from src.robot.learning_scope import scope_refusal
    with TemporaryDirectory(prefix="robot_scope_post_result_") as folder:
        with patch.object(db,"DEFAULT_DB_PATH",Path(folder)/"test.sqlite"):
            db.init_db()
            s=Session(require_lesson_scope=True)
            s.configure({"grade_scope":4,"unit_scope":1})
            db.append_chat_message(s.sid,role="user",content="unit không rõ")
            db.append_chat_message(s.sid,role="assistant",
                                   content="Nội dung Unit 2 rất dài.",
                                   meta={"intent":"GET_UNIT_INFO",
                                         "evidence":[{"raw":{"unit_number":2}}]})
            with patch("src.robot.education_client.request",return_value={
                "session_id":s.sid,"answer_text":"Nội dung Unit 2 rất dài.",
                "intent":"GET_UNIT_INFO","evidence":[{"raw":{"unit_number":2}}],
                "error":None,
            }):
                result=s.ask("Nội dung này học gì?")
            assert result["error"]=="robot_scope_blocked"
            history=s.history()["messages"]
            assert len(history)==2
            assert history[-1]["content"]==scope_refusal(s.scope)
            assert history[-1]["meta"]["error"]=="robot_scope_blocked"
            assert "Unit 2 rất dài" not in str(history)
