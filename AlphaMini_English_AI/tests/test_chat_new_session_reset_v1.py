"""Explicit delete may remove only the active session; New Chat preserves history."""
from __future__ import annotations

from fastapi.testclient import TestClient

from src.web import db as webdb
from src.web.app import app


def test_reset_deletes_all_old_messages_and_meta_preserves_other_sessions(tmp_path, monkeypatch):
    db_path = tmp_path / "app.db"
    monkeypatch.setattr(webdb, "DEFAULT_DB_PATH", db_path)
    webdb.init_db()
    old_id = "old-session-12345678"
    other_id = "unrelated-session-9999"
    webdb.append_chat_message(old_id, role="user", content="Book có nghĩa gì?")
    webdb.append_chat_message(old_id, role="assistant", content="quyển sách", meta={"context": {"lexical_term": "book"}, "evidence": ["abc"]})
    webdb.append_chat_message(other_id, role="user", content="Preserve this conversation")

    with TestClient(app) as client:
        response = client.post("/api/chat/session/reset", json={"old_session_id": old_id})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["reset"] is True
        assert body["previous_session_deleted"] is True
        new_id = body["session_id"]
        assert new_id not in (old_id, other_id)
        assert client.get("/api/chat/history", params={"session_id": old_id}).json()["messages"] == []
        assert client.get("/api/chat/history", params={"session_id": new_id}).json()["messages"] == []
        assert len(client.get("/api/chat/history", params={"session_id": other_id}).json()["messages"]) == 1
    with webdb.connect() as con:
        assert con.execute("SELECT COUNT(*) FROM chat_session WHERE id=?", (old_id,)).fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM chat_session WHERE id=?", (new_id,)).fetchone()[0] == 1
        assert con.execute("SELECT COUNT(*) FROM chat_message WHERE session_id=?", (old_id,)).fetchone()[0] == 0


def test_reset_rejects_invalid_id_and_leaves_history_unchanged(tmp_path, monkeypatch):
    monkeypatch.setattr(webdb, "DEFAULT_DB_PATH", tmp_path / "app.db")
    webdb.init_db()
    old_id = "old-session-12345678"
    webdb.append_chat_message(old_id, role="user", content="Original")
    with TestClient(app) as client:
        response = client.post("/api/chat/session/reset", json={"old_session_id": "../bad id"})
        assert response.status_code == 422
    assert len(webdb.list_chat_messages(old_id)) == 1


def test_source_picker_does_not_claim_zero_triples_when_count_unknown():
    from pathlib import Path
    js = Path("src/web/static/js/chat.js").read_text(encoding="utf-8")
    assert "row.triples == null" in js
    assert "refreshAnalysisMetrics();" not in js
    assert 'fetch("/api/chat/session/reset"' in js
    assert "sessionId = result.session_id" in js


def test_explicit_delete_requires_confirmation_and_new_chat_is_non_destructive():
    from pathlib import Path
    from fastapi.testclient import TestClient
    from src.web.app import app
    js = Path("src/web/static/js/chat.js").read_text(encoding="utf-8")
    with TestClient(app) as client:
        page = client.get("/chat")
        assert page.status_code == 200
        html = page.text
    for element_id in ("confirmNewChatDialog","cancelNewChatBtn","confirmNewChatBtn","deleteSessionBtn","historySessionsBtn"):
        assert f'id="{element_id}"' in html
    assert "Xóa và tạo Chat mới" in html
    assert 'newButton?.addEventListener("click",()=>newSession())' in js
    assert 'deleteSessionButton?.addEventListener("click"' in js
    assert 'confirmNewChatDialog.showModal()' in js
    assert 'confirmNewChatButton?.addEventListener("click"' in js
    begin=js.index("async function newSession()")
    delete=js.index("async function deleteCurrentSession()")
    end=js.index("async function submitQuestion")
    assert 'fetch("/api/chat/session"' in js[begin:delete]
    assert "/api/chat/session/reset" not in js[begin:delete]
    assert 'fetch("/api/chat/session/reset"' in js[delete:end]
    assert js.index('confirmNewChatDialog.showModal()') < js.index('confirmNewChatButton?.addEventListener("click"')
