"""Robot chat: teacher may explicitly select ALL grades or exactly one grade.

The previous missing-grade/default case must still be blocked. Explicit
"all_grades=true" is a conscious choice, not an implicit free pass.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from src.robot.education_client import (
    Session, EducationError, normalize_scope
)
from src.robot.learning_scope import scope_name
from src.robot import education_client as education
from src.web import db, routes_robot
from src.web.app import app


def test_all_grade_scope_is_explicit_and_mutually_exclusive():
    initial = normalize_scope({})
    assert initial["grade_scope"] is None
    assert initial["all_grades"] is False
    assert not Session(require_lesson_scope=True).lesson_ready()

    all_scope = normalize_scope({
        "all_grades": True, "kb_enabled": True,
        "rag_enabled": True, "ollama_enabled": False,
    })
    assert all_scope["all_grades"] is True
    assert all_scope["grade_scope"] is None
    assert all_scope["unit_scope"] is None
    assert scope_name(all_scope) == "tất cả các lớp (1–12)"

    for invalid in (
        {"all_grades": "true"},
        {"all_grades": 1},
        {"all_grades": True, "grade_scope": 4},
        {"all_grades": True, "unit_scope": 1},
        {"all_grades": True, "library_source": "a" * 64},
    ):
        with pytest.raises(ValueError):
            normalize_scope(invalid)

    with pytest.raises(ValueError, match="Hãy chọn"):
        Session(require_lesson_scope=True).configure({})


def test_switch_all_to_single_grade_and_unit_resets_session():
    session = Session(require_lesson_scope=True)
    session.configure({"all_grades": True})
    assert session.lesson_ready()
    initial_sid = session.sid
    session.configure({"grade_scope": 4, "unit_scope": 1})
    assert session.sid != initial_sid
    assert session.lesson_ready()
    second_sid = session.sid

    session.configure({"all_grades": True})
    assert session.sid != second_sid
    assert session.lesson_ready()
    assert session.scope["unit_scope"] is None
    assert session.scope["grade_scope"] is None

    persisted_sid = session.sid
    session.configure({"all_grades": True})
    assert session.sid == persisted_sid



def test_all_grades_persists_across_robot_session_reload():
    with TemporaryDirectory(prefix="robot_all_grades_saved_") as folder:
        first=Session(identity="robot-test-id",state_root=folder,
                      require_lesson_scope=True)
        assert not first.lesson_ready()
        first.configure({
            "all_grades": True, "kb_enabled": True,
            "rag_enabled": True, "ollama_enabled": False,
        })
        stored_sid=first.sid
        restored=Session(identity="robot-test-id",state_root=folder,
                         require_lesson_scope=True)
        assert restored.lesson_ready()
        assert restored.sid==stored_sid
        assert restored.scope["all_grades"] is True
        assert restored.scope["grade_scope"] is None
        assert restored.scope["unit_scope"] is None


def test_request_reaches_core_without_unit_or_grade_filters_when_all_selected():
    session = Session(require_lesson_scope=True)
    session.configure({
        "all_grades": True,
        "kb_enabled": True, "rag_enabled": True, "ollama_enabled": False,
    })
    seen = {}

    def fake_core(path, body=None, **kwargs):
        seen["path"] = path
        seen["body"] = dict(body)
        return {
            "session_id": session.sid,
            "answer_text": "**Từ “book”**\n**Nghĩa tiếng Việt:** quyển sách\nNguồn: sách.",
            "intent": "GET_WORD_MEANING",
            "error": None,
            "evidence": [{"subject": "test-source"}],
        }

    with patch.object(education, "request", side_effect=fake_core):
        result = session.ask("book nghĩa là gì?")
    # Current robot audio contract reads only verified English headwords;
    # the Vietnamese gloss remains on the screen, never in speech payload.
    assert result["spoken_text"] == "book."
    assert "quyển sách" in result["display_text"]
    assert seen["path"] == "/api/chat"
    assert seen["body"]["grade_scope"] is None
    assert seen["body"]["unit_scope"] is None
    assert "all_grades" not in seen["body"]
    assert seen["body"]["rag_enabled"] is True


def test_api_all_grades_enables_chat_on_real_core_for_multiple_grades():
    with TemporaryDirectory(prefix="robot_all_grades_") as folder:
        with patch.object(db, "DEFAULT_DB_PATH", Path(folder) / "all.sqlite"):
            with TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",51042)) as client:
                session = Session(require_lesson_scope=True)

                def local_core(path, body=None, timeout=90):
                    if path == "/api/chat":
                        response = client.post(path, json=body)
                    elif path.startswith("/api/chat/history?"):
                        response = client.get(path)
                    else:
                        raise AssertionError(path)
                    assert response.status_code == 200, response.text
                    return response.json()

                with patch.object(routes_robot, "require_auth"), \
                     patch.object(routes_robot.s, "_education_session", return_value=session), \
                     patch.object(routes_robot.s, "_education_busy", return_value=False), \
                     patch.object(education, "request", side_effect=local_core):
                    not_configured = client.post(
                        "/api/robot/education/chat",
                        json={"robot_id": "web", "question": "lấy unit 1 lớp 4"},
                    )
                    # A learner without a selected scope sees a normal chat
                    # notice rather than a transport error. It must not expose
                    # unscoped textbook content before selection.
                    assert not_configured.status_code==200
                    unconfigured=not_configured.json()
                    assert not unconfigured.get("evidence"),unconfigured
                    assert unconfigured.get("answer_text"),unconfigured
                    applied = client.post(
                        "/api/robot/education/configure",
                        json={
                            "robot_id": "web",
                            "all_grades": True,
                            "grade_scope": None,
                            "unit_scope": None,
                            "kb_enabled": True,
                            "rag_enabled": True,
                            "ollama_enabled": False,
                        },
                    )
                    assert applied.status_code == 200, applied.text
                    scope = applied.json()["scope"]
                    assert scope["all_grades"] is True
                    assert scope["grade_scope"] is None
                    assert scope["unit_scope"] is None
                    initial_sid = applied.json()["session_id"]
                    for question in ("lấy unit 1 lớp 4", "lấy unit 1 lớp 12"):
                        reply = client.post(
                            "/api/robot/education/chat",
                            json={
                                "robot_id": "web",
                                "question": question,
                                "speak": False,
                            },
                        )
                        assert reply.status_code == 200, reply.text
                        result = reply.json()
                        assert result.get("error") is None, result["answer_text"]
                        assert result.get("evidence"), question
                        assert result.get("spoken_text"), question
                    scoped = client.post(
                        "/api/robot/education/configure",
                        json={"robot_id": "web", "grade_scope": 4, "unit_scope": 1,
                              "kb_enabled": True, "rag_enabled": True, "ollama_enabled": False},
                    )
                    assert scoped.status_code == 200, scoped.text
                    assert scoped.json()["session_id"] != initial_sid
                    assert scoped.json()["scope"]["all_grades"] is False
                    blocked = client.post(
                        "/api/robot/education/chat",
                        json={"robot_id": "web", "question": "Unit 2 lớp 4 học gì?"},
                    )
                    assert blocked.status_code == 200
                    assert blocked.json()["error"] == "robot_scope_blocked"
