"""Regression for Global Success vocabulary and strict listen-after-speak.

All tests mock robot SDK: no physical audio or background robot session.
"""
from __future__ import annotations

import copy
import hashlib
import threading
from unittest.mock import MagicMock, patch

import pytest

from src.robot import service as s
from src.robot.chat_presentation import speech_projection, history_projection
from src.robot.vocabulary_presentation import vocabulary_items


WORDS = ("subjects", "has", "wear", "uniforms", "lessons")
GRAPH = "urn:alphamini:kb-v3:source:bb317b4d66d05bb1a25fd291daa617ee60434a5b67100267e1e3919b7cfdaa92"


def global_vocab_answer():
    blocks = (
        "dbb317b4d66d05bb1a25fd291-p0008-b0005",
        "dbb317b4d66d05bb1a25fd291-p0008-b0007",
        "dbb317b4d66d05bb1a25fd291-p0008-b0009",
        "dbb317b4d66d05bb1a25fd291-p0008-b0010",
        "dbb317b4d66d05bb1a25fd291-p0009-b0006",
    )
    evidence = []
    lines = ["**Phạm vi tra cứu:** Lớp 6 (theo câu hỏi)",
             "", "5 từ vựng từ kho Global Success:"]
    for i, (word, block) in enumerate(zip(WORDS, blocks), 1):
        page = 9 if i == 5 else 8
        lines.append(f"{i}. {word} — Lớp 6, tập 1, trang PDF {page}.")
        evidence.append({"predicate": "vocabulary", "object": word,
                         "raw": {"kind": "vocabulary", "label": word,
                                 "display_label": word, "grade": "6",
                                 "volume": "1", "page": str(page),
                                 "graph": GRAPH, "block": block}})
    return {"intent": "GET_VOCAB", "error": None, "evidence": evidence,
            "answer_text": "\n".join(lines)}


def test_saved_grade6_global_success_listing_speaks_five_verified_words():
    answer = global_vocab_answer()
    items = vocabulary_items(answer)
    assert [item.word for item in items] == list(WORDS)
    assert [item.pdf_page for item in items] == [8, 8, 8, 8, 9]
    display, spoken, telemetry = speech_projection(answer, "Lấy từ vựng, Unit, lớp 6.")
    assert spoken.startswith("subjects. has.")
    assert "1. **subjects**" in display and "các môn học" in display
    assert spoken.endswith("uniforms. lessons.")
    assert "/hæz/" in display and "mặc hoặc đeo" in display
    assert "trang PDF" not in spoken and "ngữ pháp" not in spoken
    assert "subjects" in display and "lessons" in display
    assert telemetry["method"] == "vi_grounded_vocabulary_list"
    assert telemetry["speech_available"] is True
    assert telemetry["spoken_sha256"] == hashlib.sha256(spoken.encode("utf8")).hexdigest()


def test_global_success_saved_message_unlocks_only_verifiable_replay():
    answer = global_vocab_answer()
    history = {"session_id": "study-session", "messages": [
        {"id": 1, "role": "user", "content": "Lấy từ vựng, Unit, lớp 6."},
        {"id": 2, "role": "assistant", "content": answer["answer_text"],
         "meta": {"intent": answer["intent"], "evidence": answer["evidence"]}},
    ]}
    saved = history_projection(history)
    assert saved["messages"][1]["speech_available"] is True
    from src.web.routes_robot import _saved_assistant_speech, _speech_proof
    e = MagicMock()
    e.sid = "study-session"
    e.history.return_value = history
    spoken, telemetry = _saved_assistant_speech(e, 2)
    assert spoken.endswith("uniforms. lessons.")
    assert _speech_proof(spoken, telemetry) == telemetry["spoken_sha256"]
    e.history.assert_called_once()


@pytest.mark.parametrize("tamper", [
    "missing", "order", "not_vocabulary", "mismatched_page",
    "mismatched_word", "bad_block", "bad_graph", "extra_source",
    "bad_headline", "injected_grammar",
])
def test_global_success_tampered_evidence_is_never_spoken(tamper):
    result = copy.deepcopy(global_vocab_answer())
    if tamper == "missing":
        result["evidence"].pop()
    elif tamper == "order":
        result["evidence"][0], result["evidence"][1] = (
            result["evidence"][1], result["evidence"][0])
    elif tamper == "not_vocabulary":
        result["evidence"][0]["raw"]["kind"] = "grammar"
    elif tamper == "mismatched_page":
        result["evidence"][0]["raw"]["page"] = "25"
    elif tamper == "mismatched_word":
        result["evidence"][0]["raw"]["label"] = "present simple"
    elif tamper == "bad_block":
        result["evidence"][0]["raw"]["block"] = "invalid"
    elif tamper == "bad_graph":
        result["evidence"][0]["raw"]["graph"] = "not-source"
    elif tamper == "extra_source":
        result["evidence"].append(copy.deepcopy(result["evidence"][0]))
    elif tamper == "bad_headline":
        result["answer_text"] = result["answer_text"].replace(
            "5 từ vựng từ kho Global Success:", "6 từ vựng từ kho Global Success:")
    else:
        result["answer_text"] = result["answer_text"].replace(
            "1. subjects —", "1. **Ngữ pháp:** subjects —")
    assert vocabulary_items(result) == []
    assert speech_projection(result)[1] == ""


