"""P1 practical UI→configure→Chat→speech preview contract.

The actual FastAPI endpoints are executed against the real registered
curriculum and a disposable SQLite file. Core calls are dispatched through
the local in-process TestClient, not the user's production Chat database.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from fastapi.testclient import TestClient

from src.web.app import app
from src.web import db
from src.robot import education_client as education
from src.web import routes_robot


def test_real_api_scope_flow_and_saved_speech_preview():
    with TemporaryDirectory(prefix="robot_p1_ui_e2e_") as folder:
        with patch.object(db,"DEFAULT_DB_PATH",Path(folder)/"ui.sqlite"):
            with TestClient(app, base_url="http://127.0.0.1:8000",
                            client=("127.0.0.1", 50000)) as client:
                session=education.Session(require_lesson_scope=True)
                def local_core(path,body=None,timeout=60):
                    if path.startswith("/api/chat/history?"):
                        r=client.get(path)
                    elif path == "/api/chat":
                        r=client.post(path,json=body)
                    else:
                        raise AssertionError(path)
                    assert r.status_code==200,r.text
                    return r.json()

                with patch.object(routes_robot.s,"start_runtime"), \
                     patch.object(routes_robot.s,"_auth_required",return_value=False), \
                     patch.object(routes_robot.s,"_education_session",
                                  return_value=session), \
                     patch.object(routes_robot.s,"_education_busy",return_value=False), \
                     patch.object(education,"request",side_effect=local_core):
                    ui=client.get("/robot/chat")
                    assert ui.status_code==200
                    assert 'id="grade"' in ui.text
                    assert 'id="unit"' in ui.text
                    assert 'id="scopeNotice"' in ui.text
                    units=client.get("/api/robot/education/units?grade=4")
                    assert units.status_code==200
                    assert any(x["unit"]==1 and x["title"]=="My friends"
                               for x in units.json()["units"])
                    no_scope=client.post("/api/robot/education/chat",json={
                        "robot_id":"web","question":"lấy unit 1 lớp 4","speak":False,
                    })
                    assert no_scope.status_code == 200, no_scope.text
                    assert no_scope.json()["route"] == "learning_scope_prompt"
                    assert no_scope.json()["intent"] == "CLARIFICATION_NEEDED"
                    assert no_scope.json()["error"] is None
                    assert no_scope.json()["evidence"] == []
                    scope=client.post("/api/robot/education/configure",json={
                        "robot_id":"web","grade_scope":4,"unit_scope":1,
                        "kb_enabled":True,"rag_enabled":True,
                        "ollama_enabled":False,
                    })
                    assert scope.status_code==200,scope.text
                    assert scope.json()["scope"]["unit_scope"]==1
                    assert scope.json()["scope"]["rag_enabled"] is True
                    conversation_id=scope.json()["session_id"]
                    answer=client.post("/api/robot/education/chat",json={
                        "robot_id":"web","question":"lấy unit 1 lớp 4",
                        "speak":False,
                    })
                    assert answer.status_code==200,answer.text
                    data=answer.json()
                    assert data["intent"]=="GET_UNIT_INFO"
                    assert data["error"] is None
                    assert data["rag_enabled"] is True
                    assert len(data["evidence"])>0
                    assert tuple(x.strip().casefold() for x in data["spoken_text"].split(".") if x.strip()) == (
                        "america", "australia", "britain", "japan", "malaysia",
                        "singapore", "thailand", "viet nam",
                    )
                    assert "Mẫu câu:" not in data["spoken_text"]
                    assert "Where are you from?" not in data["spoken_text"]
                    assert len(data["spoken_text"])<=180
                    assert data["tts_status"]=="not_requested"

                    preview=client.post("/api/robot/education/preview-message",json={
                        "robot_id":"web","message_id":data["message_id"],
                    })
                    assert preview.status_code==200,preview.text
                    assert preview.json()["spoken_text"]==data["spoken_text"]
                    assert preview.json()["spoken_telemetry"]["spoken_sha256"] == (
                        data["spoken_telemetry"]["spoken_sha256"]
                    )
                    rejected=client.post("/api/robot/education/chat",json={
                        "robot_id":"web","question":"Unit 2 lớp 4 học gì?",
                        "speak":False,
                    })
                    assert rejected.status_code==200,rejected.text
                    assert rejected.json()["error"]=="robot_scope_blocked"
                    assert rejected.json()["evidence"]==[]
                    history=client.get("/api/robot/education/history?robot_id=web")
                    assert history.status_code==200,history.text
                    assert "Unit 2" not in history.json()["messages"][-1]["content"]

                    changed=client.post("/api/robot/education/configure",json={
                        "robot_id":"web","grade_scope":4,"unit_scope":2,
                        "kb_enabled":True,"rag_enabled":True,
                        "ollama_enabled":False,
                    })
                    assert changed.status_code==200
                    assert changed.json()["session_id"]!=conversation_id
                    assert changed.json()["scope"]["unit_scope"]==2
