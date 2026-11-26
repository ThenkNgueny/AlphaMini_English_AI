"""Route-specific AlphaMini navigation: overview bars vs focused drawer."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import pytest
from bs4 import BeautifulSoup
from src.web import routes_pages

ROOT = Path(__file__).resolve().parents[1]
CSS = (ROOT / "src/web/static/css/themes.css").read_text(encoding="utf8")
NAV = (ROOT / "src/web/static/js/nav.js").read_text(encoding="utf8")

ROUTES = [
    (routes_pages.index, "page-overview", "home"),
    (routes_pages.page_chat, "page-focus", "chat"),
    (routes_pages.page_upload, "page-focus", "upload"),
    (routes_pages.page_mapping, "page-focus", "mapping"),
    (routes_pages.page_status, "page-focus", "status"),
]


@pytest.mark.parametrize("route,expected_layout,expected_page", ROUTES)
def test_page_specific_layout_without_duplicate_sidebars(route, expected_layout, expected_page):
    document = BeautifulSoup(route().body.decode("utf8"), "html.parser")
    body = document.select_one("body.alpha-app")
    assert expected_layout in body.get("class", [])
    assert body["data-page"] == expected_page
    assert len(document.select("#workspaceSidebar")) == 1
    assert len(document.select("#navToggle[aria-controls='workspaceSidebar']")) == 1
    assert len(document.select("#navBackdrop[hidden]")) == 1
    assert len(document.select("#navDrawerClose")) == 1
    assert len(document.select(".workbench-topbar")) == 1
    assert "kb-rag-compact-toggles-20261120" in str(document)


def test_navigation_is_persistent_only_overview_and_drawer_other_pages():
    for selector in (
        "body.page-focus .workbench-layout",
        "body.page-focus .workbench-sidebar",
        "body.page-focus.nav-open .workbench-sidebar",
        "body.page-focus .workbench-topbar",
        "body.page-focus .workbench-breadcrumb",
        "body.page-focus .workbench-topbar-actions",
        "body.page-focus .workbench-content .ai-chat-header",
        "body.page-focus .workbench-nav-backdrop:not([hidden])",
    ):
        assert selector in CSS, selector
    assert "body.page-focus .workbench-sidebar-theme" in CSS
    assert "body.page-focus .sidebar-theme-options" in CSS
    assert "body.page-focus .workbench-drawer-close" in CSS
    assert "body.page-overview" in CSS
    assert "height:100dvh;" in CSS
    assert "@media (min-width:801px)" in CSS
    assert "body.page-focus.nav-open .workbench-layout" in CSS
    assert "grid-template-columns:246px minmax(0,1fr);" in CSS
    assert "body.page-focus.nav-open .workbench-topbar" in CSS


@pytest.mark.parametrize("page", ["page_chat", "page_upload", "page_mapping", "page_status"])
def test_all_focus_routes_retain_theme_options_inside_drawer(page):
    document = BeautifulSoup(getattr(routes_pages, page)().body.decode("utf8"), "html.parser")
    options = document.select(".workbench-sidebar-theme [data-theme-choice]")
    assert [b["data-theme-choice"] for b in options] == ["system", "light", "dark"]
    assert [b["aria-pressed"] for b in options] == ["true", "false", "false"]


def test_navigation_behaviour_node_vm():
    if not shutil.which("node"):
        pytest.skip("Node.js missing")
    harness = r'''
const vm = require("node:vm");
const assert = require("node:assert/strict");
const source = SOURCE;

function runScenario(focus, mobile) {
  const classes = new Set(["alpha-app", focus ? "page-focus" : "page-overview"]);
  const classList = {
    add: c => classes.add(c),
    remove: c => classes.delete(c),
    contains: c => classes.has(c),
    toggle: c => { if (classes.has(c)) { classes.delete(c); return false; } classes.add(c); return true; },
  };
  const handlers = {};
  function makeButton(name) {
    const attrs = {}, btn = {attrs, title:"", focusCalled:false,
      setAttribute: (k,v) => attrs[k] = v,
      addEventListener: (k,fn) => handlers[name + ":" + k] = fn,
      focus: () => { btn.focusCalled = true; }
    };
    return btn;
  }
  const button = makeButton("toggle");
  const close = makeButton("close");
  const backdrop = {hidden: true, addEventListener:(k,fn)=>handlers["backdrop:"+k]=fn};
  const active = {attrs:{},focusCalled:false,setAttribute(k,v){this.attrs[k]=v;},
                  focus(){this.focusCalled=true;}};
  const aside = {
    inert:false,
    querySelector: selector => selector.includes(".workbench-nav-item") ? active : null,
    querySelectorAll: () => [{addEventListener:(k,fn)=>handlers["link:"+k]=fn}]
  };
  const window = {
    innerWidth: mobile ? 600 : 1200,
    addEventListener: (k,fn) => handlers["window:"+k] = fn
  };
  const document = {
    body:{classList},
    getElementById: id => ({navToggle:button,workspaceSidebar:aside,
                             navBackdrop:backdrop,navDrawerClose:close})[id] || null,
    addEventListener:(k,fn) => handlers["document:"+k] = fn,
  };
  const storage = new Map();
  const ctx = {window,document,localStorage:{setItem:(k,v)=>storage.set(k,v)}};
  vm.runInNewContext(source,ctx);
  assert.equal(aside.inert,focus || mobile);
  assert.equal(button.attrs["aria-expanded"], focus || mobile ? "false" : "true");
  if (focus || mobile) {
    handlers["toggle:click"]();
    assert.equal(classes.has("nav-open"),true);
    assert.equal(aside.inert,false);
    assert.equal(backdrop.hidden,!mobile);
    assert.equal(button.attrs["aria-expanded"],"true");
    handlers["document:keydown"]({key:"Escape"});
    assert.equal(classes.has("nav-open"),false);
    assert.equal(aside.inert,true);
    assert.equal(backdrop.hidden,true);
    assert.equal(button.focusCalled,true);
    handlers["toggle:click"]();
    handlers["backdrop:click"]();
    assert.equal(classes.has("nav-open"),false);
    handlers["toggle:click"]();
    handlers["close:click"]();
    assert.equal(classes.has("nav-open"),false);
    handlers["toggle:click"]();
    handlers["link:click"]();
    assert.equal(classes.has("nav-open"),!mobile);
    handlers["toggle:click"]();
    window.innerWidth = 1200;
    handlers["window:resize"]();
    assert.equal(classes.has("nav-open"),false);
    if (focus) assert.equal(aside.inert,true);
  } else {
    assert.equal(classes.has("sidebar-collapsed"),false);
    handlers["toggle:click"]();
    assert.equal(classes.has("sidebar-collapsed"),true);
    assert.equal(aside.inert,true);
    assert.equal(classes.has("nav-open"),false);
    handlers["toggle:click"]();
    assert.equal(classes.has("sidebar-collapsed"),false);
    assert.equal(aside.inert,false);
  }
}
runScenario(false,false);
runScenario(true,false);
runScenario(false,true);
runScenario(true,true);
console.log("OVERVIEW_AND_FOCUS_DRAWER_PASS");
'''
    r = subprocess.run(
        ["node", "-e", harness.replace("SOURCE",json.dumps(NAV,ensure_ascii=False),1)],
        cwd=ROOT,capture_output=True,text=True,encoding="utf8",timeout=15,
    )
    assert r.returncode == 0, r.stderr
    assert "OVERVIEW_AND_FOCUS_DRAWER_PASS" in r.stdout
