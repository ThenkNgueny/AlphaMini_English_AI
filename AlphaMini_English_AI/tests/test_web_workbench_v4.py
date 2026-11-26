"""Workbench V4 UI contract: DOM, accessibility, routing and client script syntax.

No network, PDF ingestion or Fuseki mutation required.
"""
from __future__ import annotations

from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
import shutil
import subprocess

import pytest

from src.web import routes_pages

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src/web/static"


class PageAudit(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.tags = []
        self.links = []
        self.attrs = []

    def handle_starttag(self, tag, items):
        attrs = dict(items)
        self.tags.append(tag)
        self.attrs.append((tag, attrs))
        if attrs.get("id"):
            self.ids.append(attrs["id"])
        if tag == "a":
            self.links.append(attrs.get("href", ""))


def parse(page):
    html = page().body.decode("utf-8")
    dom = PageAudit()
    dom.feed(html)
    duplicates = [key for key, count in Counter(dom.ids).items() if count > 1]
    assert not duplicates, f"Duplicate IDs: {duplicates}"
    assert "<main" in html and "</main>" in html
    assert "workbench-v4.css" in html
    assert "127.0.0.1:3030" in html
    assert "$nav_" not in html and "$asset_v" not in html
    assert "lang=\"vi\"" in html
    return dom, html


@pytest.mark.parametrize(
    "page",
    [
        routes_pages.index,
        routes_pages.page_chat,
        routes_pages.page_upload,
        routes_pages.page_mapping,
        routes_pages.page_status,
    ],
)
def test_all_pages_have_unique_ids_shared_navigation_and_main(page):
    dom, html = parse(page)
    assert {"workspaceSidebar", "navToggle", "navBackdrop", "fusekiStatus", "mainContent"} <= set(dom.ids)
    assert {"/", "/chat", "/upload", "/mapping", "/status"} <= set(dom.links)
    assert "/api/docs" in dom.links


def test_dashboard_uses_real_data_endpoints_not_fake_metrics():
    dom, html = parse(routes_pages.index)
    assert {"homeFusekiStatus", "homeDatasetCount", "homeUploadCount"} <= set(dom.ids)
    script = (STATIC / "js/dashboard.js").read_text(encoding="utf-8")
    for url in ("/api/fuseki/ping", "/api/chat/datasets", "/api/uploads?limit=20"):
        assert url in script


def test_chat_preserves_qa_source_picker_evidence_and_composer():
    dom, html = parse(routes_pages.page_chat)
    required = {
        "chatHistory", "chatForm", "chatInput", "chatBtn",
        "qaSourceMenu", "qaDatasetSelect", "qaGraphSelect",
        "qaSourceStatus", "qaSourceLabel", "qaConnectionDetail",
        "newSessionBtn", "qaRefreshDatasets",
        "chatInput", "chatBtn",
    }
    assert required <= set(dom.ids)
    suggestions = [attrs for tag, attrs in dom.attrs if attrs.get("data-prompt")]
    assert len(suggestions) >= 4
    assert 'type="submit"' in html
    assert "truy vấn" in html.lower()
    assert "/static/js/chat.js?v=" in html
    script = (STATIC / "js/chat.js").read_text(encoding="utf-8")
    assert 'evidenceRows' in script
    assert 'evidenceRows.length' in script
    assert 'facts.slice(0, 50)' not in script
    assert "api/chat/datasets" in script
    assert "api/chat/source?" in script


def test_upload_contract_and_accessible_errors():
    dom, html = parse(routes_pages.page_upload)
    assert {
        "uploadForm", "pdfFile", "pagesFrom", "pagesTo", "ocrBackend",
        "uploadBtn", "uploadFeedback", "jobCard", "timeline",
        "jobStatus", "recentUploads",
    } <= set(dom.ids)
    script = (STATIC / "js/upload.js").read_text(encoding="utf-8")
    for token in ("showFeedback", "is-dragover", "DataTransfer", "max", "200 * 1024 * 1024"):
        assert token in script or (token == "max" and 'max="200' not in html)
    assert "alert(" not in script
    assert "api/upload" in script
    assert 'type="file"' in html


def test_mapping_and_status_keep_active_api_contracts():
    ids, _ = parse(routes_pages.page_mapping)
    assert {"mapForm", "kind", "ident", "resultCard", "resultTable"} <= set(ids.ids)
    ids, _ = parse(routes_pages.page_status)
    assert {"fusekiPing", "fusekiLatency", "fusekiDataset", "fusekiEndpoint",
            "dbPath", "dbVersion", "dbTables", "graphTable",
            "jobTable", "reloadJobs"} <= set(ids.ids)


def test_responsive_mobile_sidebar_and_reduced_motion():
    css = (STATIC / "css/workbench-v4.css").read_text(encoding="utf-8")
    for token in (
        ".workbench-layout", ".workbench-sidebar", ".workbench-topbar",
        ".ai-chat-shell", "@media(max-width:800px)",
        "@media(max-width:540px)", "prefers-reduced-motion",
        "focus-visible",
    ):
        assert token in css
    script = (STATIC / "js/nav.js").read_text(encoding="utf-8")
    for token in ("aria-expanded", "navBackdrop", "Escape", "nav-open",
                  "sidebar-collapsed", "sidebar_collapsed"):
        assert token in script
    assert "body.sidebar-collapsed .workbench-layout" in css


def test_frontend_scripts_pass_node_syntax():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js not installed")
    files = [
        STATIC / "js/nav.js", STATIC / "js/fuseki-badge.js",
        STATIC / "js/dashboard.js", STATIC / "js/chat.js",
        STATIC / "js/upload.js", STATIC / "js/mapping.js",
        STATIC / "js/status.js",
    ]
    for file in files:
        result = subprocess.run([node, "--check", str(file)], capture_output=True, text=True)
        assert result.returncode == 0, f"{file.name}: {result.stderr}"
