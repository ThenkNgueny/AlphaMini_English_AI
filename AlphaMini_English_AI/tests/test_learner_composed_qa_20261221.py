import pytest
from src.question_answering.learner_composed_qa_v1 import parse
from src.web.chat_dialogue_followups_v1 import verified_rag_word
from scripts.qa_reported_eight_20261221 import CASES


@pytest.mark.parametrize("case,grade,unit,kind",[
    (2,1,1,"words"), (3,11,None,"words"), (4,9,None,"question"),
    (5,5,None,"catalog"), (7,4,None,"words"),
])
def test_original_composed_turns(case,grade,unit,kind):
    request=parse(CASES[case-1][2][0],grade,unit)
    assert request and request.kind==kind


def test_composition_does_not_escape_grade_or_unit():
    exact=CASES[2][2][0]
    assert parse(exact,10) is None
    assert parse(exact,11,7) is None
    assert parse('Từ book hiện ở trang nào trong Unit 1 lớp 1?',1,1) is None


@pytest.mark.parametrize("outer,wrong",[("source_graph","g2"),("grade",2),("unit_number",2),("pdf_page",75),("source_block_ids",["b2"])])
def test_rag_referent_requires_outer_citation_match(monkeypatch,outer,wrong):
    from src.web import chat_vocab_ordinal_memory as memory
    row=dict(word="bike",grade="1",volume="1",unit_number=1,graph="g1",page="74",block="b1")
    cite=dict(grade=1,volume=1,unit_number=1,source_graph="g1",pdf_page=74,
              source_block_ids=["b1"],unit_vocab_row=row)
    monkeypatch.setattr(memory,"anchored_physical_row",lambda value: value)
    assert verified_rag_word(cite,grade_scope=1,unit_scope=1)==row
    assert verified_rag_word(dict(cite,**{outer:wrong}),grade_scope=1,unit_scope=1) is None


def test_learner_projected_manage_keeps_ipa_and_hides_internals(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from src.robot.education_client import Session
    from src.web import db,routes_robot
    from src.web.app import app
    session=Session(require_lesson_scope=True)
    session.configure(dict(all_grades=True,kb_enabled=True,rag_enabled=True,ollama_enabled=False,tutor_chat_enabled=False))
    monkeypatch.setattr(db,"DEFAULT_DB_PATH",tmp_path/"learner.sqlite")
    monkeypatch.setattr(routes_robot.s,"start_runtime",lambda:None)
    monkeypatch.setattr(routes_robot.s,"_auth_required",lambda:False)
    monkeypatch.setattr(routes_robot.s,"_education_busy",lambda *a:False)
    monkeypatch.setattr(routes_robot.s,"_education_session",lambda *a:session)
    monkeypatch.setattr(routes_robot,"_perform_education_tts",lambda *a:pytest.fail("No hardware"))
    with TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",50100)) as c:
        r=c.post("/api/robot/education/chat",json=dict(robot_id="web",question=CASES[2][2][0],speak=False))
        history=c.get("/api/robot/education/history")
    assert r.is_success,r.text
    d=r.json()
    assert not d["error"] and all(t in d["display_text"] for t in ("Unit 7","Unit 8","cố gắng","quản lí","/ˈmænɪdʒ/","PDF 130"))
    assert "SourceBlock" not in d["display_text"]
    assert history.is_success, history.text
    assert all(not {"meta","rows","evidence","sparql_query"} & message.keys()
               for message in history.json()["messages"] if message["role"]=="assistant")
