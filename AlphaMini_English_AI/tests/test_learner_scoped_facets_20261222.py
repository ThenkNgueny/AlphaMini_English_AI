import re
import uuid
import pytest
from src.question_answering.learner_composed_qa_v1 import parse

THREE="Trong Unit 1 lớp 1, cho em meaning của bike, IPA của book, rồi lấy IPA của ball nhưng đừng dịch ball. Mỗi mục ghi nguồn riêng. Đừng liệt kê cả Unit."
COUNT="Vì Unit 11 lớp 5 nằm ở tập 1, hãy cho tên Unit đó, đếm số Unit của từng tập và tính tổng nếu không tính Review. Nếu tiền đề của em sai thì sửa trước rồi trả lời hết."
STRICT="Chỉ dùng lớp 4 tập 1. Cho nghĩa và IPA của “live” trong Unit 11, kèm trang PDF. Nếu Unit không nằm trong tập này thì nói rõ, đừng tự đổi tập."
TITLE_WORD="Unit 11 lớp 4 tên gì và live nghĩa là gì?"


def test_hard_facet_order_and_negation():
    assert parse(THREE,1,1).facets == (("bike",True,False),("book",False,True),("ball",False,True))
    assert parse("Cho IPA của 'book', nghĩa của bike, và IPA của bike. Unit 1 lớp 1.",1,1).facets == (
        ("book",False,True),("bike",True,True))
    assert parse(THREE,4,1) is None
    assert parse(THREE,1,2) is None
    assert parse("Trong Unit 1 lớp 1: ghi IPA của book, ghi nghĩa của bike, đừng ghi IPA của bike.",1,1).facets == (
        ("book",False,True),("bike",True,False))


def test_false_volume_is_premise_not_filter():
    req=parse(COUNT,5,None)
    assert req.kind=="catalog" and req.volume is None and req.premise_volume==1
    assert parse(COUNT,5,12) is None


@pytest.fixture(scope="function")
def channels(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from src.web import db,routes_robot
    from src.web.app import app
    from src.robot.education_client import Session
    monkeypatch.setattr(db,"DEFAULT_DB_PATH",tmp_path/"qa.sqlite")
    monkeypatch.setattr(routes_robot.s,"start_runtime",lambda:None)
    monkeypatch.setattr(routes_robot.s,"_auth_required",lambda:False)
    monkeypatch.setattr(routes_robot.s,"_education_busy",lambda *a:False)
    monkeypatch.setattr(routes_robot,"_perform_education_tts",lambda *a:pytest.fail("No hardware"))
    with TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",50100)) as c:
        def ask(q,grade,unit,target):
            if target=="nlp":
                r=c.post("/api/chat",json=dict(session_id=uuid.uuid4().hex,question=q,grade_scope=grade,unit_scope=unit,kb_enabled=True,rag_enabled=True,ollama_enabled=False,use_qwen3=False))
            else:
                session=Session(require_lesson_scope=True)
                session.configure(dict(grade_scope=grade,unit_scope=unit,kb_enabled=True,rag_enabled=True,ollama_enabled=False,tutor_chat_enabled=False))
                monkeypatch.setattr(routes_robot.s,"_education_session",lambda *a:session)
                r=c.post("/api/robot/education/chat",json=dict(robot_id="web",question=q,speak=False))
            assert r.is_success,r.text
            return r.json()
        yield ask


@pytest.mark.parametrize("target",["nlp","robot"])
def test_hard_scoped_answers(channels,target):
    def ask(q,g,u=None):
        d=channels(q,g,u,target)
        return d,d.get("display_text") or d["answer_text"]
    d,a=ask(THREE,1,1)
    items=[x for x in a.splitlines() if x.startswith("- ")]
    assert not d["error"] and len(items)==3 and a.count("PDF 74")==3
    assert "bike" in items[0] and "xe đạp" in items[0] and "/baɪk/" not in items[0]
    assert "book" in items[1] and "/bʊk/" in items[1] and "quyển sách" not in items[1]
    assert "ball" in items[2] and "/bɔːl/" in items[2] and "quả bóng" not in a
    d,a=ask(COUNT,5)
    assert not d["error"] and "Family time" in a and "thuộc tập 2, không phải tập 1" in a and "20 Unit" in a and "tập 1: 10 Unit" in a and "tập 2: 10 Unit" in a
    d,a=ask("How many units are there in Grade 5, Volume 1, excluding Review?",5)
    assert not d["error"] and "10 Unit" in a and d["evidence"]
    d,a=ask(STRICT,4)
    assert "Unit 11 không nằm trong lớp 4 tập 1" in a and "/lɪv/" not in a and "My home" not in a
    assert not d.get("evidence")
    d,a=ask(TITLE_WORD,4)
    assert not d["error"] and "My home" in a and "live" in a and "/lɪv/" in a and "PDF 76" in a
