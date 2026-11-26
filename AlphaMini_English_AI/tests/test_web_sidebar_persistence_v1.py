"""Regressions for centered close icon and persistent desktop sidebar across routes."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import pytest
from bs4 import BeautifulSoup
from src.web import routes_pages

ROOT = Path(__file__).resolve().parents[1]


def test_close_button_has_centered_svg_and_accessible_label():
    html = routes_pages.page_upload().body.decode("utf8")
    doc = BeautifulSoup(html, "html.parser")
    close = doc.select_one("#navDrawerClose")
    assert close is not None
    assert close.get("aria-label") == "Đóng menu điều hướng"
    assert close.select_one("svg[viewBox='0 0 24 24'] path") is not None
    assert close.get_text(strip=True) == ""  # no off-baseline × text
    css = (ROOT / "src/web/static/css/themes.css").read_text(encoding="utf8")
    assert ".workbench-drawer-close svg" in css
    assert "justify-content:center;" in css
    assert "align-items:center;" in css


def test_cross_page_desktop_open_state_is_preserved_until_user_closes():
    if not shutil.which("node"):
        pytest.skip("Node.js unavailable")
    js = (ROOT / "src/web/static/js/nav.js").read_text(encoding="utf8")
    code = r'''
const assert = require('node:assert/strict');
const vm = require('node:vm');
const JS = SOURCE;
const KEY = "alphamini.workspace.focus_sidebar_open";

function boot({focus=true, mobile=false, session=new Map()} = {}) {
  const events = {};
  const classes = new Set(["alpha-app", focus ? "page-focus" : "page-overview"]);
  const classList = {
    add(name) {classes.add(name)},
    remove(name) {classes.delete(name)},
    contains(name) {return classes.has(name)},
    toggle(name) {if(classes.has(name)){classes.delete(name);return false} classes.add(name);return true},
  };
  const button = {attrs:{},title:"",focus(){this.focusCalled=true},
    setAttribute(k,v){this.attrs[k]=v},
    addEventListener(k,fn){events['toggle:'+k]=fn}};
  const close = {addEventListener(k,fn){events['close:'+k]=fn}};
  const backdrop = {hidden:true,addEventListener(k,fn){events['backdrop:'+k]=fn}};
  const active = {focus(){this.focusCalled=true},setAttribute(){}};
  const link = {target:"",addEventListener(k,fn){events['link:'+k]=fn}};
  const aside = {inert:false,querySelector(){return active},querySelectorAll(){return [link]}};
  const window = {
    innerWidth:mobile ? 600 : 1200,
    sessionStorage: {
      getItem(k){return session.get(k)||null},
      setItem(k,v){session.set(k,v)},
    },
    addEventListener(k,fn){events['window:'+k]=fn},
  };
  const document = {
    body:{classList},
    getElementById(id) {
      return {navToggle:button,workspaceSidebar:aside,navBackdrop:backdrop,
              navDrawerClose:close}[id]||null
    },
    addEventListener(k,fn){events['document:'+k]=fn},
  };
  vm.runInNewContext(JS,{window,document,localStorage:{setItem(){} }});
  return {session,events,button,close,aside,backdrop,classes,window,link};
}

const session = new Map();
const upload = boot({focus:true,session});
assert.equal(upload.aside.inert,true);
upload.events['toggle:click']();
assert.equal(upload.classes.has('nav-open'),true);
assert.equal(upload.backdrop.hidden,true);
assert.equal(session.get(KEY),'1');
upload.events['link:click']();
assert.equal(upload.classes.has('nav-open'),true,'desktop link should NOT collapse');
const chat = boot({focus:true,session});
assert.equal(chat.classes.has('nav-open'),true,'new page should restore open sidebar');
assert.equal(chat.aside.inert,false);
assert.equal(chat.button.attrs['aria-expanded'],'true');
assert.equal(chat.backdrop.hidden,true);
chat.events['close:click']();
assert.equal(session.get(KEY),'0','explicit X should clear remembered open');
const status = boot({focus:true,session});
assert.equal(status.classes.has('nav-open'),false);
assert.equal(status.aside.inert,true);
status.events['toggle:click']();
assert.equal(session.get(KEY),'1');
status.events['document:keydown']({key:'Escape'});
assert.equal(session.get(KEY),'0');

const overviewSession = new Map();
const home = boot({focus:false,session:overviewSession});
assert.equal(home.aside.inert,false);
home.events['link:click']();
assert.equal(overviewSession.get(KEY),'1','navigate from overview opens sidebar on focus page');
const mapping = boot({focus:true,session:overviewSession});
assert.equal(mapping.classes.has('nav-open'),true);
assert.equal(mapping.aside.inert,false);

const mobileSession = new Map();
const mobile = boot({focus:true,mobile:true,session:mobileSession});
mobile.events['toggle:click']();
assert.equal(mobile.backdrop.hidden,false);
mobile.events['link:click']();
assert.equal(mobile.classes.has('nav-open'),false,'mobile menu must close on navigation');
assert.equal(mobile.backdrop.hidden,true);
const nextMobile = boot({focus:true,mobile:true,session:mobileSession});
assert.equal(nextMobile.classes.has('nav-open'),false);
assert.equal(nextMobile.aside.inert,true);
const anotherTab = boot({focus:true,session:new Map()});
assert.equal(anotherTab.classes.has('nav-open'),false,'sidebar preference stays in current tab');
console.log('CROSS_PAGE_SIDEBAR_PERSISTENCE_PASS');
'''
    result = subprocess.run(
        ["node", "-e", code.replace("SOURCE", json.dumps(js, ensure_ascii=False), 1)],
        cwd=ROOT, capture_output=True, text=True, encoding="utf8", timeout=15,
    )
    assert result.returncode == 0, result.stderr
    assert "CROSS_PAGE_SIDEBAR_PERSISTENCE_PASS" in result.stdout
