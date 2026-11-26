"""Regression checks for refined AlphaMini theme switch and 3-way persistence."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import pytest
from src.web import routes_pages

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src/web/static"
PAGES = (routes_pages.index, routes_pages.page_chat, routes_pages.page_upload,
         routes_pages.page_mapping, routes_pages.page_status)


@pytest.mark.parametrize("page", PAGES)
def test_theme_slider_and_auto_button_on_all_pages(page):
    html = page().body.decode("utf8")
    assert 'id="themeSystemBtn"' in html
    assert 'id="themeToggle"' in html
    assert 'role="switch"' in html and 'aria-checked="false"' in html
    assert 'aria-pressed="true"' in html
    assert 'id="themeModeDescription"' in html
    assert 'Tự động' in html
    assert 'id="themeSelect"' not in html
    assert "<option" not in html or 'id="themeSelect"' not in html
    assert '/static/css/themes.css?v=' in html
    assert '/static/js/theme.js?v=' in html
    assert html.index('workbench-v4.css') < html.index('themes.css')
    assert html.index('dataset.theme') < html.index('</head>')


def test_palette_covers_chat_fuseki_ollama_and_keyboard_access():
    css = (STATIC / 'css/themes.css').read_text(encoding='utf8')
    for token in ('html[data-theme="light"]', 'html[data-theme="dark"]',
                  '.ai-chat-thread', '.ai-chat-composer', '.ai-source-panel',
                  '.ai-ollama-status', '.ai-chat-confirm', '.ai-chat-bottom',
                  '.workbench-topbar', '.workbench-sidebar'):
        assert token in css
    assert '.theme-switch-thumb' in css
    assert '.theme-switch[aria-checked="true"]' in css
    assert '.theme-auto-button[aria-pressed="true"]' in css
    assert 'prefers-reduced-motion' in css
    assert 'focus-visible' in css
    assert '@media(max-width:690px)' in css
    assert '.workbench-theme-control select' not in css


def test_slider_manual_auto_media_storage_and_screen_reader_semantics():
    if not shutil.which('node'):
        pytest.skip('Node is not available')
    js = (STATIC / 'js/theme.js').read_text(encoding='utf8')
    harness = r'''
const vm = require('node:vm');
const assert = require('node:assert/strict');
const js = SOURCE;
const storage = new Map();
const listeners = {};
function button(prefix) {
  const attrs = {};
  return {
    title: '',
    attrs,
    addEventListener: (name, fn) => { listeners[prefix + ':' + name] = fn; },
    setAttribute: (name, val) => { attrs[name] = val; }
  };
}
const toggle = button('toggle'), auto = button('auto');
const description = {textContent: ''};
const meta = {content: ''};
const root = {dataset:{}, style:{}};
const media = {matches: false, addEventListener: (name, fn) => {listeners['media:' + name] = fn;}};
const context = {
  document: {
    documentElement: root,
    getElementById: id => ({themeToggle: toggle, themeSystemBtn: auto, themeModeDescription: description})[id] || null,
    querySelector: selector => selector === 'meta[name="theme-color"]' ? meta : null
  },
  window: {
    matchMedia: () => media,
    localStorage: {
      getItem: key => storage.get(key) || null,
      setItem: (key, val) => {storage.set(key, val);}
    },
    addEventListener: (name, fn) => {listeners['window:' + name] = fn;}
  }
};
vm.runInNewContext(js, context);
assert.equal(root.dataset.themePreference, 'system');
assert.equal(root.dataset.theme, 'light');
assert.equal(toggle.attrs['aria-checked'], 'false');
assert.equal(auto.attrs['aria-pressed'], 'true');
assert.match(description.textContent, /trình duyệt/);
media.matches = true;
listeners['media:change']();
assert.equal(root.dataset.theme, 'dark');
assert.equal(toggle.attrs['aria-checked'], 'true');
listeners['toggle:click']();
assert.equal(root.dataset.theme, 'light');
assert.equal(storage.get('alphamini.ui.theme'), 'light');
assert.equal(auto.attrs['aria-pressed'], 'false');
media.matches = false;
listeners['media:change']();
assert.equal(root.dataset.theme, 'light');
listeners['toggle:click']();
assert.equal(root.dataset.theme, 'dark');
assert.equal(storage.get('alphamini.ui.theme'), 'dark');
assert.equal(root.style.colorScheme, 'dark');
assert.equal(meta.content, '#111a2a');
assert.equal(toggle.attrs['aria-checked'], 'true');
listeners['auto:click']();
assert.equal(root.dataset.themePreference, 'system');
assert.equal(auto.attrs['aria-pressed'], 'true');
assert.equal(root.dataset.theme, 'light');
media.matches = true;
listeners['media:change']();
assert.equal(root.dataset.theme, 'dark');
storage.set('alphamini.ui.theme', 'light');
listeners['window:storage']({key:'alphamini.ui.theme'});
assert.equal(root.dataset.theme, 'light');
assert.equal(toggle.attrs['aria-label'], 'Bật chế độ tối');
assert.equal(auto.attrs['aria-pressed'], 'false');
storage.set('alphamini.ui.theme', 'garbage');
listeners['window:storage']({key:'alphamini.ui.theme'});
assert.equal(root.dataset.themePreference, 'system');
console.log('THREE_THEME_SWITCH_MODES_PASS');
'''
    code = harness.replace('SOURCE', json.dumps(js, ensure_ascii=False), 1)
    result = subprocess.run(['node', '-e', code], cwd=ROOT, capture_output=True,
                            text=True, encoding='utf8', timeout=15)
    assert result.returncode == 0, result.stderr
    assert 'THREE_THEME_SWITCH_MODES_PASS' in result.stdout
