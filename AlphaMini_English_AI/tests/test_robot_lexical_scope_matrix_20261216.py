"""Robot Chat lexical consistency against the local textbook fixtures.

No live HTTP server, production SQLite, LLM generation, robot, mic, TTS, or
Fuseki writes. KB-enabled cases require the project's configured local Fuseki.
"""
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from src.kb.fuseki_client import FusekiClient
from src.robot import education_client
from src.web import db, routes_robot
from src.web.app import app
from src.web.chat_unit_scope import valid_composed_evidence


_MODES = [
    pytest.param(True, False, "kb_only", id="kb"),
    pytest.param(True, True, "kb_rag", id="hybrid"),
    pytest.param(False, True, "rag_only", id="rag"),
]


@pytest.fixture
def robot_api(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DEFAULT_DB_PATH", tmp_path / "lexical.sqlite")
    def no_update(*args, **kwargs):
        pytest.fail("Lexical QA attempted to update Fuseki")
    monkeypatch.setattr(FusekiClient, "update", no_update)
    session = education_client.Session(require_lesson_scope=True)
    monkeypatch.setattr(routes_robot.s,"start_runtime",lambda:None)
    with TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",51091)) as client, patch.object(
        routes_robot, "require_auth",
    ), patch.object(
        routes_robot.s, "_education_session", return_value=session,
    ), patch.object(
        routes_robot.s, "_education_busy", return_value=False,
    ):
        def core(path,body=None,timeout=90):
            result=client.post(path,json=body) if body is not None else client.get(path)
            assert result.is_success,result.text
            return result.json()
        monkeypatch.setattr(education_client,"request",core)
        yield client


def _set_scope(client, grade, unit, kb, rag):
    response = client.post("/api/robot/education/configure", json={
        "robot_id": "web", "grade_scope": grade, "unit_scope": unit,
        "kb_enabled": kb, "rag_enabled": rag, "ollama_enabled": False,
    })
    assert response.status_code == 200, response.text


def _ask(client, question):
    response = client.post("/api/robot/education/chat", json={
        "robot_id": "web", "question": question, "speak": False,
    })
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("kb,rag,mode", _MODES)
@pytest.mark.parametrize(
    "grade,unit,question,intent,meaning,ipa,book_page,wrong_ipa",
    [
        (4, 11, "Từ live nghĩa là gì và đọc thế nào?", "GET_WORD_ENTRY",
         "sống", "/lɪv/", 76, "/laɪv/"),
        (4, 11, "Phát âm từ live như thế nào?", "GET_WORD_PRONUNCIATION",
         "sống", "/lɪv/", 76, "/laɪv/"),
        (4, 11, "Từ live có nghĩa là gì?", "GET_WORD_MEANING",
         "sống", "/lɪv/", 76, "/laɪv/"),
        (4, 11, "Từ road có nghĩa là gì?", "GET_WORD_MEANING",
         "con đường", "/rəʊd/", 77, None),
        (1, 1, "Từ ball nghĩa là gì?", "GET_WORD_MEANING",
         "quả bóng", "/bɔːl/", 74, None),
        (1, 1, "Từ bike có nghĩa gì và đọc ra sao?", "GET_WORD_ENTRY",
         "xe đạp", "/baɪk/", 74, None),
    ],
)
def test_locked_lexical_fields_follow_same_book_wordlist(
    robot_api, kb, rag, mode, grade, unit, question, intent, meaning, ipa, book_page,
    wrong_ipa,
):
    _set_scope(robot_api, grade, unit, kb, rag)
    data = _ask(robot_api, question)
    assert data["error"] is None, data["answer_text"]
    assert data["source_mode"] == mode
    assert data["intent"] == intent
    assert data["tts_status"] == "not_requested"
    text = data["answer_text"]
    assert meaning in text and ipa in text and f"PDF {book_page}" in text
    if wrong_ipa:
        assert wrong_ipa not in text
    assert valid_composed_evidence(data["evidence"], text, grade=grade, unit=unit)


@pytest.mark.parametrize("kb,rag,mode", _MODES)
@pytest.mark.parametrize("question", [
    "Từ xyznotaword nghĩa là gì?",
    "Từ live có nghĩa gì ở Unit 10 lớp 4 tập 1?",
    "Từ live có nghĩa là gì ở Unit 11 lớp 4 tập 1?",
])
def test_locked_lexical_rejects_missing_word_and_conflicting_book(
    robot_api, kb, rag, mode, question,
):
    _set_scope(robot_api, 4, 11, kb, rag)
    data = _ask(robot_api, question)
    assert data["error"] in ("unit_scope_no_verified_result", "robot_scope_blocked", "unit_outside_requested_volume")
    assert not data["evidence"]
    assert not data["spoken_text"]