def test_hello_mini_starts_next_listen_only_after_speech_ack():
    order = []
    stop = threading.Event()
    qa = MagicMock()
    qa.sid = "study"
    qa.lock = threading.RLock()
    qa.ask.return_value = {
        "answer_text": global_vocab_answer()["answer_text"],
        "spoken_text": "subjects. has. wear. uniforms. lessons.",
        "message_id": 100,
    }
    def recognize(slot, duration, robot_id=None, *, wake=False):
        assert wake
        order.append("first_wake")
        return "Hello Mini"

    def wait_for_question(slot, robot_id, stop_event, *, follow_up=False):
        if "tts_start" not in order:
            return "Lấy từ vựng, Unit, lớp 6."
        # Continuous listening deliberately uses an indefinite capture
        # window even on a subsequent turn; no new wake is required.
        assert follow_up is False
        order.append("follow_up")
        assert "tts_completed" in order
        stop.set()
        return ""

    def complete_tts(slot, text, stop_event):
        assert text.startswith("subjects. has.")
        order.append("tts_start")
        assert "follow_up" not in order
        order.append("tts_completed")
        return True

    with (
        patch.object(s, "_slot_for_robot", return_value={"base_url": "sdk", "port": 8770}),
        patch.object(s, "_assistant_command_asr", side_effect=recognize),
        patch.object(s, "_assistant_wait_for_question",
                     side_effect=wait_for_question),
        patch.object(s, "_assistant_play_wake_ack", return_value=True),
        patch.object(s, "_assistant_collect_command", side_effect=lambda slot,command,*a,**kw:command),
        patch.object(s, "_assistant_asr_review_reason", return_value=""),
        patch.object(s, "_education_session", return_value=qa),
        patch.object(s, "speak_education_answer", side_effect=complete_tts),
        patch.object(s, "_assistant_update") as update,
    ):
        s._assistant_loop("test-tts-order", stop)
    assert order == ["first_wake", "tts_start", "tts_completed", "follow_up"]
    qa.ask.assert_called_once()
    assert any(c.kwargs.get("phase") == "speaking"
               and c.kwargs.get("last_tts_status") == "pending"
               for c in update.call_args_list)
    assert any(c.kwargs.get("last_tts_status") == "sdk_ack_confirmed"
               for c in update.call_args_list)



def test_reference_is_just_learning_help_not_an_unverified_textbook_fact():
    from src.robot.vocabulary_learning_reference_v1 import reference_for
    from src.robot.vocabulary_presentation import format_vocabulary_display
    assert reference_for("subjects", 6, 1)["meaning_vi"] == "các môn học"
    assert reference_for("subjects", 5, 1) == {}
    answer = global_vocab_answer()
    items = vocabulary_items(answer)
    assert all(item.meaning_evidence == "editorial_reference_not_gold" for item in items)
    display = format_vocabulary_display(answer, items)
    assert display.count("**") == len(WORDS) * 2
    assert "/ˈlɛsənz/" in display
    assert "tham khảo bổ sung" in display
    assert "chưa được giáo viên duyệt" in display


def test_education_speech_chunks_preserve_vietnamese_meanings_and_full_order():
    from src.robot.education_client import speech_chunks
    answer = global_vocab_answer()
    display, spoken, _telemetry = speech_projection(answer)
    chunks = speech_chunks(spoken)
    assert len(chunks) >= 1
    assert all(len(chunk) <= 48 for chunk in chunks)
    assert " ".join(chunks) == spoken
    for word in WORDS:
        assert word in spoken
    assert "đồng phục" not in spoken
    assert "các môn học" not in spoken
    assert "Phiên âm" not in spoken and "trang PDF" not in spoken


def test_no_source_evidence_no_bilingual_speech():
    answer = global_vocab_answer()
    answer["evidence"] = []
    _display, spoken, telemetry = speech_projection(answer)
    assert spoken == ""
    assert telemetry["speech_available"] is False

@pytest.mark.parametrize("delivery", ["completion_unconfirmed", "delivery_unconfirmed", "exception"])
def test_failed_tts_never_opens_next_listening_window(delivery):
    stop = threading.Event()
    qa = MagicMock()
    qa.sid = "study"
    qa.lock = threading.RLock()
    qa.ask.return_value = {
        "answer_text": global_vocab_answer()["answer_text"],
        "spoken_text": "subjects. has. wear. uniforms. lessons.",
        "message_id": 101,
    }
    with (
        patch.object(s, "_slot_for_robot", return_value={"base_url": "sdk", "port": 8770}),
        patch.object(s, "_assistant_command_asr", return_value="Hello Mini") as wake,
        patch.object(s, "_assistant_wait_for_question",
                     return_value="Lấy từ vựng, Unit, lớp 6."),
        patch.object(s, "_assistant_play_wake_ack", return_value=True),
        patch.object(s, "_assistant_collect_command", side_effect=lambda slot,command,*a,**kw:command),
        patch.object(s, "_assistant_asr_review_reason", return_value=""),
        patch.object(s, "_education_session", return_value=qa),
        patch.object(s, "speak_education_answer_delivery", **({"side_effect": RuntimeError("simulated transport failure")} if delivery=="exception" else {"return_value": delivery})) as speak,
        patch.object(s, "_assistant_update") as update,
    ):
        s._assistant_loop("test-tts-failed", stop)
    assert wake.call_count == 1
    speak.assert_called_once()
    if delivery != "exception":
        assert any(c.kwargs.get("last_tts_status") == delivery
                   for c in update.call_args_list)
    assert any("chưa xác nhận" in str(c.kwargs.get("last_error")).lower()
               for c in update.call_args_list)
    qa.ask.assert_called_once()
    assert any(c.kwargs.get("running") is False for c in update.call_args_list)
