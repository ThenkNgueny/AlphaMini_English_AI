"""Speech review drafts stay visible without becoming a verified chat turn."""
from pathlib import Path

from src.robot import education_client as education
from src.robot.chat_presentation import history_projection
from src.web import db


ROOT = Path(__file__).resolve().parents[1]


def test_robot_chat_renders_unconfirmed_micro_transcript_as_draft():
    js = (ROOT / "src/web/static/js/robot-chat.js").read_text(encoding="utf-8")
    assert "function render(rows,pending,pendingReview=false)" in js
    assert "Bạn · chờ xác nhận lời nghe" in js
    assert "Bản nháp từ micro, chưa gửi" in js
    assert "if(pending&&!pendingReview)root.append(typingBubble())" in js
    assert 'if(assistant.voice_mode==="text")return {text:null,review:false}' in js
    assert 'render(h.messages||[],browserDraft||pending.text,!!browserDraft||pending.review)' in js
    assert "pending&&(pendingReview||latest?.role" in js


def test_confirmed_chat_clears_pending_transcript_before_new_turn():
    py = (ROOT / "src/web/routes_robot.py").read_text(encoding="utf-8")
    assert 'transcript_pending="",asr_review_reason=""' in py
    assert 'result=guarded(e.ask,body.question)' in py


def test_robot_speech_status_stays_on_the_correct_saved_reply(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DEFAULT_DB_PATH", tmp_path / "chat.sqlite")
    db.init_db()
    sid = "test-session"
    meta = {"route": "local_tutor_conversation", "evidence": [], "error": None}
    first = db.append_chat_turn(sid, "Hello", "Chào em", meta)
    second = db.append_chat_turn(sid, "I like books", "Bạn thích sách nào?", meta)
    education.record_speech_status("other-session", first, "error")
    education.record_speech_status(sid, second, "delivery_unconfirmed")
    messages = db.list_chat_messages(sid)
    assert [m["role"] for m in messages] == ["user", "assistant", "user", "assistant"]
    assert messages[1]["meta"] == meta
    assert messages[3]["meta"] == {**meta, "robot_speech_status": "delivery_unconfirmed"}
    visible = history_projection({"session_id":sid,"messages":messages})["messages"]
    assert "speech_status" not in visible[1]
    assert visible[3]["speech_status"] == "delivery_unconfirmed"
    assert visible[3]["content"] == "Bạn thích sách nào?"
