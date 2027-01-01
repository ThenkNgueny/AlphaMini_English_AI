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
    asset_v = "cloud-ai-manager-20261209"
    nav_map = dict.fromkeys(("home","upload","chat","mapping","status","llm","library","robot","robot_chat","robot_control","robot_listening","pronunciation","robot_system","review_quiz","review_game"), "")
    nav_map[nav_active] = "active"
    nav = {f"nav_{key}": value for key, value in nav_map.items()}
    learner = nav_active == "robot_chat"
    # Every application page must use the same full navigation menu.
    # The former robot_chat_sidebar_navigation.html isolated Robot Chat and
    # hid other workspace functions when a user opened /robot/chat.
    sidebar_navigation = templates.render("workspace_sidebar_navigation.html", **nav)
    html = templates.render(
        "base.html",
        title=title,
        page_layout="page-overview" if nav_active in {"home","library","llm"} or nav_active.startswith("robot") or nav_active.startswith("review") else "page-focus",
        page_key=nav_active,
        sidebar_home="/",
        sidebar_home_label="AlphaMini English AI — Trang chủ",
        sidebar_navigation=sidebar_navigation,
        sidebar_health=templates.render("workspace_sidebar_health.html"),
        topbar_shortcut=templates.render("workspace_topbar_shortcut.html"),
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
        title="Trang chủ",
        headline="AlphaMini English AI",
        subhead="Upload sách giáo khoa, hỏi đáp bằng tiếng Việt, tra cứu mapping.",
    )


@router.get("/upload", response_class=HTMLResponse)
def page_upload() -> HTMLResponse:
    return _page("upload.html", nav_active="upload", title="Thêm tài liệu")


@router.get("/chat", response_class=HTMLResponse)
def page_chat() -> HTMLResponse:
    return _page("chat.html", nav_active="chat", title="Hỏi bài")


@router.get("/mapping", response_class=HTMLResponse)
def page_mapping() -> HTMLResponse:
    return _page("mapping.html", nav_active="mapping", title="Tra cứu sách")


@router.get("/status", response_class=HTMLResponse)
def page_status() -> HTMLResponse:
    return _page("status.html", nav_active="status", title="Trạng thái")

# All robot pages render native Core templates, never an external frame.
_ROBOT_PAGES = {
    "robot": ("Kết nối Robot", "robot_connect.html"),
    "robot_chat": ("Chat với Robot", "robot_chat.html"),
    "robot_control": ("Điều khiển Robot", "robot_control.html"),
    "robot_listening": ("Luyện nghe", "robot_listening.html"),
    "robot_system": ("Trạng thái Robot", "robot_system.html"),
}
def _robot_page(key: str) -> HTMLResponse:
    title, template = _ROBOT_PAGES[key]
    return _page(template, nav_active=key, title=title)
@router.get("/robot", response_class=HTMLResponse)
def robot_connect(): return _robot_page("robot")
@router.get("/robot/chat", response_class=HTMLResponse)
def robot_chat():
    # Restore the existing workspace shell: it owns the original hamburger
    # and expandable sidebar. Do not replace it with a separate robot shell.
    return _page("robot_chat.html", nav_active="robot_chat",
                 title="Học cùng AlphaMini")

@router.get("/robot/control", response_class=HTMLResponse)
def robot_control(): return _robot_page("robot_control")
@router.get("/robot/listening", response_class=HTMLResponse)
def robot_listening(): return _robot_page("robot_listening")
@router.get("/robot/system", response_class=HTMLResponse)
def robot_system(): return _robot_page("robot_system")

@router.get("/library", response_class=HTMLResponse)
def page_library():
    return _page("library.html", nav_active="library", title="Thư viện tài liệu")


@router.get("/llm", response_class=HTMLResponse)
def page_llm():
    return _page("llm.html", nav_active="llm", title="Quản lý trợ lý")


@router.get("/review", response_class=HTMLResponse)
@router.get("/review/quiz", response_class=HTMLResponse)
def review_quiz_page():
    return _page("review_quiz.html", nav_active="review_quiz", title="Ôn tập · Kiểm tra")


@router.get("/review/game", response_class=HTMLResponse)
def review_game_page():
    return _page("review_game.html", nav_active="review_game", title="Ôn tập · Trò chơi")
