"""Explicit code-switched lexical targets win over old session context."""
import pytest
from src.question_answering.lexical_intent_v3 import (
    parse_lexical_question,parse_reverse_lexical_question,
)
from src.question_answering.question_understanding_v3 import analyze_question

@pytest.mark.parametrize("question, intent, term",[
    ("Cho em meaning của bike","GET_WORD_MEANING","bike"),
    ("What is the meaning of bike trong Unit 1 lớp 1?","GET_WORD_MEANING","bike"),
    ("Cho em IPA của bike","GET_WORD_PRONUNCIATION","bike"),
    ("Meaning của live trong bài này là gì?","GET_WORD_MEANING","live"),
    ("Cho em pronunciation của từ “notebook” trong lớp 1 nhé","GET_WORD_PRONUNCIATION","notebook"),
    ("Meaning của get on the bus trong Unit 3?","GET_WORD_MEANING","get on the bus"),
    ("Meaning của go to school trong Unit 2 lớp 4?","GET_WORD_MEANING","go to school"),
    ("What's the meaning of school in this lesson?","GET_WORD_MEANING","school"),
    ("Can you tell me the meaning of small in Unit 2?","GET_WORD_MEANING","small"),
    ("Cho em IPA của zafflebloop","GET_WORD_PRONUNCIATION","zafflebloop"),
])
def test_explicit_term_always_precedes_verified_old_term(question,intent,term):
    result=analyze_question(question,previous_lexical_term="book")
    assert result.lexical is not None
    assert result.lexical.intent==intent
    assert result.lexical.term==term
    assert not result.contextual

@pytest.mark.parametrize("question",["Cho em IPA của nó","What is its meaning?"])
def test_only_true_ellipsis_reuses_previous_word(question):
    assert parse_lexical_question(question) is None
    result=analyze_question(question,previous_lexical_term="book")
    assert result.contextual and result.lexical.term=="book"

def test_explicit_reverse_lookup_still_uses_vietnamese_gloss():
    result=parse_reverse_lexical_question("What is the meaning of xe đạp trong Unit 1 lớp 1?")
    assert result and result.intent=="FIND_WORD_BY_MEANING" and result.term=="xe đạp"


@pytest.mark.parametrize("interface",["chat","robot"])
def test_same_session_does_not_substitute_old_word_for_new_explicit_target(tmp_path,monkeypatch,interface):
    from fastapi.testclient import TestClient
    from src.web.app import app
    from src.web import db,routes_robot
    from src.robot import education_client
    monkeypatch.setattr(db,"DEFAULT_DB_PATH",tmp_path/"chat.sqlite")
    monkeypatch.setattr(routes_robot.s,"start_runtime",lambda:None)
    monkeypatch.setattr(routes_robot.s,"_education_busy",lambda _id:False)
    session=education_client.Session(require_lesson_scope=True)
    monkeypatch.setattr(routes_robot.s,"_education_session",lambda _id:session)
    with TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",50100)) as client:
        conf=dict(grade_scope=1,unit_scope=1,kb_enabled=True,rag_enabled=True,ollama_enabled=False)
        if interface=="robot":
            assert client.post("/api/robot/education/configure",json=dict(conf,robot_id="web")).status_code==200
        def ask(q):
            if interface=="robot":
                r=client.post("/api/robot/education/chat",json=dict(robot_id="web",question=q,speak=False))
            else:
                r=client.post("/api/chat",json=dict(conf,session_id="mixed-lexical-referent",question=q,use_qwen3=False))
            assert r.status_code==200,r.text
            return r.json()
        assert "quyển sách" in ask("Từ book có nghĩa là gì?")["answer_text"]
        new=ask("Cho em meaning của bike")
        assert "xe đạp" in new["answer_text"] and "quyển sách" not in new["answer_text"]
        unknown=ask("Cho em IPA của zafflebloop")
        assert "quyển sách" not in unknown["answer_text"]
        assert "xe đạp" not in unknown["answer_text"]
        assert not unknown["evidence"]
