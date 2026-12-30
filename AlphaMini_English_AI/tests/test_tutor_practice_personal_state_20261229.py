"""Teacher/name distinction, topic language and one-exercise state regression."""
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from src.web import chat_tutor_conversation_v1 as tutor, chat_practice_state_v1 as drill, db, routes_robot
from src.web.app import app
from src.kb.fuseki_client import FusekiClient
from src.robot import education_client as edu

def users(*messages):
    return [{"role":"user","content":s} for s in messages]

def test_subject_scoped_recall_never_guesses_teacher_and_partial_fields():
    recent=users("Hello! My name is Peter. I live in Bien Hoa. I like chess.")
    assert tutor.recall_facts("Do you remember my teacher's name?",recent)=={}
    with patch("src.llm.manager.generate_local_json",side_effect=AssertionError("Do not ask model to guess")):
        answer,meta=tutor.reply("social","Do you remember my teacher's name?",recent,enabled=True)
    assert "haven't told" in answer and "teacher" in answer and "AlphaMini" not in answer
    assert meta["status"]=="memory_not_available"
    response,_=tutor.recall_response("What city do I live in and what do I like?",recent)
    assert "Bien Hoa" in response and "chess" in response
    recent+=users("My teacher's name is Ms. Hoa. My sister likes football.")
    assert tutor.recall_facts("Do you remember my teacher's name?",recent)=={"teacher_name":"Ms. Hoa"}
    response,_=tutor.recall_response("What is my name and what is my teacher's name?",recent)
    assert "Peter" in response and "Hoa" in response
    assert tutor.recall_facts("What about my sister?",recent)=={"sister_preference":"football"}
    assert tutor.recall_facts("Bạn có nhớ tên giáo viên của mình không?",users("Tên giáo viên của mình là cô Hoa."))=={"teacher_name":"cô Hoa"}
    assert tutor.recall_facts("Do you remember my teacher's name?",recent+users("Actually my teacher's name is not Ms. Hoa."))=={}

def test_language_modifier_does_not_change_topic_and_non_latin_rejected():
    prompts=[]
    def model(name,messages,schema,**kw):
        prompts.append(messages[-1]["content"])
        return {"reply_en":"What is your favourite subject at school?"}
    with patch("src.llm.manager.generate_local_json",side_effect=model):
        text,meta=tutor.reply_activity("practice","Can you ask me a question about my favourite subject in English?",[],enabled=True)
    assert "favourite subject" in text.lower()
    assert "not necessarily English" in prompts[0]
    assert tutor._clean("Xin chào呢？",limit=300)==""

@pytest.fixture
def api(tmp_path,monkeypatch):
    monkeypatch.setattr(db,"DEFAULT_DB_PATH",tmp_path/"practice.sqlite")
    monkeypatch.setattr(routes_robot.s,"start_runtime",lambda:None)
    monkeypatch.setattr(routes_robot.s,"_auth_required",lambda:False)
    monkeypatch.setattr(routes_robot.s,"_education_busy",lambda *a:False)
    monkeypatch.setattr(routes_robot,"_perform_education_tts",lambda *a:pytest.fail("No robot"))
    monkeypatch.setattr(FusekiClient,"update",lambda *a,**kw:pytest.fail("No Fuseki writes"))
    monkeypatch.setattr(FusekiClient,"upload_turtle",lambda *a,**kw:pytest.fail("No Fuseki writes"))
    with TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",50100)) as c:
        def target(kind,grade=None,unit=None):
            sid=uuid4().hex
            if kind=="robot":
                s=edu.Session(require_lesson_scope=True)
                monkeypatch.setattr(routes_robot.s,"_education_session",lambda *a:s)
                def request(path,body=None,timeout=60):
                    r=c.post(path,json=body) if body is not None else c.get(path)
                    assert r.is_success,r.text
                    return r.json()
                monkeypatch.setattr(edu,"request",request)
                r=c.post("/api/robot/education/configure",json={"robot_id":"web","all_grades":grade is None,"grade_scope":grade,"unit_scope":unit,"kb_enabled":True,"rag_enabled":True,"ollama_enabled":False,"tutor_chat_enabled":True})
                assert r.is_success,r.text
                sid=r.json().get("session_id")
            def ask(q):
                if kind=="robot":
                    r=c.post("/api/robot/education/chat",json={"robot_id":"web","question":q,"speak":False})
                else:
                    r=c.post("/api/chat",json={"session_id":sid,"question":q,"grade_scope":grade,"unit_scope":unit,"kb_enabled":True,"rag_enabled":True,"ollama_enabled":False,"tutor_chat_enabled":True})
                assert r.is_success,r.text
                return r.json()
            return ask,sid
        yield target

