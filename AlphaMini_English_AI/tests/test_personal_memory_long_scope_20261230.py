"""Personal recall extends scoped persisted facts, not the LLM prompt."""
from uuid import uuid4
from fastapi.testclient import TestClient
from src.web import db,routes_robot
from src.web.app import app
import pytest

@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setattr(db,"DEFAULT_DB_PATH",tmp_path/"long_context.sqlite")
    monkeypatch.setattr(routes_robot.s,"start_runtime",lambda:None)
    with TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",51123)) as c:
        yield c

def pair(sid,user,scope=None,mode="kb_rag"):
    db.append_chat_message(sid,role="user",content=user)
    db.append_chat_message(sid,role="assistant",content="Let's practise one more question.",meta={"intent":"TUTOR_CONVERSATION","route":"local_tutor_conversation","source_mode":mode,"grade_scope":scope,"unit_scope":None,"coverage":{"tutor_mode":"practice"}})

def ask(c,sid,q="What is my name, where do I live, and what do I like?",scope=None):
    return c.post("/api/chat",json={"question":q,"session_id":sid,"grade_scope":scope,"kb_enabled":True,"rag_enabled":True,"ollama_enabled":False,"tutor_chat_enabled":True}).json()

@pytest.mark.parametrize("n",[1,16,32,64,65,128,256,257])
def test_explicit_recall_longer_persisted_window(client,n):
    sid=uuid4().hex
    pair(sid,"My name is Linh. I live in Can Tho and I like playing chess.")
    for i in range(1,max(1,n-1)):
        pair(sid,f"Please give me a sentence about English practice number {i}.")
    if n>1:pair(sid,"Actually, I prefer swimming.")
    res=ask(client,sid)
    a=res["answer_text"].casefold()
    assert res["route"]=="local_tutor_conversation"
    if n<=256:
        assert "linh" in a and "can tho" in a
    else:
        assert "linh" not in a and "can tho" not in a and "haven't told" in a
    assert ("chess" in a) if n==1 else ("swimming" in a and "chess" not in a)
    assert len(db.list_recent_chat_messages(sid,limit=1000))<=128
    assert len(db.list_personal_recall_messages(sid))<=512

def test_long_recall_does_not_resurrect_across_scope_or_sessions(client):
    sid=uuid4().hex
    pair(sid,"My name is Linh. I live in Can Tho.",scope=4)
    pair(sid,"Let's learn English.",scope=5)
    for i in range(20):pair(sid,"Please give another practice sentence.",scope=5)
    assert "linh" not in ask(client,sid,scope=5)["answer_text"].casefold()
    assert "linh" not in ask(client,uuid4().hex)["answer_text"].casefold()


@pytest.mark.parametrize("n",[1,64,65,128,256,257])
def test_natural_indirect_personal_recall_does_not_guess(client,n):
    sid=uuid4().hex
    pair(sid,"My name is Linh. I live in Can Tho and I like playing chess.")
    for i in range(1,max(1,n-1)):
        pair(sid,f"Please give me a sentence about English practice number {i}.")
    if n>1:pair(sid,"Actually, I prefer swimming.")
    res=ask(client,sid,"Please tell me my name, the city where I live, and what activity I like now.")
    ans=res["answer_text"].casefold()
    assert res["route"]=="local_tutor_conversation"
    assert "alphamini" not in ans and "london" not in ans
    if n<=256:
        assert "linh" in ans and "can tho" in ans
    else:
        assert "linh" not in ans and "can tho" not in ans and "haven't told" in ans
    assert ("chess" in ans) if n==1 else ("swimming" in ans and "chess" not in ans)
