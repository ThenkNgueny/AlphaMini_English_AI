"""A grade choice can retain but cannot implicitly expand or switch access."""
from contextlib import contextmanager
from uuid import uuid4

import pytest

from src.question_answering.learning_selection_v1 import grade_reply


@pytest.mark.parametrize("text,expected",[
    ("Học tiếp lớp 3","retain"),
    ("Không, học tiếp lớp 3 nhé","retain"),
    ("Mình muốn ở lại lớp hiện tại","retain"),
    ("Không chuyển sang lớp 4","retain"),
    ("Không cần đổi lớp","retain"),
    ("Ừ, nói tiếp đi","ambiguous"),
    ("Tiếp tục đi","ambiguous"),
    ("Không chuyển sang lớp 5","negative"),
    ("Chuyển sang lớp 4",None),
    ("Lớp 4 có bao nhiêu bài?",None),
])
def test_grade_reply_classification(text,expected):
    assert grade_reply(text,3,4)==expected


@pytest.fixture
def api(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from src.web import db,routes_robot,routes_chat
    from src.web.app import app
    from src.kb.fuseki_client import FusekiClient
    from src.robot.education_client import Session
    monkeypatch.setattr(db,"DEFAULT_DB_PATH",tmp_path/"qa.sqlite")
    monkeypatch.setattr(routes_robot.s,"start_runtime",lambda:None)
    monkeypatch.setattr(routes_robot.s,"_auth_required",lambda:False)
    monkeypatch.setattr(routes_robot.s,"_education_busy",lambda *a:False)
    monkeypatch.setattr(routes_robot,"_perform_education_tts",lambda *a:pytest.fail("No hardware"))
    monkeypatch.setattr(FusekiClient,"update",lambda *a,**kw:pytest.fail("No Fuseki write"))
    monkeypatch.setattr(FusekiClient,"upload_turtle",lambda *a,**kw:pytest.fail("No Fuseki write"))
    hits=[]
    original=routes_chat._api_chat_source_modes
    def record(body,**kwargs):
        hits.append((body.question,body.grade_scope))
        return original(body,**kwargs)
    monkeypatch.setattr(routes_chat,"_api_chat_source_modes",record)
    with TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",50100)) as c:
        def calls(target,grade=None,unit=None):
            session=Session(require_lesson_scope=True)
            toggles=dict(kb_enabled=True,rag_enabled=True,ollama_enabled=False)
            initial=dict(grade_scope=grade,unit_scope=unit,**toggles)
            local_state=dict(grade_scope=grade,unit_scope=unit,tutor_only=grade is None)
            if target=="robot":
                if grade is None:
                    session.scope.update(toggles,tutor_chat_enabled=False)
                else:
                    session.configure(dict(initial,tutor_chat_enabled=False))
                monkeypatch.setattr(routes_robot.s,"_education_session",lambda *a:session)
                # Local Robot Chat simulator no longer requires a study login.
                assert c.get("/robot/chat").is_success
            def ask(q):
                if target=="robot":
                    res=c.post("/api/robot/education/chat",json=dict(question=q,robot_id="web",speak=False))
                else:
                    res=c.post("/api/chat",json=dict(question=q,session_id=session.sid,use_qwen3=False,**toggles,**local_state))
                assert res.status_code==200,res.text
                d=res.json()
                if target=="nlp" and d["route"]=="learning_scope_selected":
                    local_state.update(grade_scope=d["grade_scope"],unit_scope=d["unit_scope"],tutor_only=False)
                return d,(d.get("display_text") or d["answer_text"])
            return ask,session,hits,db
        yield calls


@pytest.mark.parametrize("target",["nlp","robot"])
@pytest.mark.parametrize("decline",["Học tiếp lớp 3","Không chuyển sang lớp 4"])
def test_pending_foreign_grade_can_be_declined_without_losing_current_unit(api,target,decline):
    ask,session,hits,db=api(target,3,2)
    foreign="Unit 11 lớp 4 tên gì và live nghĩa là gì?"
    for q in (foreign,"Ờ, tiếp tục đi."):
        d,a=ask(q)
        assert d["route"]=="learning_grade_conflict" and "chưa đổi lớp" in a.lower()
        assert (d["grade_scope"],d["unit_scope"])==(3,2) and not d.get("evidence")
    for q in (decline,"Tiếp tục đi"):
        d,a=ask(q)
        assert not d["error"] and d["route"]=="learning_grade_retained"
        assert (d["grade_scope"],d["unit_scope"])==(3,2)
        assert "tiếp tục học lớp 3, Unit 2" in a and "lớp 4" not in a and not d.get("evidence")
    assert not hits
    assert [m["content"] for m in db.list_recent_chat_messages(session.sid) if m["role"]=="user"]==[
        foreign,"Ờ, tiếp tục đi.",decline,"Tiếp tục đi"]
    d,a=ask("Chuyển sang lớp 4")
    assert d["route"]=="learning_scope_selected" and d["grade_scope"]==4 and d["unit_scope"] is None
    assert not hits  # consent changes scope; it never replays the old factual query
    d,a=ask(foreign)
    assert not d["error"] and "My home" in a and "PDF 76" in a


@pytest.mark.parametrize("target",["nlp","robot"])
@pytest.mark.parametrize("choice",["Học lớp 3","Học tất cả các lớp"])
def test_scope_required_is_a_visible_instruction_not_409_and_not_retrieval(api,target,choice):
    ask,session,hits,db=api(target)
    q="Lớp 4 có từ nào nói về thời tiết?"
    d,a=ask(q)
    assert d["route"]=="learning_scope_prompt" and d["intent"]=="CLARIFICATION_NEEDED"
    assert not d["error"] and not d.get("evidence") and d.get("grade_scope") is None
    assert "Em muốn học lớp mấy?" in a and "Tất cả các lớp" in a
    assert not hits and not session.lesson_ready()
    assert [m["content"] for m in db.list_recent_chat_messages(session.sid) if m["role"]=="user"]==[q]
    d,a=ask(choice)
    assert d["route"]=="learning_scope_selected" and not d["error"]
    if "tất cả" in choice:
        assert d["coverage"]["all_grades"] and d["grade_scope"] is None
    else:
        assert d["grade_scope"]==3
    if target=="robot":
        assert session.lesson_ready()
    assert not hits