@pytest.mark.parametrize("target",["nlp","robot"])
def test_quiz_is_grounded_one_question_and_does_not_reveal_unasked_answer(api,target):
    ask,sid=api(target,8,2)
    d=ask("Giải thích so sánh hơn của trạng từ.")
    assert d["intent"]=="GET_GRAMMAR_EXPLANATION" and d["evidence"]
    d=ask("Now ask me one practice question, without giving the answer.")
    text=d.get("display_text") or d["answer_text"]
    assert "___" in text and "carefully" in text and "more carefully" not in text
    assert d["route"]=="local_tutor_conversation" and not d["evidence"]
    assert "key_sha256" not in str(d)
    if target=="robot":assert d.get("spoken_text")
    d=ask("careful")
    assert d["ollama_telemetry"]["status"]=="practice_retry"
    d=ask("Hint please")
    assert d["ollama_telemetry"]["status"]=="practice_hint" and "more carefully" not in d["answer_text"]
    d=ask("more carefully")
    assert d["ollama_telemetry"]["status"]=="practice_correct"
    assert "more carefully" in d["answer_text"]
    d=ask("Next question")
    assert d["ollama_telemetry"]["status"]=="practice_question"
    assert "___" in d["answer_text"] and "faster" not in d["answer_text"]
    d=ask("Stop quiz")
    assert d["ollama_telemetry"]["status"]=="practice_stopped"

def test_ungrounded_quiz_does_not_invent_score(api):
    ask,_=api("nlp")
    with patch("src.llm.manager.generate_local_json",return_value={"reply_en":"What do you enjoy doing after school?"}):
        d=ask("Quiz me.")
    assert "not an automatically graded" in d["answer_text"]
    d=ask("I like cycling.")
    assert d["ollama_telemetry"]["status"]=="practice_ungraded"

def test_recall_routes_pick_subject_not_latest_teacher_identity(api):
    ask,_=api("nlp")
    with patch("src.llm.manager.generate_local_json",return_value={"reply_en":"Nice to meet you, Peter!"}):
        d=ask("Hello! My name is Peter. I live in Bien Hoa. I like chess.")
    assert d["route"]=="local_tutor_conversation"
    d=ask("Do you remember my teacher's name?")
    assert d["ollama_telemetry"]["status"]=="memory_not_available"
    assert "AlphaMini" not in d["answer_text"]
    d=ask("What city do I live in and what do I like?")
    assert "Bien Hoa" in d["answer_text"] and "chess" in d["answer_text"]

@pytest.mark.parametrize("q",[
    "Please ask me about my favourite school subject in English.",
    "Can you ask me a question about my favourite subject in English?",
    "Ask me something about my favourite subject in English.",
    "Please pose me a question about my favourite school subject in English.",
])
def test_directed_questions_validate_and_retry(q):
    assert tutor.activity_request(q)=="practice"
    with patch("src.llm.manager.generate_local_json",side_effect=[
        {"reply_en":"Your favourite school subject is... let me know what it is!"},
        {"reply_en":"What is your favourite school subject?"}
    ]) as model:
        answer,meta=tutor.reply_activity("practice",q,[],enabled=True)
    assert model.call_count==2
    assert answer=="What is your favourite school subject?" and meta["status"]=="local_activity"

