"""Unit 1, grade 3 regression: clean vocabulary cards and English-only TTS."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from src.robot.chat_presentation import speech_projection
from src.robot.vocabulary_presentation import vocabulary_items


ROOT = Path(__file__).resolve().parents[1]
WORDS = ("bye", "fine", "goodbye", "hello", "hi", "how", "i", "thank you", "you")


@pytest.fixture(scope="module")
def real_unit1(tmp_path_factory):
    # Exercise actual scoped Core retrieval without reading a user's saved chat.
    from unittest.mock import patch
    from fastapi.testclient import TestClient
    from src.robot import education_client as education
    from src.web import db
    from src.web.app import app

    with patch.object(db, "DEFAULT_DB_PATH", tmp_path_factory.mktemp("robot-vocab") / "app.sqlite"):
        with TestClient(app) as client:
            def local_core(path, body=None, timeout=60):
                if path.startswith("/api/chat/history?"):
                    response = client.get(path)
                elif path == "/api/chat":
                    response = client.post(path, json=body)
                else:
                    raise AssertionError(path)
                assert response.status_code == 200, response.text
                return response.json()

            with patch.object(education, "request", side_effect=local_core):
                session = education.Session(require_lesson_scope=True)
                session.configure({"grade_scope": 3, "unit_scope": 1,
                                   "kb_enabled": True, "rag_enabled": True, "ollama_enabled": False})
                result = session.ask("Liệt kê từ vựng Unit 1 lớp 3 tập 1")
                items = vocabulary_items(result)
                assert tuple(i.word for i in items) == WORDS, result.get("answer_text")
                assert all(i.grade == 3 and i.volume == 1 for i in items)
                return result


def test_real_grade3_unit1_has_nine_compact_words_and_only_english_voice(real_unit1):
    result=real_unit1
    items=vocabulary_items(result)
    assert len(items)==9
    assert all(item.meaning for item in items)
    assert all(item.ipa for item in items)
    display,spoken,meta=speech_projection(result)
    assert "1. **bye**" in display
    assert "7. **I**" in display
    assert "8. **thank you**" in display
    assert "— tạm biệt" in display and "— cảm ơn" in display
    assert "/aɪ/" in display and "— tôi" in display
    assert "Wordlist trang PDF 79" in result["answer_text"]
    assert "chưa có nghĩa đối chiếu" not in display
    assert "chưa có phiên âm đối chiếu" not in display
    assert "Nghĩa tiếng Việt:" not in display
    assert spoken=="bye. fine. goodbye. hello. hi. how. I. thank you. you."
    assert meta["language"]=="en"
    assert meta["speech_available"] is True


@pytest.mark.skipif(shutil.which("node") is None,reason="Node.js not installed")
def test_real_grade3_unit1_is_old_style_text_with_nine_words_and_sources(real_unit1):
    display, spoken, _ = speech_projection(real_unit1)
    completed = subprocess.run(
        ["node",str(ROOT/"tests/check_robot_classic_chat_v1.cjs")],
        input=display,encoding="utf-8",stdout=subprocess.PIPE,stderr=subprocess.PIPE,
        check=True,timeout=15,
    )
    output=json.loads(completed.stdout)
    text=output["text"]
    assert output["isSingleBubble"] and output["createsNoCards"]
    for word in ("bye","fine","goodbye","hello","hi","how","I","thank you","you"):
        assert word in text
    assert "1. bye" in text and "9. you" in text
    assert "tạm biệt" in text and "cảm ơn" in text
    assert "tôi" in text and "PDF 4" in text
    assert "Nguồn:" in text
    assert "**" not in text



@pytest.mark.skipif(shutil.which("node") is None,reason="Node.js not installed")
def test_non_vocabulary_answers_keep_regular_chat_presentation():
    completed=subprocess.run(
        ["node",str(ROOT/"tests/check_robot_classic_chat_v1.cjs")],
        input="Ngữ pháp: Present Simple\nVí dụ: Where are you from?",
        encoding="utf-8",stdout=subprocess.PIPE,stderr=subprocess.PIPE,
        check=True,timeout=15,
    )
    assert json.loads(completed.stdout)["isSingleBubble"] is True


def test_ui_restores_original_flow_and_keeps_english_only_speech():
    css=(ROOT/"src/web/static/css/robot-chat-focus.css").read_text("utf8")
    js=(ROOT/"src/web/static/js/robot-tts-simulator.js").read_text("utf8")
    template=(ROOT/"src/web/templates/robot_chat.html").read_text("utf8")
    assert ".rb-vocab-item" not in css
    assert ".rb-unit-answer" not in css
    assert "en-US" in js
    assert 'speech.lang = voice?.lang || defaultLocale' in js
    assert "vi-VN" in js
    assert "layout=readable-grammar-20261214" in template
