"""Conversation focus is source-scoped; Robot tests use only web simulation."""
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from src.kb.fuseki_client import FusekiClient
from src.robot import education_client
from src.web import db, routes_robot
from src.web.app import app


@pytest.fixture(params=["nlp", "robot"])
def chat(request, tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DEFAULT_DB_PATH", tmp_path / "context.sqlite")
    monkeypatch.setattr(routes_robot.s, "start_runtime", lambda *a, **k: None)
    monkeypatch.setattr(routes_robot.s, "_auth_required", lambda *a, **k: False)
    monkeypatch.setattr(routes_robot.s, "_education_busy", lambda *a, **k: False)
    book = education_client.Session(require_lesson_scope=True)
    monkeypatch.setattr(routes_robot.s, "_education_session", lambda *a, **k: book)

    def forbidden(*args, **kwargs):
        pytest.fail("Simulation must not speak or publish")
    monkeypatch.setattr(routes_robot, "_perform_education_tts", forbidden)
    monkeypatch.setattr(FusekiClient, "update", forbidden)
    monkeypatch.setattr(FusekiClient, "upload_turtle", forbidden)
    opts = {"grade_scope": 1, "unit_scope": 1, "kb_enabled": True,
            "rag_enabled": True, "ollama_enabled": False}
    sid = uuid4().hex

    with TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50100)) as c:
        def ask(question, *, unit=1, grade=1, reset=False, kb=True, rag=True):
            scope = dict(opts, unit_scope=unit, grade_scope=grade, kb_enabled=kb, rag_enabled=rag)
            nonlocal sid
            if reset:
                sid = uuid4().hex
                if request.param == "robot":
                    r = c.post("/api/robot/education/reset", json={"robot_id":"web"})
                    assert r.status_code == 200, r.text
            if request.param == "robot":
                r = c.post("/api/robot/education/configure", json={"robot_id":"web", **scope})
                assert r.status_code == 200, r.text
                return c.post("/api/robot/education/chat", json={
                    "robot_id":"web", "question":question, "speak":False})
            return c.post("/api/chat", json={
                "session_id":sid, "question":question, "use_qwen3":False, **scope})
        yield ask


def sourced(response, word, value, *, unit=1, grade=1):
    assert response.status_code == 200, response.text
    result = response.json()
    assert value in result["answer_text"], result["answer_text"]
    proofs = [e.get("raw") or {} for e in (result.get("evidence") or [])]
    assert any(
        r.get("word", "").lower() == word and
        str(r.get("unit_number", r.get("unit"))) == str(unit) and
        str(r.get("grade")) == str(grade) and
        (r.get("graph") or r.get("source_graph"))
        for r in proofs
    ), proofs
    return result


def clarify(response):
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["intent"] == "CLARIFICATION_NEEDED", result
    assert not result.get("error") and not result.get("rows"), result
    assert not result.get("evidence"), result
    if "spoken_text" in result and result.get("route") in {
            "verified_followup_scope_clarification","deictic_without_verified_word",
            "learning_grade_conflict","learning_scope_prompt"}:
        # New voice contract: speak only this exact evidence-free clarification;
        # never retrieve or speak an old headword across the scope boundary.
        assert result["spoken_text"] == " ".join(result["display_text"].split())
        assert result["spoken_telemetry"]["speech_policy"] == "learner_notice"
        assert result["spoken_telemetry"]["source_count"] == 0
    else:
        assert not result.get("spoken_text"), result
    return result


def test_followups_use_last_verified_word_not_the_previous_independent_word(chat):
    sourced(chat("Từ bike nghĩa là gì?"), "bike", "xe đạp")
    sourced(chat("Phiên âm của nó là gì?"), "bike", "/baɪk/")
    sourced(chat("Từ ball nghĩa là gì?"), "ball", "quả bóng")
    sourced(chat("Đọc từ ấy như thế nào?"), "ball", "/bɔːl/")
    sourced(chat("Nó có nghĩa gì?"), "ball", "quả bóng")


def test_switching_unit_discards_referent_even_with_same_grade(chat):
    sourced(chat("Từ bike nghĩa là gì?"), "bike", "xe đạp")
    clarify(chat("Nó có nghĩa gì?", unit=2))
    clarify(chat("Phiên âm của nó là gì?", unit=1))


def test_switching_grade_discards_referent(chat):
    sourced(chat("Từ bike nghĩa là gì?"), "bike", "xe đạp")
    clarify(chat("Nó có nghĩa gì?", grade=3))


def test_new_conversation_cannot_use_previous_referent(chat):
    sourced(chat("Từ bike nghĩa là gì?"), "bike", "xe đạp")
    clarify(chat("Nó có nghĩa gì?", reset=True))


def test_vocabulary_list_requires_selection_but_ordinal_establishes_focus(chat):
    r = chat("Lấy từ vựng Unit 1 lớp 1")
    assert r.status_code == 200 and r.json()["evidence"], r.text
    clarify(chat("Nó có nghĩa gì?"))
    sourced(chat("Từ thứ 2 là gì?"), "bike", "xe đạp")
    sourced(chat("Phiên âm của nó là gì?"), "bike", "/baɪk/")


def test_replay_can_reuse_current_unit_but_not_other_unit(chat):
    answer=sourced(chat("Từ bike nghĩa là gì?"), "bike", "xe đạp")
    same=sourced(chat("Nhắc lại câu trả lời vừa rồi"), "bike", "xe đạp")
    assert same["evidence"] == answer["evidence"]
    clarify(chat("Nhắc lại câu trả lời vừa rồi", unit=2))

def test_changed_retrieval_mode_cannot_reuse_previous_referent(chat):
    sourced(chat("T\u1eeb bike ngh\u0129a l\u00e0 g\u00ec?"), "bike", "xe \u0111\u1ea1p")
    clarify(chat("N\u00f3 c\u00f3 ngh\u0129a g\u00ec?", rag=False))
    clarify(chat("Phi\u00ean \u00e2m c\u1ee7a n\u00f3 l\u00e0 g\u00ec?"))


def test_usage_followup_keeps_grounded_headword(chat):
    sourced(chat("T\u1eeb bike ngh\u0129a l\u00e0 g\u00ec?"), "bike", "xe \u0111\u1ea1p")
    response = chat("T\u1eeb \u1ea5y d\u00f9ng nh\u01b0 th\u1ebf n\u00e0o?")
    sourced(response, "bike", "bike")
    assert not response.json().get("error")
