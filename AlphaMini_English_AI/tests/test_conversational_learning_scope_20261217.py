from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from src.kb.fuseki_client import FusekiClient
from src.robot.education_client import Session
from src.question_answering.learning_selection_v1 import parse_selection, lesson_followup
from src.web.app import app
from src.web import db, routes_robot


@pytest.mark.parametrize(("prompt","grade","unit"), [
    ("Tui muốn học bài của lớp 2",2,None),
    ("Mình muốn học lớp hai",2,None), ("Lop hai",2,None),
    ("Chào bro, cho em học lớp 5",5,None),
    ("Chuyển sang lớp 4",4,None), ("Lớp 3 đi",3,None),
    ("Em muốn học Unit 2 lớp 2",2,2),
    ("Học bài một lớp hai",2,1), ("Lớp 4 Unit 11",4,11),
    ("Unit 3",None,3), ("I want to study grade two",2,None),
    ("Học từ vựng lớp 2",2,None),
])
def test_selection_grammar_handles_natural_variations(prompt,grade,unit):
    act=parse_selection(prompt)
    assert act and (act.grade,act.unit)==(grade,unit)


@pytest.mark.parametrize("prompt",[
    "Unit 2 lớp 1 học gì?", "Lớp 2 có bao nhiêu Unit?", "Lớp 2 hay lớp 3",
    "Từ bike trong Unit 1 lớp 1 nghĩa là gì?", "Chào bạn",
    "Em nói 'muốn học lớp 2' trong tiếng Anh như thế nào?",
])
def test_factual_or_ambiguous_turn_cannot_switch_scope(prompt):
    assert parse_selection(prompt) is None


@pytest.fixture(params=["nlp","robot"])
def chat(request,monkeypatch,tmp_path):
    monkeypatch.setattr(db,"DEFAULT_DB_PATH",tmp_path/"qa.sqlite")
    monkeypatch.setattr(routes_robot.s,"start_runtime",lambda:None)
    monkeypatch.setattr(routes_robot.s,"_auth_required",lambda:False)
    monkeypatch.setattr(routes_robot.s,"_education_busy",lambda rid:False)
    robot=Session(require_lesson_scope=True)
    monkeypatch.setattr(routes_robot.s,"_education_session",lambda rid:robot)
    def barred(*a,**k):pytest.fail("No hardware, speech or Fuseki writes")
    monkeypatch.setattr(routes_robot,"_perform_education_tts",barred)
    monkeypatch.setattr(FusekiClient,"update",barred)
    monkeypatch.setattr(FusekiClient,"upload_turtle",barred)
    with TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",50100)) as c:
        sid=uuid4().hex
        def ask(q,**kw):
            if request.param=="robot":
                return c.post("/api/robot/education/chat",json={"robot_id":"web","question":q,"speak":False})
            return c.post("/api/chat",json={"question":q,"session_id":sid,
                "kb_enabled":True,"rag_enabled":True,"ollama_enabled":False,**kw})
        yield request.param,ask,c,robot


def ok(response):
    assert response.status_code==200,response.text
    return response.json()


def test_screenshot_flow_selects_and_locks_grade_and_unit_automatically(chat):
    target,ask,_,robot=chat
    r=ok(ask("Học 1 bài cụ thể"))
    assert r["route"]=="learning_scope_prompt" and "lớp mấy" in r["answer_text"]
    saved_sid=r["session_id"]
    r=ok(ask("Tui muốn học bài của lớp 2"))
    assert r["route"]=="learning_scope_selected" and r["grade_scope"]==2 and r["unit_scope"] is None
    assert r["coverage"]["scope_applied"] and r["session_id"]==saved_sid
    assert not r["rows"] and not r["evidence"]
    assert "lớp 2" in r["answer_text"] and "Unit 1" in r["answer_text"]
    r=ok(ask("Học Unit 1"))
    assert (r["grade_scope"],r["unit_scope"])==(2,1) and r["session_id"]==saved_sid
    if target=="robot":
        assert robot.scope["grade_scope"]==2 and robot.scope["unit_scope"]==1
    r=ok(ask("Học từ vựng"))
    assert r["evidence"],r
    for v in r["evidence"]:
        raw=v.get("raw") or {}
        assert str(raw.get("grade"))=="2",raw
        assert str(raw.get("unit_number") or raw.get("unit"))=="1",raw


def test_factual_out_of_scope_query_does_not_switch_but_explicit_choice_does(chat):
    target,ask,_,robot=chat
    original=ok(ask("Lớp 2 Unit 1"))
    bounded=ask("Từ bike nghĩa là gì ở Unit 1 lớp 1?")
    if target=="robot":
        assert bounded.status_code>=400 or not bounded.json().get("evidence")
        assert robot.scope["grade_scope"]==2 and robot.scope["unit_scope"]==1
    else:
        assert bounded.status_code>=400 or not bounded.json().get("evidence")
    changed=ok(ask("Chuyển sang lớp 4"))
    assert changed["grade_scope"]==4 and changed["unit_scope"] is None
    assert changed["session_id"]==original["session_id"]
    if target=="robot":
        assert robot.scope["grade_scope"]==4 and robot.scope["unit_scope"] is None


