"""Robot VOCABULARY_ONLY policy: display grammar, no TTS, including replay.

No robot hardware: the SDK dispatch is mocked, and history lives in memory.
"""
import hashlib
from threading import RLock
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from src.robot.chat_presentation import speech_projection, history_projection
from src.web import routes_robot as api
from src.robot import service as s


GRAMMAR_TEXT = (
    "**Unit 2 – At school** — Lớp 4, tập 1\n"
    "### 2. Mẫu câu và ngữ pháp thực hành\n"
    "- Is there a fox? Yes, there is.\n"
    "### 3. Đoạn luyện đọc\n"
    "> Is there a fox? Is there a fox?\n"
    "Nguồn: Global Success, trang PDF 29."
)
WORDLIST_TEXT = (
    "**Unit 2 – At school** (Trong trường) — Lớp 4, tập 1\n"
    "### 1. Từ vựng cần học\n"
    "**Từ vựng trong Wordlist của Unit:**\n"
    "- **fox** — con cáo\n"
    "- **ox** — con bò\n"
    "- **box** — cái hộp\n"
    "- **farm** — trang trại\n"
    "### 2. Mẫu câu và ngữ pháp thực hành\n"
    "- Is there a fox? Yes, there is.\n"
    "### 3. Đoạn luyện đọc\n"
    "> Is there a fox? Is there a fox?\n"
)
EVIDENCE = [{"subject": "book-source", "predicate": "source_pdf", "object": "PDF page 29"}]


def answer(text, intent="GET_GRAMMAR"):
    return {"answer_text": text, "intent": intent, "evidence": EVIDENCE, "error": None}


@pytest.mark.parametrize("intent", [
    "GET_GRAMMAR", "GET_ENGLISH_SENTENCES", "GET_READING",
    "GET_COUNT", "GET_EXPLANATION", "GET_LESSON_OBJECTIVES",
])
def test_non_vocabulary_intents_are_full_display_and_zero_audio(intent):
    visible, spoken, proof = speech_projection(answer(GRAMMAR_TEXT, intent))
    assert "Is there a fox?" in visible
    assert "ngữ pháp" in visible
    assert spoken == ""
    assert proof["speech_policy"] == "vocabulary_only"
    assert proof["speech_available"] is False
    assert proof["screen_only_reason"] == "non_vocabulary_intent"
    assert api._speech_proof(spoken, proof) == hashlib.sha256(b"").hexdigest()
    with pytest.raises(HTTPException):
        api._speech_proof("Is there a fox?", proof)


def test_unit_overview_speaks_only_source_wordlist_not_grammar_or_lyrics():
    shown, spoken, proof = speech_projection(answer(WORDLIST_TEXT, "GET_UNIT_INFO"))
    assert spoken == "fox. ox. box. farm."
    assert proof["vocabulary_spoken_count"] == 4
    assert proof["example_spoken_count"] == 0
    assert proof["speech_available"] is True
    assert "Is there a fox?" not in spoken
    assert "Is there a fox?" in shown
    assert "### 2." in shown


def test_bold_grammar_subheading_stops_wordlist_extraction_without_markdown_header():
    text = (
        "**Unit 2 – At school** (Trong trường) — Lớp 4, tập 1\n"
        "**Từ vựng trong Wordlist của Unit:**\n"
        "- **fox** — con cáo\n"
        "- **box** — cái hộp\n"
        "**Mẫu câu trong Unit:**\n"
        "- **Present Simple** — thì hiện tại đơn\n"
        "- **There is** — cấu trúc chỉ sự tồn tại\n"
        "**Ngữ pháp:**\n"
        "- **Have got** — cấu trúc ngữ pháp\n"
    )
    shown, spoken, proof = speech_projection(answer(text, "GET_UNIT_INFO"))
    assert spoken == "fox. box."
    assert "Present Simple" in shown and "There is" in shown
    assert "Present Simple" not in spoken and "There is" not in spoken
    assert proof["vocabulary_spoken_count"] == 2
    # An inline bold grammar heading is also a section boundary.
    inline = text.replace("**Mẫu câu trong Unit:**", "**Mẫu câu trong Unit:** — cấu trúc")
    assert speech_projection(answer(inline, "GET_UNIT_INFO"))[1] == "fox. box."


