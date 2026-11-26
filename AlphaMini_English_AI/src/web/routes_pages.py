"""HTML page routes — Phase 11.3.

Mỗi page route là GET không tham số. Tất cả đều render ``base.html`` với
``content`` block chứa page-specific markup.
"""
from __future__ import annotations

# PYTHONPATH guard
from . import _path  # noqa: F401

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from . import templates

router = APIRouter()


def _page(page_template: str, *, nav_active: str, title: str, **ctx: object) -> HTMLResponse:
    """Render ``base.html`` với content = render(page_template, **ctx)."""
    content = templates.render(page_template, **ctx)
    asset_v = "kb-rag-compact-toggles-20261120"
    nav_map = {"home": "", "upload": "", "chat": "", "mapping": "", "status": ""}
    nav_map[nav_active] = "active"
    html = templates.render(
        "base.html",
        title=title,
        page_layout="page-overview" if nav_active == "home" else "page-focus",
        page_key=nav_active,
        nav_home=nav_map["home"],
        nav_upload=nav_map["upload"],
        nav_chat=nav_map["chat"],
        nav_mapping=nav_map["mapping"],
        nav_status=nav_map["status"],
        app_version="0.11.0",
        asset_v=asset_v,
        content=content,
    )
    return HTMLResponse(html)


@router.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    """Trang chủ — redirect về /upload bằng render trang landing."""
    return _page(
        "index.html",
        nav_active="home",
        title="Tổng quan",
        headline="AlphaMini English AI",
        subhead="Upload sách giáo khoa, hỏi đáp bằng tiếng Việt, tra cứu mapping.",
    )


@router.get("/upload", response_class=HTMLResponse)
def page_upload() -> HTMLResponse:
    return _page("upload.html", nav_active="upload", title="Upload PDF")


@router.get("/chat", response_class=HTMLResponse)
def page_chat() -> HTMLResponse:
    return _page("chat.html", nav_active="chat", title="Chat NLP")


@router.get("/mapping", response_class=HTMLResponse)
def page_mapping() -> HTMLResponse:
    return _page("mapping.html", nav_active="mapping", title="Tra cứu sách")


@router.get("/status", response_class=HTMLResponse)
def page_status() -> HTMLResponse:
    return _page("status.html", nav_active="status", title="Trạng thái")
