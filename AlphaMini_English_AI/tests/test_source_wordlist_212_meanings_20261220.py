from __future__ import annotations

import hashlib
import json
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from src.question_answering import unit_wordlist_source_meanings_v1 as review
from src.question_answering.unit_wordlist_shared_source_v1 import source_bound_unit_candidates
from src.question_answering.unit_wordlist_p4_source_guard_v1 import learner_meaning
from src.rag.kb_adapter import KBDataReader
from src.robot.education_client import Session
from src.web.app import app
from src.web import db,routes_robot


@pytest.mark.parametrize("g,v,u,word,gloss",[
    (3,1,2,"old","tuổi"),
    (4,2,14,"wash the dishes","rửa"),
    (5,1,1,"city","thành phố"),
    (6,2,10,"washing machine","máy giặt"),
    (9,1,1,"pottery","đồ gốm"),
    (10,1,3,"judge","giám khảo"),
    (11,1,6,"complex","quần thể"),
    (12,1,3,"in the medium term","trong thời gian không xa"),
])
def test_reviewed_word_and_actual_evidence(g,v,u,word,gloss):
    reader=KBDataReader();book=reader.registered_source(g,v)
    src=reader.profiles_root/book.source_sha256/f"unit-{u:02d}.json"
    profile=json.loads(src.read_text("utf8"))
    matches=[x for x in source_bound_unit_candidates(profile,reader) if x["word"].casefold()==word]
    assert len(matches)==1
    item=matches[0]
    assert gloss in learner_meaning(item)[0]
    assert item["source"]["graph"]==profile["source_graph"]
    assert item.get("meaning_evidence_kind") in {"printed","context"}
    assert item["reviewed_lesson_context"]["block"]


@pytest.mark.parametrize("mode",["kb","rag","hybrid","robot"])
def test_chat_shows_missing_meaning_in_same_unit(mode,monkeypatch,tmp_path):
    monkeypatch.setattr(db,"DEFAULT_DB_PATH",tmp_path/"scratch.sqlite")
    robot=Session(require_lesson_scope=True)
    monkeypatch.setattr(routes_robot.s,"start_runtime",lambda:None)
    monkeypatch.setattr(routes_robot.s,"_auth_required",lambda:False)
    monkeypatch.setattr(routes_robot.s,"_education_busy",lambda rid:False)
    monkeypatch.setattr(routes_robot.s,"_education_session",lambda rid:robot)
    def fail(*args,**kwargs): pytest.fail("Hardware not allowed")
    monkeypatch.setattr(routes_robot,"_perform_education_tts",fail)
    with TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",50100)) as c:
        if mode=="robot":
            path="/api/robot/education/chat"
            params=dict(robot_id="web",speak=False)
            response=c.post(path,json=dict(question="Lớp 5 Unit 1",**params))
            assert response.status_code==200 and response.json()["grade_scope"]==5
        else:
            path="/api/chat"
            params=dict(grade_scope=5,unit_scope=1,session_id=uuid4().hex,
                        kb_enabled=mode!="rag",rag_enabled=mode!="kb",ollama_enabled=False)
        rr=c.post(path,json=dict(question="Liệt kê các từ vựng trong Unit 1",**params))
        assert rr.status_code==200,rr.text
        data=rr.json()
        ans=data.get("display_text") or data["answer_text"]
        assert "city" in ans and "thành phố" in ans and not data["error"], ans
        single=c.post(path,json=dict(question="Từ city ở Unit 1 lớp 5 có nghĩa là gì?",**params))
        assert single.status_code==200,single.text
        out=single.json()
        assert "thành phố" in (out.get("display_text") or out["answer_text"]),out


def test_tampered_image_does_not_change_learner_data(monkeypatch,tmp_path):
    reader=KBDataReader()
    book=reader.registered_source(5,1)
    sha=book.source_sha256
    profile=json.loads((reader.profiles_root/sha/"unit-01.json").read_text("utf8"))
    live=source_bound_unit_candidates(profile,reader)
    original=next(x for x in live if x["word"].casefold()=="city")
    raw={**original,"meaning_vi":"","display_meaning_origin":"unavailable"}
    stored=json.loads((review.DIR/sha/"unit-01.json").read_text("utf8"))
    stored["entries"]=[x for x in stored["entries"] if x["word"]=="city"]
    folder=tmp_path/sha;folder.mkdir()
    (folder/"unit-01.json").write_text(json.dumps(stored),"utf8")
    (folder/stored["entries"][0]["image"]).write_bytes(b"not the verified image")
    monkeypatch.setattr(review,"DIR",tmp_path)
    assert review.apply_source_meaning_review(profile,[raw],reader)==[raw]
