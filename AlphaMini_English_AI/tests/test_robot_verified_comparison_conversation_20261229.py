"""Robot conversational readout is source-bound and never guesses from unsourced text."""
from __future__ import annotations

from hashlib import sha256
from fastapi.testclient import TestClient

from src.robot.chat_presentation import speech_projection
from src.robot.education_client import Session
from src.robot.vietnamese_reply import verified_unit_comparison_speech
from src.web import db, routes_robot
from src.web.routes_robot import _speech_proof
from src.web.app import app


def source_row(grade, volume, unit, title, page, graph=None):
    return {
        "kind": "source_unit_catalogue",
        "grade": str(grade), "volume": str(volume), "unit_number": str(unit),
        "unit_title": title, "page": str(page),
        "graph": graph or "urn:alphamini:kb-v3:source:" + "a" * 64,
    }


def verified_result():
    rows = [source_row(4, 1, 7, "Our timetables", 52),
            source_row(4, 1, 8, "My favourite subjects", 58)]
    answer = "### Unit 7 – Our timetables\n### Unit 8 – My favourite subjects"
    return {
        "intent": "COMPARE_UNITS", "error": None, "answer_text": answer,
        "evidence": [{"raw": row} for row in rows],
    }


def test_spoken_reply_is_source_bound_and_sdk_proof_valid():
    result = verified_result()
    displayed, spoken, telemetry = speech_projection(result, "So sánh Unit 7 và Unit 8 lớp 4")
    assert "Unit 7" in spoken and "Unit 8" in spoken
    assert "màn hình" in spoken and "?" not in spoken
    assert "mẫu câu" not in spoken  # headings alone do not prove other details
    assert "SPARQL" not in spoken
    assert telemetry["speech_policy"] == "source_bound_conversation"
    assert _speech_proof(spoken, telemetry) == sha256(spoken.encode()).hexdigest()


def test_mixed_grade_and_forged_source_rejected():
    result = verified_result()
    result["evidence"][1]["raw"]["grade"] = "5"
    _, spoken, telemetry = speech_projection(result)
    assert spoken == ""
    assert telemetry["method"] == "vi_vocabulary_only_display"
    result = verified_result()
    result["evidence"][1]["raw"]["graph"] = "urn:alphamini:kb-v3:source:" + "b" * 64
    assert verified_unit_comparison_speech(result, result["answer_text"]) is None
    result = verified_result()
    result["error"] = "missing_source"
    assert verified_unit_comparison_speech(result, result["answer_text"]) is None


def test_education_robot_web_simulated_chat_can_speak_comparison_preview(tmp_path, monkeypatch):
    session = Session(require_lesson_scope=True)
    session.configure({"grade_scope": 4, "ollama_enabled": False})
    monkeypatch.setattr(db, "DEFAULT_DB_PATH", tmp_path / "chat.sqlite")
    monkeypatch.setattr(routes_robot.s, "start_runtime", lambda: None)
    monkeypatch.setattr(routes_robot.s, "_education_session", lambda _: session)
    with TestClient(app, base_url="http://127.0.0.1:8000",
                    client=("127.0.0.1", 50101)) as c:
        r = c.post("/api/robot/education/chat", json={
            "robot_id": "web", "question": "So sánh Unit 7 và Unit 8 lớp 4 tập 1",
            "speak": False,
        })
    assert r.status_code == 200, r.text
    result = r.json()
    assert result.get("error") is None
    assert "Unit 7" in result.get("spoken_text", "")
    assert "Unit 8" in result.get("spoken_text", "")
    assert result["spoken_telemetry"]["method"] == "vi_source_unit_comparison_conversation"
    speech=result["spoken_text"]
    assert "Điểm giống nhau" in speech and "Điểm khác nhau" in speech
    assert "thời khóa biểu" in speech.lower() and "môn học yêu thích" in speech.lower()
    assert "?" in speech and "PDF" not in speech and "IPA" not in speech
    segments=result["spoken_telemetry"]["speech_segments"]
    assert {s["language"] for s in segments}=={"vi","en"}
    assert " ".join(s["text"] for s in segments)==speech
    assert result["tts_status"] == "not_requested"

def test_comparison_cannot_speak_invented_detail_or_mismatched_pattern():
    result=verified_result()
    result["evidence"][0]["raw"]["comparison_readout"]={
         "schema":"unit-comparison-readout-v1","topic":"invented hidden text",
         "summary":"invented hidden sentence",
         "pattern":{"text":"Is this fake?","evidence":[{"graph":"urn:alphamini:kb-v3:source:"+"b"*64,"page":52,"block":"d"+"b"*24+"-p0052-b0001"}]},
         "common_words":[],"phonics_words":[]}
    result["answer_text"]+="\nIs this fake?"
    _,spoken,telemetry=speech_projection(result)
    assert "fake" not in spoken and "invented" not in spoken
    assert _speech_proof(spoken,telemetry)==sha256(spoken.encode()).hexdigest()
