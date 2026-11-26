"""Compact status badges and viewport-safe Fuseki picker UI regression."""
from pathlib import Path
from fastapi.testclient import TestClient
from src.web.app import app


def test_compact_colored_status_labels_and_fuseki_dropdown():
    with TestClient(app) as client:
        response = client.get("/chat")
    assert response.status_code == 200
    html = response.text
    assert html.index('id="newSessionBtn"') < html.index('id="qaOllamaStatus"') < html.index('id="qaSourceMenu"')
    assert '<span id="qaOllamaLabel">Ollama</span>' in html
    assert '<span id="qaSourceLabel">Fuseki</span>' in html
    assert 'id="qaDatasetSelect"' in html
    assert 'id="qaGraphSelect"' in html
    assert 'id="qaRefreshDatasets"' in html
    assert 'kb-rag-compact-toggles-20261120' in html


def test_status_js_never_replaces_header_labels_with_verbose_state():
    js = Path('src/web/static/js/chat.js').read_text(encoding='utf-8')
    assert 'sourceLabel.textContent = "Fuseki"' in js
    assert 'ollamaLabel.textContent = "Ollama"' in js
    assert 'source.dataset.state' in js
    assert 'ollamaStatus.dataset.state' in js
    assert 'sourceMenu.addEventListener("toggle", positionFusekiPanel)' in js
    assert 'sourceMenu.open = false' in js
    assert 'sourceMenu.querySelector(".ai-source-panel")' in js


def test_popover_uses_viewport_fixed_placement_and_scroll_safety():
    css = Path('src/web/static/css/chat-v2.css').read_text(encoding='utf-8')
    workbench_css = Path('src/web/static/css/workbench-v4.css').read_text(encoding='utf-8')
    assert '.ai-source-menu[open] .ai-source-panel' in css
    assert 'position: fixed' in css
    assert 'max-height: min(510px, calc(100dvh - 24px))' in css
    assert '.ai-source-panel .ai-source-detail' in css
    assert '.workbench-content .ai-source-menu[open] .ai-source-panel' in workbench_css
