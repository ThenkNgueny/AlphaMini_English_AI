"""The TWO different web QA routes must BOTH present every Unit word's Vietnamese meaning."""
import re
import sqlite3
import uuid

import pytest
from fastapi.testclient import TestClient
from src.web.app import app
from src.web import db

MEANINGS={
    "badminton":"cầu lông",
    "basketball":"bóng rổ",
    "break time":"giờ ra chơi, giờ giải lao",
    "chat":"nói chuyện",
    "chess":"cờ",
    "football":"bóng đá",
    "play":"chơi",
    "table tennis":"bóng bàn",
    "volleyball":"bóng chuyền",
    "word puzzles":"trò chơi ô chữ",
}

@pytest.mark.parametrize("question,expected_intent",[
    ("Unit 10 lớp 3 tập 1 học những gì?","overview"),
    ("Cho từ vựng của Unit 10 lớp 3 tập 1","GET_VOCAB"),
])
@pytest.mark.parametrize("mode",["kb","rag","hybrid"])
def test_unit10_vietnamese_gloss_in_all_web_modes(question,expected_intent,mode):
    kb,rag={"kb":(True,False),"rag":(False,True),
            "hybrid":(True,True)}[mode]
    session="qa_unit10_gloss_"+uuid.uuid4().hex
    try:
        with TestClient(app) as client:
            response=client.post("/api/chat",json={
                "question":question,"session_id":session,
                "kb_enabled":kb,"rag_enabled":rag,
                "ollama_enabled":False,"use_qwen3":False,
            })
            assert response.status_code==200,response.text[:250]
            result=response.json()
            assert result["error"] is None,result
            if expected_intent=="GET_VOCAB":
                assert result["intent"]=="GET_VOCAB"
            else:
                assert result["intent"] in ("GET_UNIT_INFO","unit_overview")
            text=result["answer_text"]
            for word,meaning in MEANINGS.items():
                line=next((s for s in text.splitlines()
                           if "**"+word+"**" in s),None)
                assert line is not None,(mode,word,text[:1200])
                assert meaning in line,(mode,word,line)
            assert len(result["evidence"])>0
            assert "Nghĩa: OCR chưa đối chiếu" not in text
    finally:
        with sqlite3.connect(db.DEFAULT_DB_PATH,timeout=30) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("DELETE FROM chat_session WHERE id=?",(session,))
            connection.commit()


def test_grade_scope_treats_unit_wordlist_as_same_source():
    from src.question_answering.source_scoped_learning_v1 import parse_learning
    req=parse_learning("Cho từ vựng của Unit 10 lớp 3 tập 1")
    assert req and req.grade==3 and req.volume==1 and req.unit==10
    assert req.kind=="vocab" and req.meaning is True
