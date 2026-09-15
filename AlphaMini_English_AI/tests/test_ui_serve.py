"""Tests for UI serve + DOM structure.

Verify:
- GET / serves workbench.html
- GET /workbench serves same
- Static files (workbench.css, workbench.js) accessible
- HTML contains both panels (dashboard + chat) with correct IDs
- JS does NOT reference removed selectors (#dropzone, #query-text, etc.)

NOTE: KHÔNG spawn server thật — dùng TestClient in-process.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from src.ingestion.web import app


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


# --- Routes ---

def test_root_serves_workbench(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers.get("content-type", "")
    body = r.text
    assert "AlphaMini" in body
    assert "panel-dashboard" in body
    assert "panel-chat" in body


def test_workbench_route_serves_workbench(client):
    r = client.get("/workbench")
    assert r.status_code == 200
    assert "panel-dashboard" in r.text


def test_static_css_accessible(client):
    r = client.get("/static/workbench.css")
    assert r.status_code == 200
    assert "text/css" in r.headers.get("content-type", "")
    assert ".dash-grid" in r.text  # Phase 10 class


def test_static_js_accessible(client):
    r = client.get("/static/workbench.js")
    assert r.status_code == 200
    assert "javascript" in r.headers.get("content-type", "")
    assert "Phase 10" in r.text


# --- DOM structure: Dashboard ---

def test_dashboard_has_upload_zone(client):
    body = client.get("/").text
    assert 'id="dropzone"' in body
    assert 'id="pdf-file"' in body
    assert 'id="book-id"' in body
    assert 'id="btn-ingest"' in body
    assert 'id="btn-mock"' in body


def test_dashboard_has_progress_and_log(client):
    body = client.get("/").text
    assert 'id="progress-card"' in body
    assert 'id="progress-fill"' in body
    assert 'id="progress-status"' in body
    assert 'id="log-card"' in body
    assert 'id="log-tail"' in body


def test_dashboard_has_health_banner_and_graphs(client):
    body = client.get("/").text
    assert 'id="health-banner"' in body
    assert 'id="hb-icon"' in body
    assert 'id="hb-title"' in body
    assert 'id="graphs-list"' in body


def test_dashboard_has_two_tabs_only(client):
    """Old 3-tab UI (ingest/query/kb) đã được gom thành 2 tab."""
    body = client.get("/").text
    tabs = body.count('class="tab"') + body.count('class="tab active"')
    assert tabs == 2
    assert 'data-tab="dashboard"' in body
    assert 'data-tab="chat"' in body
    # Old tab IDs không còn
    assert 'data-tab="ingest"' not in body
    assert 'data-tab="query"' not in body
    assert 'data-tab="kb"' not in body


# --- DOM structure: Chat NLP ---

def test_chat_panel_has_message_stream(client):
    body = client.get("/").text
    assert 'id="panel-chat"' in body
    assert 'id="chat-stream"' in body
    assert 'id="chat-suggestions"' in body
    assert 'id="chat-form"' in body
    assert 'id="chat-input"' in body


# --- Old selectors removed ---

def test_old_selectors_removed_from_html(client):
    """Đảm bảo DOM cũ (ingest-result, query-form, qa-card) không còn."""
    body = client.get("/").text
    assert 'id="ingest-result"' not in body
    assert 'id="ingest-log"' not in body
    assert 'id="query-form"' not in body
    assert 'id="query-text"' not in body
    assert 'id="query-result"' not in body
    assert 'class="qa-card"' not in body
    assert 'class="quick-grid"' not in body
    assert 'id="ep-grid"' not in body


def test_old_selectors_removed_from_js(client):
    """Đảm bảo JS không còn query các selector cũ."""
    body = client.get("/static/workbench.js").text
    assert "$(\"#query-text\")" not in body
    assert "$(\"#query-form\")" not in body
    assert "$(\"#ingest-result\")" not in body
    assert "renderQueryResult" not in body
    # New endpoints phải có
    assert "/api/chat" in body
    assert "/api/ingest" in body
    assert "/api/state" in body