def test_unregistered_unit_is_clarification_not_scope_change(chat):
    target,ask,_,robot=chat
    first=ok(ask("Lớp 2 Unit 1"))
    wrong=ok(ask("Chọn Unit 99"))
    assert wrong["route"]=="learning_scope_prompt"
    assert wrong["grade_scope"]==2 and wrong["unit_scope"]==1
    assert wrong["session_id"]==first["session_id"]
    assert not wrong["coverage"]["scope_applied"]
    if target=="robot":
        assert robot.scope["unit_scope"]==1


def test_short_lesson_actions_require_grade_and_unit():
    assert lesson_followup("Học từ vựng",2,None) is None
    assert lesson_followup("Học từ vựng",2,1)=="Lấy từ vựng Unit 1 lớp 2"

def test_explicit_source_volume_cannot_be_switched_by_natural_request(chat):
    target,ask,_,_=chat
    if target=="robot":
        # With official grade scope and no individual-volume filter, volume 2 is valid.
        official=ok(ask("L\u1edbp 4 Unit 11"))
        assert official["coverage"]["scope_applied"] and official["unit_scope"]==11
        return
    from src.rag.kb_adapter import KBDataReader
    source=KBDataReader().registered_source(4,1)
    graph="urn:alphamini:kb-v3:source:"+source.source_sha256
    wrong=ok(ask("Lớp 4 Unit 11",graph=graph))
    assert wrong["route"]=="learning_scope_prompt" and not wrong["coverage"]["scope_applied"],wrong
    right=ok(ask("Lớp 4 Unit 1",graph=graph))
    assert right["coverage"]["scope_applied"] and right["unit_scope"]==1,right


@pytest.mark.parametrize("locked", ["tui học lớp 3", "Lớp 3 Unit 1"])
def test_foreign_grade_question_is_visible_non_retrieval_and_keeps_scope(chat, locked, monkeypatch):
    from src.web import routes_chat, chat_grade_scope, chat_audio_transcripts_v1
    target,ask,c,robot=chat
    chosen=ok(ask(locked))
    unit=chosen["unit_scope"]
    def no_retrieval(*args, **kwargs):
        pytest.fail("Grade clarification must precede LLM, graph access and audio lookup")
    with monkeypatch.context() as guard:
        guard.setattr(routes_chat, "_try_tutor_chat", no_retrieval)
        guard.setattr(chat_grade_scope,"grade_graphs",no_retrieval)
        guard.setattr(chat_audio_transcripts_v1,"try_audio_transcript_chat",no_retrieval)
        for original in (
            "  Unit 2 lớp 4 học gì?  ",
            "Từ live trong Unit 11 lop bon nghĩa là gì?",
            "Bài nghe Track 1 sách lớp 4",
        ):
            notice=ok(ask(original))
            assert notice["session_id"]==chosen["session_id"]
            assert notice["route"]=="learning_grade_conflict"
            assert notice["message_id"] and notice["error"] is None
            assert notice["coverage"]=={"scope_applied":False,"requested_grade":4}
            assert not notice["evidence"] and not notice["rows"]
            if target=="robot":
                assert notice["spoken_text"]==" ".join(notice["display_text"].split())
                assert notice["spoken_telemetry"]["speech_policy"]=="learner_notice"
                assert notice["spoken_telemetry"]["source_count"]==0
            else:
                assert not notice.get("spoken_text")
            assert (notice["grade_scope"],notice["unit_scope"])==(3,unit)
            assert "chuyển sang lớp 4 hay học tiếp lớp 3" in notice["answer_text"]
            if target=="robot":
                assert (robot.scope["grade_scope"],robot.scope["unit_scope"])==(3,unit)
                h=ok(c.get("/api/robot/education/history",params={"robot_id":"web"}))
                assert h["messages"][-1]["scope_choice"] == {"current_grade":3,"requested_grade":4,"unit":unit}
                assert "meta" not in h["messages"][-1]
            else:
                h=ok(c.get("/api/chat/history",params={"session_id":chosen["session_id"]}))
            assert h["messages"][-2]["role"]=="user" and h["messages"][-2]["content"]==original
            assert h["messages"][-1]["role"]=="assistant" and "Mình chưa đổi lớp" in h["messages"][-1]["content"]
        ambiguous=ok(ask("So sánh Unit 1 lớp 3 và lớp 4"))
        assert ambiguous["grade_scope"]==3 and not ambiguous["evidence"]
        assert ambiguous["coverage"]["requested_grade"] is None and "Tất cả các lớp" in ambiguous["answer_text"]
        invalid=ok(ask("Unit 2 lớp 13 học gì?"))
        assert invalid["error"]=="grade_out_of_scope" and invalid["grade_scope"]==3 and invalid["message_id"]
    changed=ok(ask("Chuyển sang lớp 4"))
    assert changed["session_id"]==chosen["session_id"] and changed["grade_scope"]==4 and changed["unit_scope"] is None
    if target=="robot":
        assert robot.scope["grade_scope"]==4 and not robot.scope["unit_scope"]
    r=ok(ask("Từ live trong Unit 11 lớp 4 nghĩa là gì?"))
    assert r["evidence"] and "sống" in r["answer_text"],r
    assert all(str(e["raw"].get("grade"))=="4" for e in r["evidence"])
