"""Ollama status badge must reflect live model availability without modifying KB."""
from pathlib import Path
from fastapi.testclient import TestClient
from src.web.app import app
from src.web import routes_chat
from src.question_answering import local_llm_v3 as local


def test_ollama_indicator_in_correct_header_order():
    with TestClient(app) as client:
        response = client.get("/chat")
    assert response.status_code == 200
    html = response.text
    assert html.index('id="newSessionBtn"') < html.index('id="qaOllamaStatus"') < html.index('id="qaSourceMenu"')
    assert 'id="qaOllamaLabel"' in html
    assert 'kb-rag-compact-toggles-20261120' in html
    js = Path("src/web/static/js/chat.js").read_text(encoding="utf-8")
    assert 'refreshUnderstandingStatus();' in js
    assert 'state.ollama_running === true' in js
    assert 'ollamaStatus.dataset.state' in js
    assert 'ollamaLabel.textContent = "Ollama"' in js
    assert 'ollamaStatus.dataset.state' in js
    assert 'Ollama: Đang chạy' not in js


def test_local_ollama_running_with_model(monkeypatch):
    class FakeResponse:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self, n): return b'{"models":[{"name":"qwen3:0.6b"}]}'
    monkeypatch.setattr(local, "urlopen", lambda *args, **kwargs: FakeResponse())
    state = local.local_model_status()
    assert state["ollama_running"] is True
    assert state["model_connected"] is True


def test_local_ollama_running_missing_model(monkeypatch):
    class FakeResponse:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self, n): return b'{"models":[]}'
    monkeypatch.setattr(local, "urlopen", lambda *args, **kwargs: FakeResponse())
    state = local.local_model_status()
    assert state["ollama_running"] is True
    assert state["model_connected"] is False


def test_ollama_offline_uses_fallback(monkeypatch):
    def down(*args, **kwargs): raise ConnectionRefusedError("offline")
    monkeypatch.setattr(local, "urlopen", down)
    state = local.local_model_status()
    assert state["ollama_running"] is False
    assert state["model_connected"] is False


def test_understanding_api_reports_ollama_status(monkeypatch):
    monkeypatch.setattr(local, "local_model_status", lambda: {
        "model_connected": True, "ollama_running": True, "provider": "ollama", "model": "qwen3:0.6b"
    })
    response = routes_chat.api_chat_understanding_status()
    assert response["ollama_running"] is True
    assert response["model_connected"] is True
