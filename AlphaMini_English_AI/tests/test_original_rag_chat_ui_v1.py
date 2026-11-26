"""Regression for the single KB-native RAG UI, no second project or ZIP option."""
from __future__ import annotations

from pathlib import Path
from bs4 import BeautifulSoup
from fastapi.testclient import TestClient
from src.web.app import app


def test_source_controls_are_independent_and_ollama_is_language_only():
    with TestClient(app) as client:
        response = client.get("/chat")
    assert response.status_code == 200
    page = BeautifulSoup(response.text, "html.parser")
    kb = page.select_one("#qaKbEnabled")
    rag = page.select_one("#qaRagEnabled")
    ollama = page.select_one("#qaOllamaEnabled")
    assert kb is not None and rag is not None and ollama is not None
    assert kb.has_attr("checked") and rag.has_attr("checked")
    assert not ollama.has_attr("checked")
    assert page.select_one(".ai-chat-disclaimer") is None
    assert page.select_one(".ai-composer-shortcut") is None
    assert len(page.select(".ai-composer-preferences > .ai-toggle-chip")) == 3
    assert page.select_one("#qaActiveModeLabel") is None
    assert "ZIP" not in page.select_one("#chatForm").get_text()
    assert page.select_one("#qaRagMode") is None
    assert page.select_one("#qaRagGenerationMode") is None
    assert "kb-rag-compact-toggles-20261120" in response.text


def test_chat_posts_two_boolean_sources_and_language_flag():
    js=Path("src/web/static/js/chat.js").read_text(encoding="utf8")
    assert 'const kbToggle = document.getElementById("qaKbEnabled");' in js
    assert 'const ragToggle = document.getElementById("qaRagEnabled");' in js
    assert 'const ollamaToggle = document.getElementById("qaOllamaEnabled");' in js
    assert "kb_enabled: kbToggle?.checked === true" in js
    assert "rag_enabled: ragToggle?.checked === true" in js
    assert "ollama_enabled: ollamaToggle?.checked === true" in js
    assert 'localStorage.setItem(SOURCES_KEY' in js
    assert "source_mode: data.source_mode" in js
    assert "ollama_telemetry: data.ollama_telemetry" in js
    assert "qaRagMode" not in js
    css=Path("src/web/static/css/chat-v2.css").read_text(encoding="utf8")
    assert ".ai-toggle-chip" in css
    assert "[data-theme=\"dark\"] .ai-toggle-chip" in css
    assert "@media(max-width:600px)" in css
