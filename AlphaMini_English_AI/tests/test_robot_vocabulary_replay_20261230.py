from uuid import uuid4
import threading
from types import SimpleNamespace
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from src.web.app import app
from src.web import routes_robot as api
from src.robot import education_client
from src.robot.vocabulary_replay import replay_words
from src.robot.local_bilingual_tts import speech_plan

@pytest.mark.parametrize("mode",["kb","rag","hybrid"])
def test_full_unit_word_click(mode,monkeypatch):
    client=TestClient(app)
    e=education_client.Session(require_lesson_scope=True)
    monkeypatch.setattr(api.s,"_education_session",lambda _:e)
    monkeypatch.setattr(api.s,"_education_busy",lambda _:False)
    monkeypatch.setattr(api,"require_education_access",lambda *_:None)
    monkeypatch.setattr(api.s,"_slot_for_robot",lambda _:{"base_url":"http://worker"})
    def core(path,body=None,timeout=90):
        r=client.post(path,json=body) if body is not None else client.get(path)
        r.raise_for_status()
        return r.json()
    monkeypatch.setattr(education_client,"request",core)
    core("/api/robot/education/configure",dict(robot_id="web",grade_scope=8,unit_scope=2,kb_enabled=mode!="rag",rag_enabled=mode!="kb",ollama_enabled=False))
    result=core("/api/robot/education/chat",dict(robot_id="web",question="Trình bày toàn bộ nội dung Unit 2 lớp 8: chủ đề, từ vựng, ngữ pháp, mẫu câu, phát âm, nội dung từng phần, bài tập văn bản và đáp án. Không lấy bài nghe.",speak=False))
    hist=core("/api/robot/education/history?robot_id=web")
    m=next(m for m in reversed(hist["messages"]) if m["role"]=="assistant")
    print(mode, m.get("vocabulary_replay_words"),flush=True)
    assert {"herd","hospitable","lighthouse","paddy field","well-trained"}.issubset(m["vocabulary_replay_words"])
    assert "meta" not in m
    assert "**combine harvester** (cụm danh từ)" in m["content"]
    assert "**hospitable** (tính từ)" in m["content"]
    assert "từ loại chưa đọc rõ từ nguồn" not in m["content"]
    base=dict(robot_id="web",session_id=hist["session_id"],message_id=m["id"])
    for word in ("herd","paddy field","well-trained"):
        preview=core("/api/robot/education/preview-word",{**base,"word":word})
        assert preview["spoken_text"]==word
        assert speech_plan(word,preview["spoken_telemetry"])==[{"text":word,"language":"en"}]
    for word in ("động từ","/hɜːd/","not in the book"):
        assert client.post("/api/robot/education/preview-word",json={**base,"word":word}).status_code==404
    assert client.post("/api/robot/education/preview-word",json={**base,"session_id":"old","word":"herd"}).status_code==409
    called=[]
    monkeypatch.setattr(api.s,"_education_id",lambda rid:rid)
    monkeypatch.setattr(api,"_perform_verified_tts",lambda rid,slot,word,telemetry:called.append((rid,word,speech_plan(word,telemetry))) or {"tts_status":"sdk_ack_confirmed","tts_error":None})
    robot=core("/api/robot/education/speak-word",{**base,"robot_id":"test-robot","word":"paddy field"})
    assert robot["spoken_text"]=="paddy field"
    assert called==[("test-robot","paddy field",[{"text":"paddy field","language":"en"}])]
    assert core("/api/robot/education/history?robot_id=web")==hist

def test_unproved_word_rejected():
    assert replay_words({"evidence":[{"raw":{"kind":"vocabulary","word":"herd"}}]},"herd")==[]