def test_directed_question_topic_fallback_without_special_subject_bank():
    q="Please ask me about my weekend plans in English."
    assert tutor.activity_request(q)=="practice"
    with patch("src.llm.manager.generate_local_json",return_value={"reply_en":"Your favourite food is pizza?"}) as model:
        answer,meta=tutor.reply_activity("practice",q,[],enabled=True)
    assert model.call_count==2
    assert answer=="Could you tell me about your weekend plans?"
    assert meta["status"]=="activity_exercise_fallback"
    assert tutor.activity_request("Please ask me about Unit 2 in English.") is None


@pytest.mark.parametrize("target",["nlp","robot"])
@pytest.mark.parametrize("request_q",[
    "Now ask me one practice question about comparative adverbs. Do not show the answer yet.",
    "Please ask me one practice question about comparative forms of adverbs without showing the answer.",
])
def test_named_verified_grammar_practice_takes_priority(api,target,request_q):
    ask,sid=api(target,8,2)
    d=ask("Explain the difference between comparative adjectives and comparative adverbs in Grade 8 Unit 2. Give three examples and cite source pages." if request_q.startswith("Now ") else "Explain comparative forms of adverbs.")
    assert d["evidence"],d
    d=ask(request_q)
    text=d.get("display_text") or d["answer_text"]
    assert "___" in text and "carefully" in text and "more carefully" not in text,d
    assert d["ollama_telemetry"]["status"]=="practice_question" and not d["evidence"]
    if target=="robot":assert d.get("spoken_text")
    d=ask("more carefully")
    assert d["ollama_telemetry"]["status"]=="practice_correct",d

def test_named_grammar_match_guard():
    topics=[t for t in drill.TOPICS if t[0] in {"comparative","comparative_adverbs"}]
    assert drill._named_source_topics(topics,"comparative adverbs do not show the answer yet")[0][0]=="comparative_adverbs"
    assert drill._named_source_topics(topics,"comparative forms of adverbs in english")[0][0]=="comparative_adverbs"
    assert not drill._named_source_topics(topics,"my favourite school subject in english")



@pytest.mark.parametrize("target",["nlp","robot"])
@pytest.mark.parametrize("previous_quiz",[False,True])
def test_new_explicit_spoken_practice_overrides_previous_quiz(api,target,previous_quiz):
    ask,_=api(target,8,2)
    if previous_quiz:
        assert ask("Explain comparative forms of adverbs.")["evidence"]
        assert ask("Quiz me.")["ollama_telemetry"]["status"]=="practice_question"
    q="Hi Mini! I'm feeling nervous about my English exam. Bạn giúp mình luyện giao tiếp nhé. Ask me one simple question in English and wait for my answer"
    with patch("src.llm.manager.generate_local_json",return_value={"reply_en":"What is your favorite part of the English exam?"}) as model:
        d=ask(q)
    assert d["answer_text"]=="What is your favorite part of the English exam?",d
    assert d["ollama_telemetry"]["status"]=="local_activity" and model.call_count==1
    if target=="robot": assert d["spoken_text"]=="What is your favorite part of the English exam?"
    with patch("src.llm.manager.generate_local_json",return_value={"reply_en":"That is great! What do you study on Mondays?"}):
        d=ask("I like maths.")
    assert d["ollama_telemetry"]["status"]=="local_activity",d
    assert "Mondays" in d["answer_text"],d


def test_english_practice_rejects_mixed_language_question():
    with patch("src.llm.manager.generate_local_json",side_effect=[{"reply_en":"What môn học do you like?"},{"reply_en":"What subject do you like?"}]) as model:
        text,meta=tutor.reply_activity("practice","Ask me one question in English.",[],enabled=True)
    assert text=="What subject do you like?" and model.call_count==2
