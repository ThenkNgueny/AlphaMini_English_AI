"""Robot Chat fullscreen-after-menu-collapse UI regression.

The native #navToggle is reparented into the AlphaMini avatar slot, so the
same accessible button works on desktop and mobile (no cloned controls).
Run installed headless Chrome against the actual repo CSS/JS stack and measure
DOM rectangles, class/ARIA state, and compositor placement in both themes.
"""
from __future__ import annotations

import html
import json
from pathlib import Path
import re
import subprocess
import tempfile

import pytest

ROOT=Path(__file__).resolve().parents[1]
CSS_NAMES=(
    "app.css", "chat-v2.css", "qa-markdown.css", "workbench-v4.css",
    "themes.css", "upload-compact.css", "upload-readable.css",
    "factcard.css", "robot-native.css", "robot-chat-simple.css",
    "sidebar-accordion.css", "student-experience.css",
    "robot-chat-focus.css", "chat-plain-answer.css",
)
BINARIES=(
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)
BROWSER=next((x for x in BINARIES if Path(x).is_file()),None)


def _run(mode="light",width=1480,height=900):
    if BROWSER is None:pytest.skip("Headless Chrome/Edge unavailable")
    css_links="".join(
        f'<link rel="stylesheet" href="{(ROOT/"src/web/static/css"/name).as_uri()}">'
        for name in CSS_NAMES
    )
    nav_js=(ROOT/"src/web/static/js/nav.js").as_uri()
    robot_nav_js=(ROOT/"src/web/static/js/robot-chat-navigation.js").as_uri()
    text=f"""<!doctype html><html lang="vi" data-theme="{mode}"><head>
<meta charset="utf-8">{css_links}</head>
<body class="alpha-app page-overview" data-page="robot_chat">
<div class="workbench-layout">
<aside class="workbench-sidebar" id="workspaceSidebar">
  <details class="workbench-sidebar-accordion" data-nav-group="robot" open>
    <summary class="workbench-nav-summary">Tương tác Robot</summary>
    <a class="workbench-nav-item active" href="/robot/chat">Chat với Robot</a>
  </details>
  <button id="navDrawerClose" type="button" class="workbench-drawer-close">×</button>
</aside>
<div class="workbench-nav-backdrop" id="navBackdrop" hidden></div>
<div class="workbench-main">
<header class="workbench-topbar">
 <div class="workbench-topbar-heading">
  <button type="button" class="workbench-mobile-toggle hamburger" id="navToggle"
     aria-label="Mở menu điều hướng" aria-expanded="false" aria-controls="workspaceSidebar">☰</button>
  <div class="workbench-breadcrumb"><strong>Chat với Robot</strong></div>
 </div>
 <div class="workbench-topbar-actions"><span>Không gian cục bộ</span></div>
</header>
<main class="container workbench-content" id="mainContent">
<section class="native-robot robot-chat-native"><div id="app" class="hidden settings-collapsed">
<section class="panel chat">
<header class="rb-chat-head">
 <div class="rb-chat-identity">
  <span class="rb-avatar"><img src="" alt="AlphaMini" width="39" height="39"></span>
  <div><h1>Học cùng AlphaMini</h1><p class="status">Phiên sẵn sàng</p></div>
 </div>
 <div class="rb-head-actions"><button id="toggleSettings">Chọn bài học</button></div>
</header>
<div class="rb-command-bar">Thiết bị đang dùng</div>
<div class="messages"><article class="msg"><strong>AlphaMini</strong>
<div class="rb-msg-text rb-workspace-answer">
<div class="qa-markdown"><h2>Từ vựng</h2><p>English vocabulary is readable.</p></div>
</div></article></div>
<form id="compose" class="compose"><textarea id="question">Hỏi AlphaMini</textarea></form>
</section></div></section>
</main></div></div>
<script src="{robot_nav_js}" defer></script>
<script src="{nav_js}" defer></script>
<output id="navResult"></output>
<script>
window.addEventListener("load",()=>{{
 const body=document.body;
 const toggle=document.getElementById("navToggle");
 const app=document.getElementById("app");
 const $=s=>document.querySelector(s);
 const rect=s=>{{const p=$(s).getBoundingClientRect();return {{x:p.x,y:p.y,w:p.width,h:p.height,bottom:p.bottom}};}};
 const snapshot=()=>({{
   mode:document.documentElement.dataset.theme,width:innerWidth,
   compact:body.classList.contains("robot-chat-compact-header"),
   collapsed:body.classList.contains("sidebar-collapsed"),
   open:body.classList.contains("nav-open"),
   aria:toggle.getAttribute("aria-expanded"),
   toggleInsideIdentity:toggle.parentNode===$(".rb-chat-identity"),
   toggleCount:document.querySelectorAll("#navToggle").length,
   avatarDisplay:getComputedStyle($(".rb-avatar")).display,
   topbarDisplay:getComputedStyle($(".workbench-topbar")).display,
   topbar:rect(".workbench-topbar"),
   chat:rect(".chat"),
   header:rect(".rb-chat-head"),
   toggle:rect("#navToggle"),
   composer:rect("#compose"),
   focusable:!toggle.disabled && getComputedStyle(toggle).display!=="none"
 }});
 app.classList.remove("hidden");
 setTimeout(()=>{{
    const initial=snapshot();
    toggle.click();
    setTimeout(()=>{{
      const afterClick=snapshot();
      toggle.click();
      setTimeout(()=>{{
        const afterBack=snapshot();
        document.querySelector("#navResult").textContent=
          JSON.stringify({{initial,afterClick,afterBack}});
      }},70);
    }},70);
 }},70);
}});
</script></body></html>"""
    with tempfile.TemporaryDirectory(prefix="alphamini-chat-focus-") as tmp:
        page=Path(tmp)/"check.html"
        page.write_text(text,encoding="utf-8")
        result=subprocess.run([
            BROWSER,"--headless=new","--no-first-run","--disable-gpu",
            "--disable-background-networking","--disable-extensions",
            "--no-default-browser-check","--hide-scrollbars",
            "--user-data-dir="+str(Path(tmp)/"profile"),
            "--window-size="+f"{width},{height}",
            "--virtual-time-budget=3200","--dump-dom",page.as_uri(),
        ],stdout=subprocess.PIPE,stderr=subprocess.PIPE,
          encoding="utf-8",errors="replace",timeout=38,check=True)
        match=re.search(r'<output id="navResult">([^<]+)</output>',
                        result.stdout)
        assert match,(result.stdout[-1400:],result.stderr[-450:])
        return json.loads(html.unescape(match.group(1)))


