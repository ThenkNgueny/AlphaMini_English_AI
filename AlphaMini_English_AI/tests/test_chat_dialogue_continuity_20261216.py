"""Conversation continuity regression for normal Chat and Alpha Mini Robot."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch
import sqlite3
from pathlib import Path

from src.web.chat_dialogue_followups_v1 import (
    rewrite_dialogue_followup,
)
from src.web import db


GRAPH = "urn:alphamini:kb-v3:source:" + "a" * 64
ROW = {"word": "favourite", "grade": 4, "volume": 1,
       "page": 14, "graph": GRAPH, "block": "d" + "a" * 15}
CTX = SimpleNamespace(lexical_term="favourite", grade=4, volume=1, unit=1)


def _history():
    return [
        {"role": "user", "content": "đặt ví dụ cho favourite"},
        {"role": "assistant", "meta": {
            "intent": "GET_ENGLISH_SENTENCES", "error": None,
            "evidence": [{"raw": ROW}],
            "qa_context_v3": {"lexical_term": "favourite", "grade": 4, "unit": 1},
        }},
        {"role": "user", "content": "đặt 10 câu"},
        {"role": "assistant", "meta": {
            "intent": "GET_ENGLISH_SENTENCES", "error": None,
            "evidence": [{"raw": {"grade": 3, "word": "", "graph": GRAPH}}],
            "qa_context_v3": {"lexical_term": "favourite", "grade": 4, "unit": 1},
        }},
    ]


def _verified(row):
    return ROW if row.get("graph") == GRAPH and row.get("word") == "favourite" else None


def test_three_continuations_in_same_session_use_one_verified_word():
    from src.web import chat_vocab_ordinal_memory
    with patch.object(chat_vocab_ordinal_memory, "anchored_physical_row", side_effect=_verified):
        for question, fragment in [
            ("đặt 10 câu", '10 câu ví dụ tiếng Anh có từ "favourite"'),
            ("nghĩa của nó", 'Từ "favourite" nghĩa là gì'),
            ("phát âm nó", 'Phát âm từ "favourite"'),
            ("giải thích thêm", 'cách dùng từ "favourite"'),
        ]:
            kind, rewritten, notice = rewrite_dialogue_followup(
                question, _history(), CTX,
            )
            assert kind and not notice
            assert fragment in rewritten
            assert "lớp 4 tập 1" in rewritten


def test_subject_without_single_verified_word_needs_clarification():
    no_word = SimpleNamespace(lexical_term=None, grade=4, volume=1, unit=1)
    kind, query, notice = rewrite_dialogue_followup("đặt 10 câu", _history(), no_word)
    assert kind == "examples" and query is None and notice


def test_cannot_inherit_different_selected_graph_or_grade():
    from src.web import chat_vocab_ordinal_memory
    with patch.object(chat_vocab_ordinal_memory, "anchored_physical_row", side_effect=_verified):
        for kwargs in ({"selected_graph": "urn:alphamini:kb-v3:source:" + "b" * 64},
                       {"grade_scope": 3}):
            kind, query, notice = rewrite_dialogue_followup(
                "đặt 10 câu", _history(), CTX, **kwargs,
            )
            assert kind == "examples" and query is None and notice


def test_unrelated_new_question_is_never_rewritten():
    kind, query, notice = rewrite_dialogue_followup(
        "Lấy từ vựng Unit 5 lớp 3", _history(), CTX,
    )
    assert kind is None and query is None and notice is None


def test_without_a_session_cannot_inherit_context():
    kind, query, notice = rewrite_dialogue_followup("đặt 10 câu", [], CTX)
    assert kind == "examples" and query is None and notice


def test_unit_ellipsis_requires_physical_scope_proof():
    from src.web import chat_session_followups_v1
    unit_history = [{"role": "assistant", "meta": {
        "intent": "GET_UNIT_INFO", "error": None, "evidence": [{"raw": ROW}],
    }}]
    ctx = SimpleNamespace(lexical_term=None, grade=4, volume=1, unit=1)
    with patch.object(chat_session_followups_v1, "_verified_scope", return_value=(4, 1, 1, GRAPH)):
        kind, rewritten, notice = rewrite_dialogue_followup(
            "giải thích thêm", unit_history, ctx,
        )
    assert kind == "detail"
    assert "Unit 1 lớp 4 tập 1" in rewritten and not notice


def test_history_fetch_returns_recent_tail_and_retains_chronological_order():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript("""
        CREATE TABLE chat_message (
           id INTEGER PRIMARY KEY, session_id TEXT, role TEXT,
           content TEXT, meta TEXT, created_at TEXT
        );
    """)
    con.executemany(
        "INSERT INTO chat_message VALUES(?, 'session', 'user', ?, NULL, 'now')",
        [(i, f"turn-{i}") for i in range(1, 231)],
    )
    try:
        with patch.object(db, "connect", return_value=con):
            last = db.list_chat_messages("session", limit=200)
            assert len(last) == 200
            assert last[0]["content"] == "turn-31"
            assert last[-1]["content"] == "turn-230"
            recent = db.list_recent_chat_messages("session")
            assert len(recent) == 96
            assert recent[0]["content"] == "turn-135"
            assert recent[-1]["content"] == "turn-230"
    finally:
        con.close()



def test_switch_to_explicit_next_unit_inherits_only_verified_grade():
    from src.web import chat_session_followups_v1
    from src.robot import learning_scope

    unit_history = [{"role": "assistant", "meta": {
        "intent": "GET_UNIT_INFO", "error": None,
        "evidence": [{"raw": ROW}],
    }}]
    ctx = SimpleNamespace(lexical_term=None, grade=4, volume=1, unit=1)
    with patch.object(chat_session_followups_v1, "_verified_scope", return_value=(4, 1, 1, GRAPH)), \
         patch.object(learning_scope, "registered_units", return_value=[
             {"unit": 1, "volume": 1}, {"unit": 2, "volume": 1},
         ]):
        kind, query, notice = rewrite_dialogue_followup(
            "Còn Unit 2 thì sao?", unit_history, ctx,
        )
    assert kind == "another_unit" and not notice
    assert query == "Unit 2 lớp 4 tập 1 học những gì?"


def test_unit_switch_without_source_proof_asks_grade():
    ctx = SimpleNamespace(lexical_term=None, grade=None, volume=None, unit=None)
    kind, query, notice = rewrite_dialogue_followup(
        "Còn Unit 2 thì sao?", [{"role": "user", "content": "xin chào"}], ctx,
    )
    assert kind == "another_unit" and query is None and notice



def test_more_natural_unit_followups_preserve_only_registered_unit():
    from src.web import chat_session_followups_v1
    ctx = SimpleNamespace(lexical_term=None, grade=4, volume=1, unit=1)
    history = [{"role": "assistant", "meta": {
        "intent": "GET_UNIT_INFO", "error": None,
        "evidence": [{"raw": ROW}],
    }}]
    with patch.object(chat_session_followups_v1, "_verified_scope", return_value=(4, 1, 1, GRAPH)):
        for question, expected in (
            ("có những từ vựng nào?", "Lấy từ vựng Unit 1 lớp 4 tập 1"),
            ("bài đó có từ vựng gì?", "Lấy từ vựng Unit 1 lớp 4 tập 1"),
            ("ngữ pháp thì sao?", "Ngữ pháp Unit 1 lớp 4 tập 1 là gì?"),
            ("có bao nhiêu từ vựng?", "Unit 1 lớp 4 tập 1 có bao nhiêu từ vựng?"),
        ):
            kind, rewritten, notice = rewrite_dialogue_followup(
                question, history, ctx,
            )
            assert kind and rewritten == expected and not notice


def test_replay_phrase_parser_is_explicit_not_generic():
    from src.web.chat_dialogue_followups_v1 import is_replay_request
    for question in ("Nhắc lại", "Đọc lại câu trả lời vừa rồi", "Bạn vừa trả lời gì?"):
        assert is_replay_request(question)
    for question in ("Đọc Lesson 2", "Đọc lại trang 25", "Hỏi câu khác"):
        assert not is_replay_request(question)
