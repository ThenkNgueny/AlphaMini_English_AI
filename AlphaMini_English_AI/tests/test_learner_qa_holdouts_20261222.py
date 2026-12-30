"""Tests hold out word/facet phrases and Unit selection from the original fix."""
import pytest

from src.question_answering.learner_composed_qa_v1 import parse
from src.question_answering.learner_example_dialogue_v1 import (
    SourceQuestion, explain_question_grammar, parse_source_question,
    render_source_question, translate_source_question,
)

LEXICAL = "Cho em IPA của ball, phát âm của book và cách dịch của bike trong Unit 1 lớp 1. Ghi riêng từng mục."
TEMPLATE = "Trích một câu hỏi tiếng Anh trong Unit 1 lớp 9 tập 1, dịch sang tiếng Việt và giải thích ngữ pháp của câu ngay trong cùng một câu trả lời."
HOLDOUT = "Lấy một câu hỏi tiếng Anh trong Unit 2 lớp 8 tập 1, dịch và ghi trang PDF. Giải thích cấu trúc câu."


def test_bound_fields_and_exclusions_apply_only_to_requested_terms():
    assert parse(LEXICAL,1,1).facets == (
        ("ball",False,True),("book",False,True),("bike",True,False))
    q="Cho IPA của ball và book, nghĩa của bike. Không cần ghi IPA của book. Unit 1 lớp 1."
    assert parse(q,1,1).facets==(("ball",False,True),("bike",True,False))
    q="IPA của ball và book, nghĩa của bike nhưng đừng dịch bike. Unit 1 lớp 1."
    assert parse(q,1,1).facets==(("ball",False,True),("book",False,True))
    q="Cho nghĩa và phiên âm của ball và book, đừng dịch. Unit 1 lớp 1."
    assert parse(q,1,1).facets==(("ball",False,True),("book",False,True))
    q="Book đọc sao, bike dịch ra sao? Unit 1 lớp 1."
    assert parse(q,1,1).facets==(("book",False,True),("bike",True,False))


def test_translation_and_grammar_are_independent_and_negatable():
    req=parse_source_question(TEMPLATE,9,1)
    assert req.translation and req.grammar
    q="Trích một câu hỏi tiếng Anh trong Unit 2 lớp 8 tập 1 và giải thích ngữ pháp, đừng dịch."
    req=parse_source_question(q,8,2)
    assert not req.translation and req.grammar
    assert translate_source_question("Where did you stay?")=="Bạn đã ở đâu?"
    assert translate_source_question("Were they friendly?")=="Lúc đó họ có thân thiện không?"
    assert "quá khứ đơn" in explain_question_grammar("Where did you stay?")
    assert "động từ khuyết thiếu" in explain_question_grammar("Who can you see in the pictures?")
    assert parse_source_question("Tự đặt một câu hỏi tiếng Anh trong Unit 2 lớp 8 rồi dịch.",8,2) is None


def test_unsupported_translation_preserves_source_quote_and_marks_partial():
    req=SourceQuestion(8,1,2,True,True)
    raw="What is your cousin's favourite hobby?"
    proof={"graph":"example","page":"19","block":"b19","label":raw}
    answer,rows,error,_=render_source_question(req,(raw,19,None,None,proof))
    assert rows==[proof] and error=="question_facets_partial"
    assert raw in answer and "PDF 19" in answer
    assert "Chưa có bản dịch đã kiểm tra" in answer and "Chưa xác minh được cấu trúc" in answer


@pytest.mark.parametrize("target",["nlp","robot"])
def test_three_previously_failing_qa_holdouts_through_real_endpoints(target,tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from src.web import db,routes_robot
    from src.web.app import app
    from src.robot.education_client import Session
    from src.kb.fuseki_client import FusekiClient
    monkeypatch.setattr(db,"DEFAULT_DB_PATH",tmp_path/"qa.sqlite")
    monkeypatch.setattr(routes_robot.s,"start_runtime",lambda:None)
    monkeypatch.setattr(routes_robot.s,"_auth_required",lambda:False)
    monkeypatch.setattr(routes_robot.s,"_education_busy",lambda *a:False)
    monkeypatch.setattr(routes_robot,"_perform_education_tts",lambda *a:pytest.fail("No hardware"))
    monkeypatch.setattr(FusekiClient,"update",lambda *a,**kw:pytest.fail("No Fuseki write"))
    monkeypatch.setattr(FusekiClient,"upload_turtle",lambda *a,**kw:pytest.fail("No Fuseki write"))
    with TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",50100)) as c:
        def ask(q,grade,unit):
            scope=dict(grade_scope=grade,unit_scope=unit,kb_enabled=True,rag_enabled=True,ollama_enabled=False)
            if target=="nlp":
                res=c.post("/api/chat",json=dict(question=q,use_qwen3=False,**scope))
            else:
                session=Session(require_lesson_scope=True)
                session.configure(dict(tutor_chat_enabled=False,**scope))
                monkeypatch.setattr(routes_robot.s,"_education_session",lambda *a:session)
                res=c.post("/api/robot/education/chat",json=dict(robot_id="web",question=q,speak=False))
            assert res.is_success,res.text
            out=res.json();assert not out["error"],out
            return out.get("display_text") or out["answer_text"]
        a=ask(LEXICAL,1,1)
        assert all(x in a for x in ("ball","book","bike","/bɔːl/","/bʊk/","xe đạp","PDF 74"))
        assert all(x not in a for x in ("quả bóng","quyển sách","/baɪk/"))
        a=ask(TEMPLATE,9,1)
        assert all(x in a for x in ("Who can you see in the pictures?","PDF 15","Bạn có thể nhìn thấy ai","Giải thích ngữ pháp","động từ khuyết thiếu"))
        a=ask(HOLDOUT,8,2)
        assert "PDF 19" in a and "Bản dịch tiếng Việt" in a and "Giải thích ngữ pháp" in a
        assert "Were they friendly?" in a or "Where did you stay?" in a or "What did you do there?" in a