def test_unit_without_wordlist_is_not_synthesized_from_a_grammar_example():
    shown, spoken, proof = speech_projection(answer(GRAMMAR_TEXT, "GET_UNIT_INFO"))
    assert "Is there a fox?" in shown
    assert spoken == ""
    assert proof["screen_only_reason"] == "unit_has_no_verified_vocabulary"


def request():
    return Request({
        "type": "http", "method": "POST", "scheme": "http",
        "path": "/api/robot/education/chat",
        "headers": [(b"host", b"127.0.0.1:8000"), (b"content-type", b"application/json")],
        "client": ("127.0.0.1", 45800), "server": ("127.0.0.1", 8000),
    })


def test_live_robot_chat_does_not_call_sdk_for_grammar_even_when_speak_true():
    _, spoken, proof = speech_projection(answer(GRAMMAR_TEXT))
    fake = SimpleNamespace(
        sid="session-one", lock=RLock(),
        ask=lambda q: {
            **answer(GRAMMAR_TEXT),
            "spoken_text": spoken, "spoken_telemetry": proof,
            "display_text": GRAMMAR_TEXT,
        },
    )
    with (
        patch.object(api, "require_auth"),
        patch.object(s, "_education_id", return_value="robot-1"),
        patch.object(s, "_education_session", return_value=fake),
        patch.object(s, "_education_busy", return_value=False),
        patch.object(s, "_slot_for_robot", return_value={"base_url":"http://fake"}),
        patch.object(s, "_assistant_update") as update,
        patch.object(api, "_perform_education_tts") as tts,
    ):
        result=api.chat(api.TextQuestion(
            robot_id="robot-1", question="Unit 2 có ngữ pháp gì?", speak=True,
        ), request())
    assert result["tts_status"] == "display_only"
    assert result["spoken_text"] == ""
    assert result["answer_text"] == GRAMMAR_TEXT
    tts.assert_not_called()
    assert update.call_args.kwargs["last_spoken_text"] == ""
    assert update.call_args.kwargs["last_tts_status"] == "display_only"


def test_history_recomputes_speech_availability_on_old_saved_messages():
    messages=[
        {"id":1,"role":"user","content":"Unit 2 có ngữ pháp gì?"},
        {"id":2,"role":"assistant","content":GRAMMAR_TEXT,
         "meta":{"intent":"GET_GRAMMAR","evidence":EVIDENCE}},
        {"id":3,"role":"user","content":"Lấy Unit 2 lớp 4"},
        {"id":4,"role":"assistant","content":WORDLIST_TEXT,
         "meta":{"intent":"GET_UNIT_INFO","evidence":EVIDENCE}},
    ]
    displayed=history_projection({"session_id":"current","messages":messages})
    assert displayed["messages"][1]["speech_available"] is False
    assert displayed["messages"][3]["speech_available"] is True
    assert "Is there a fox?" in displayed["messages"][1]["content"]
    assert all("meta" not in row for row in displayed["messages"] if row["role"]=="assistant")


def test_saved_grammar_replay_returns_screen_only_and_never_calls_sdk():
    e=SimpleNamespace(
        lock=RLock(), sid="session-one",
        history=lambda:{
            "session_id":"session-one",
            "messages":[
                {"id":1,"role":"user","content":"Ngữ pháp là gì?"},
                {"id":2,"role":"assistant","content":GRAMMAR_TEXT,
                 "meta":{"intent":"GET_GRAMMAR","evidence":EVIDENCE}},
            ],
        },
    )
    with (
        patch.object(api, "require_auth"),
        patch.object(s, "_education_id", return_value="robot-1"),
        patch.object(s, "_education_session", return_value=e),
        patch.object(s, "_education_busy", return_value=False),
        patch.object(s, "_slot_for_robot", return_value={"base_url":"http://fake"}),
        patch.object(s, "_assistant_update") as update,
        patch.object(api, "_perform_education_tts") as tts,
    ):
        result=api.speak_message(api.ReplayChatMessage(
            robot_id="robot-1",message_id=2,
        ),request())
    assert result["tts_status"]=="display_only"
    assert result["spoken_text"]==""
    tts.assert_not_called()
    update.assert_not_called()