@pytest.mark.parametrize("mode",["light","dark"])
def test_desktop_collapsing_sidebar_moves_chat_top_and_hamburger_to_avatar(mode):
    report=_run(mode,width=1480)
    initial,collapsed,reopened=(report[key] for key in
                               ("initial","afterClick","afterBack"))
    assert initial["width"]>800,report
    assert not initial["compact"] and not initial["collapsed"]
    assert initial["topbarDisplay"]!="none"
    assert initial["toggleInsideIdentity"] is False
    assert collapsed["collapsed"] and collapsed["compact"]
    assert collapsed["topbarDisplay"]=="none"
    assert collapsed["toggleInsideIdentity"] is True
    assert collapsed["avatarDisplay"]=="none"
    assert collapsed["toggleCount"]==1
    assert collapsed["aria"]=="false"
    assert collapsed["chat"]["y"]<12,report
    assert collapsed["chat"]["y"]<initial["chat"]["y"]-45
    assert abs(collapsed["toggle"]["x"]-collapsed["header"]["x"])<42
    assert abs(collapsed["toggle"]["y"]-collapsed["header"]["y"])<24
    assert collapsed["toggle"]["w"]>=33
    assert collapsed["focusable"]
    assert collapsed["composer"]["bottom"]<=902
    assert not reopened["compact"] and not reopened["collapsed"]
    assert reopened["topbarDisplay"]!="none"
    assert reopened["toggleInsideIdentity"] is False
    assert reopened["avatarDisplay"]!="none"
    assert reopened["aria"]=="true"
    assert reopened["toggleCount"]==1


@pytest.mark.parametrize("mode",["light","dark"])
def test_mobile_has_avatar_slot_menu_with_drawer_open_close(mode):
    report=_run(mode,width=390,height=760)
    initial,opened,closed=(report[key] for key in
                           ("initial","afterClick","afterBack"))
    assert initial["width"]<=800,report
    assert initial["compact"] and initial["toggleInsideIdentity"]
    assert initial["topbarDisplay"]=="none"
    assert initial["chat"]["y"]<12
    assert initial["avatarDisplay"]=="none"
    assert initial["toggleCount"]==1
    assert not initial["open"]
    assert opened["open"] and opened["aria"]=="true"
    assert opened["compact"] and opened["toggleInsideIdentity"]
    assert not closed["open"] and closed["aria"]=="false"
    assert closed["compact"] and closed["toggleInsideIdentity"]
    assert closed["toggleCount"]==1
    assert closed["composer"]["bottom"]<=762


def test_changes_are_scoped_only_to_robot_chat():
    css=(ROOT/"src/web/static/css/robot-chat-focus.css").read_text("utf8")
    js=(ROOT/"src/web/static/js/robot-chat-navigation.js").read_text("utf8")
    html_text=(ROOT/"src/web/templates/robot_chat.html").read_text("utf8")
    assert 'body[data-page="robot_chat"].robot-chat-compact-header' in css
    assert "identity.insertBefore(toggle, avatar)" in js
    assert "originalParent.insertBefore(toggle, originalNextSibling)" in js
    assert 'document.body.dataset.page !== "robot_chat"' in js
    assert "robot-chat-navigation.js" in html_text
    assert "toggle.click(" not in js  # do not clone/forward events
