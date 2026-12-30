"""Reported-speech composition, source scopes and one-question practice."""
import pytest
from src.question_answering.source_grammar_focus_v1 import concepts, lookup_any
from src.web import chat_practice_state_v1 as drill

Q="Explain the differences between reported statements and reported questions. Include their structures, tense backshift rules, changes in pronouns/time/place expressions, and word order rules. Give three pairs of English examples with Vietnamese translations, explain why each structure is used, and cite the correct textbook pages. Finally, ask me one fill-in-the-blank question without revealing the answer."


def evidence(result):
    return [{"subject":p["block"],"predicate":"original_pdf_grammar_topic",
             "object":p["label"],"raw":p} for p in result["proofs"]]


def check_reply(text,hidden="had misplaced"):
    assert text.count("Direct:")==3
    assert text.count("Reported:")==3
    assert text.count("Dịch tiếng Việt:")==3
    assert text.count("Why:")==3
    assert "if/whether" in text and "wh-word" in text and "said (that)" in text
    assert "present perfect" in text and "here → there" in text and "subject before verb" in text
    assert "PDF page 102" in text and "Grade 10, Unit 9" in text
    assert "___" in text and text.count("___")==1
    assert hidden not in text


def test_unrestricted_composed_source_and_hidden_cloze():
    assert len(concepts(Q))==2
    result=lookup_any(Q)
    assert result["grade"]==10 and result["units"]==[9]
    assert len(result["proofs"])==22 and all(p["page"]=="102" for p in result["proofs"])
    cloze,state=drill.compose_source_cloze(Q,evidence(result),grade=10,unit=9,graph=result["graph"],display=result["answer"])
    check_reply(result["answer"]+"\n"+cloze)
    assert "had misplaced" not in str(state)
    assert "key_sha256" in state
    messages=[{"role":"assistant","meta":{"intent":"GET_GRAMMAR_EXPLANATION",drill._STATE_KEY:state}}]
    later=drill.transition("had misplaced",messages,grade=10,unit=9,graph=result["graph"])
    assert later[1]["status"]=="practice_correct"
    hint=drill.transition("hint",messages,grade=10,unit=9,graph=result["graph"])
    assert "past-perfect" in hint[0] and "had misplaced" not in hint[0]


def test_scope_and_variants():
    result=lookup_any(Q,grade=8)
    assert result["grade"]==8 and result["units"]==[11,12]
    assert {p["page"] for p in result["proofs"]}=={"118","128"}
    assert lookup_any(Q,grade=4) is None
    assert lookup_any(Q,grade=8,unit=11) is None
    assert lookup_any(Q,grade=8,unit=12) is None
    statements=lookup_any("Explain reported statements and give one example.",grade=8,unit=11)
    assert "PDF page 118" in statements["answer"] and statements["answer"].count("Direct:")==1
    questions=lookup_any("Explain reported questions and give one example.",grade=8,unit=12)
    assert "PDF page 128" in questions["answer"] and questions["answer"].count("Direct:")==1
    q="Phân biệt câu tường thuật dạng kể và câu hỏi tường thuật. Cho hai cặp ví dụ, dịch nghĩa tiếng Việt, giải thích vì sao."
    a=lookup_any(q)
    assert a["answer"].count("Trực tiếp:")==2 and a["answer"].count("Tường thuật:")==2
    assert "PDF trang 102" in a["answer"]
    a=lookup_any("Compare reported statements and reported questions. Do not give examples.")
    assert "Direct:" not in a["answer"]


def test_robot_simulator_all_grades_actual_education_endpoint(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from src.robot import education_client
    from src.web import routes_robot,db
    from src.web.app import app
    monkeypatch.setattr(db,"DEFAULT_DB_PATH",tmp_path/"reported-robot.sqlite")
    monkeypatch.setattr(routes_robot.s,"start_runtime",lambda:None)
    monkeypatch.setattr(routes_robot.s,"_education_busy",lambda _id:False)
    session=education_client.Session(require_lesson_scope=True)
    monkeypatch.setattr(routes_robot.s,"_education_session",lambda _id:session)
    with TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",50100)) as client:
        response=client.post("/api/robot/education/configure",json={
            "robot_id":"web","all_grades":True,"kb_enabled":True,"rag_enabled":True,"ollama_enabled":False})
        assert response.status_code==200,response.text
        reply=client.post("/api/robot/education/chat",json={"robot_id":"web","question":Q,"speak":False})
        assert reply.status_code==200,reply.text
        result=reply.json()
        assert result["route"]=="source_bound_grammar_explanation",result
        check_reply(result["answer_text"])
        speech=result.get("spoken_text") or result.get("speech_text") or ""
        print("SPOKEN",speech)
        if not speech:
            from src.robot.chat_presentation import speech_projection
            _,speech,_=speech_projection(result,Q)
            print("PROJECTION",speech)
        assert speech and "Mia said" in speech and "blank" in speech.lower()
        assert "had misplaced" not in speech.lower()
        assert "statement" in speech.lower() and "question" in speech.lower()
        second=client.post("/api/robot/education/chat",json={"robot_id":"web","question":"had misplaced","speak":False})
        assert second.status_code==200,second.text
        assert "correct" in second.json()["answer_text"].lower(),second.text


def test_legacy_chat_accepts_verified_cloze_without_ollama(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from src.web import db
    from src.web.app import app
    monkeypatch.setattr(db,"DEFAULT_DB_PATH",tmp_path/"reported-chat.sqlite")
    with TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",50100)) as client:
        body={"question":Q,"session_id":"reported-legacy-test-no-llm", "ollama_enabled":False,"tutor_chat_enabled":False}
        response=client.post("/api/chat",json=body)
        assert response.status_code==200,response.text
        check_reply(response.json()["answer_text"])
        body["question"]="had misplaced"
        reply=client.post("/api/chat",json=body)
        assert reply.status_code==200,reply.text
        assert "correct" in reply.json()["answer_text"].lower(),reply.text
