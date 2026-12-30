from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from src.robot.education_client import Session
from src.web import db, routes_robot as robot
from src.web.app import app

PREFIX = "/api/robot/education/"


@pytest.mark.parametrize("kb,rag,mode", [
    (False, True, "rag_only"),
    (True, False, "kb_only"),
    (True, True, "kb_rag"),
])
@pytest.mark.parametrize("grade,unit,volume,headword", [
    (4, 11, 2, "road"),
    (6, 1, 1, "favourite"),
])
def test_robot_simulator_reads_exact_unit_vocabulary_and_replays(
    kb, rag, mode, grade, unit, volume, headword, tmp_path, monkeypatch
):
    session = Session("web", state_root=tmp_path / "sessions", require_lesson_scope=True)
    with (
        patch.object(db, "DEFAULT_DB_PATH", tmp_path / "qa.sqlite"),
        patch.object(robot, "require_auth"),
        patch.object(robot.s, "_education_id", return_value="web"),
        patch.object(robot.s, "_education_busy", return_value=False),
        patch.object(robot.s, "_education_session", return_value=session),
        patch.object(robot, "_perform_education_tts") as tts,
        patch.object(robot.s,"start_runtime"),
        TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",51092)) as client,
    ):
        from src.robot import education_client as edu
        def core(path,body=None,timeout=90):
            result=client.post(path,json=body) if body is not None else client.get(path)
            assert result.is_success,result.text
            return result.json()
        monkeypatch.setattr(edu,"request",core)
        def post(path, **body):
            return client.post(PREFIX + path, json={"robot_id": "web", **body})

        assert post("configure", grade_scope=grade, unit_scope=unit,
                    kb_enabled=kb, rag_enabled=rag, ollama_enabled=False).status_code == 200
        answer = post("chat", question=f"Từ vựng Unit {unit} lớp {grade} tập {volume}",
                      speak=False)
        assert answer.status_code == 200, answer.text
        data = answer.json()
        assert data["error"] is None, data
        assert data["intent"] == "GET_VOCAB"
        assert data["source_mode"] == mode
        proofs = [proof["raw"] for proof in data["evidence"]
                  if proof["predicate"] == "vocabulary"]
        assert len(proofs) >= 2
        words = [proof["word"] for proof in proofs]
        assert headword in words, words
        assert len(set(words)) == len(words)
        assert all(proof["source_type"] == "exact_unit_learning_block"
                   and proof["block"] in proof["source_blocks"]
                   and int(proof["unit_number"]) == unit
                   and int(proof["grade"]) == grade
                   and int(proof["volume"]) == volume for proof in proofs)
        if not kb:
            assert data["kb_telemetry"]["called"] is False
            assert all(proof["source"] == "rag_kb_source" for proof in proofs)
            if grade == 4:  # Several printed headwords share one cited block.
                assert len({proof["block"] for proof in proofs}) < len(proofs)
        assert data["spoken_text"] == ". ".join(words) + "."
        assert data["spoken_telemetry"]["language"] == "en"
        assert data["tts_status"] == "not_requested"
        history = client.get(PREFIX + "history", params={"robot_id": "web"}).json()
        saved = next(item for item in history["messages"] if item["role"] == "assistant")
        assert saved["speech_available"] is True
        replay = post("preview-message", message_id=saved["id"]).json()
        assert replay["delivery"] == "browser_simulation_only"
        assert replay["tts_status"] == "preview_only"
        assert replay["spoken_text"] == data["spoken_text"]
        mismatch = post("chat", question=f"Unit {unit+1} lớp {grade} học gì?", speak=False).json()
        assert mismatch["error"] == "robot_scope_blocked"
        assert mismatch["spoken_text"] == "" and not mismatch["evidence"]
        assert post("reset").status_code == 200
        assert post("preview-message", message_id=saved["id"]).status_code == 404
        tts.assert_not_called()


def test_generic_rag_citations_cannot_make_uncited_vocabulary_speak():
    from src.robot.chat_presentation import speech_projection
    from src.web.chat_source_modes import _rag_unit_vocabulary_evidence
    from types import SimpleNamespace

    source = {
        "source_type": "kb_canonical_source_block", "source_block_ids": ["ref"],
        "excerpt": "tennis",
        "unit_vocab_row": {"source_type": "exact_unit_learning_block",
                           "kind": "vocabulary", "word": "football",
                           "display_label": "football", "block": "some-other-block"},
    }
    answer = SimpleNamespace(status="answered", intent="GET_VOCAB", sources=[source],
                             retrieval_trace={"route": "scoped_learning_exact_source"})
    assert _rag_unit_vocabulary_evidence(answer) == []
    _, spoken, telemetry = speech_projection({
        "intent": "GET_VOCAB", "answer_text": "**Từ vựng Unit 1 — 1 từ có nguồn**\n1. **football**",
        "evidence": [{"predicate": "RAG", "raw": source}],
    })
    assert spoken == "" and telemetry["screen_only_reason"] == "unverified_vocabulary_rows"
