"""Regression suite for user-configured Action Hotkeys on Control.

The tests exercise generated HTML, CSS, source/JS syntax, source regeneration,
and a Node fake-DOM runtime. No robot hardware/network commands are sent.
"""
from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
import re
import shutil
import subprocess
import sys
import unittest

ROOT=Path(__file__).resolve().parents[2]
FRONT=ROOT/"frontend"
SOURCE=FRONT/"action-hotkeys.js"
CONTROL=FRONT/"control.html"
PAGES=("index","control","assistant","camera","listening","system")


class Doc(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids=[]
    def handle_starttag(self,tag,attrs):
        attributes=dict(attrs)
        if "id" in attributes:self.ids.append(attributes["id"])


class ActionHotkeyTests(unittest.TestCase):
    def test_control_has_keyboard_customizer_near_action_catalog(self):
        s=CONTROL.read_text(encoding="utf-8")
        html=Doc();html.feed(s)
        for required in (
            "hkManager","hkEnabled","hkEnabledLabel","hkSummaryCount",
            "hkActionFilter","hkActionSelect","hkCapture","hkMessage",
            "hkClearAll","hkBindingList","actionGrid","actionBox"
        ):
            with self.subTest(required=required):
                self.assertEqual(html.ids.count(required),1,required)
        self.assertLess(s.index('id="hkManager"'),s.index('id="actionGrid"'))
        self.assertIn("Gán phím tắt cho hành động",s)
        self.assertIn('id="alphamini-hotkeys-js"',s)
        self.assertEqual(s.count("<!-- BEGIN AlphaMini Action Hotkeys -->"),1)
        self.assertEqual(s.count("<!-- END AlphaMini Action Hotkeys -->"),1)
        self.assertEqual(s.count("<!-- BEGIN AlphaMini Action Hotkeys Runtime -->"),1)
        self.assertEqual(s.count("<!-- END AlphaMini Action Hotkeys Runtime -->"),1)

    def test_other_pages_unaffected_and_no_shortcut_runtime(self):
        for page in PAGES:
            text=(FRONT/(page+".html")).read_text(encoding="utf-8")
            if page=="control":continue
            with self.subTest(page=page):
                self.assertNotIn('id="hkManager"',text)
                self.assertNotIn('id="alphamini-hotkeys-js"',text)

    def test_key_capture_and_action_dispatch_use_existing_sdk_flow(self):
        s=SOURCE.read_text(encoding="utf-8")
        for marker in (
            "storageKey = ", "localStorage.getItem(storageKey)",
            "localStorage.setItem(storageKey",
            '["KeyW","KeyA","KeyS","KeyD"]',
            "const validCode = code",
            "captureKey(event)", "finishCapture()",
            'document.addEventListener("keydown",captureKey,true)',
            'document.addEventListener("keydown",shortcutKey,true)',
            "event.isComposing", "event.repeat",
            "event.ctrlKey", "event.altKey", "event.metaKey", "event.shiftKey",
            "document.hidden", "selected()",
            "playAction(binding.command", "state.lastSent<1000",
            'state.enabled=false', "state.enabled=true;", "renderBadges()",
        ):
            self.assertIn(marker,s,marker)
        self.assertNotIn("innerHTML",s)
        self.assertNotIn('fetch(',s)
        self.assertNotIn('new WebSocket(',s)
        self.assertNotIn('new EventSource(',s)
        self.assertNotIn("broadcast(",s)
        self.assertNotIn('stopAll(',s)
        self.assertNotIn("eval(",s)

    def test_action_shortcuts_do_not_override_movement(self):
        s=SOURCE.read_text(encoding="utf-8")
        self.assertIn('reserved = new Set(["KeyW","KeyA","KeyS","KeyD"])',s)
        self.assertIn('Digit[0-9]|Numpad[0-9]',s)
        self.assertIn('event.key==="Escape"',s)
        self.assertIn("keyLabel(binding.key)",s)
        self.assertNotIn('ArrowUp',s)
        self.assertNotIn('ArrowDown',s)
        control=CONTROL.read_text(encoding="utf-8")
        self.assertIn("No robot target selected",control)
        self.assertIn("if(e.defaultPrevented||e.ctrlKey||e.altKey||e.metaKey||e.shiftKey||e.isComposing||document.hidden)return;",control)
        self.assertIn("if(document.querySelector('[aria-modal=\"true\"]:not(.hidden)'))return;",control)

    def test_dntu_visual_accessibility_responsive(self):
        css=(FRONT/"action-hotkeys.css").read_text(encoding="utf-8")
        for rule in (
            '#AB1F24','#36348E','.hk-manager','.hk-editor',
            '.hk-bindings','.hk-capture','.hk-switch',
            '.hk-message.error','focus-visible',
            '@media(max-width:620px)','prefers-reduced-motion'
        ):
            self.assertIn(rule,css,rule)
        self.assertNotIn("gradient(",css)
        s=CONTROL.read_text(encoding="utf-8")
        self.assertIn('role="status" aria-live="polite"',s)
        self.assertIn('aria-label="Bật điều khiển bằng phím tắt"',s)
        self.assertIn('<summary class="hk-summary">',s)

    def test_generator_uses_single_source_and_is_idempotent(self):
        generator=(ROOT/"tools"/"apply_premium_ui.py").read_text(encoding="utf-8")
        for source in ("action-hotkeys.js","action-hotkeys.html",
                       "action-hotkeys.css","HOTKEY_PANEL","HOTKEY_SCRIPT"):
            self.assertIn(source,generator)
        originals={page:(FRONT/(page+".html")).read_bytes() for page in PAGES}
        p=subprocess.run([sys.executable,str(ROOT/"tools"/"apply_premium_ui.py")],
                         capture_output=True,text=True,timeout=30)
        self.assertEqual(p.returncode,0,p.stderr[-1800:])
        for page in PAGES:
            with self.subTest(page=page):
                self.assertEqual((FRONT/(page+".html")).read_bytes(),originals[page])

    def test_runtime_node_full_keyboard_behavior(self):
        node=shutil.which("node")
        if node is None:self.skipTest("Node not installed")
        test=ROOT/"tests"/"smoke"/"test_action_hotkeys_node.js"
        proc=subprocess.run([node,str(test)],capture_output=True,text=True,timeout=25)
        self.assertEqual(proc.returncode,0,proc.stderr[-2000:])
        self.assertIn("ACTION_HOTKEYS_BEHAVIOR_PASS",proc.stdout)
        self.assertIn("selectedRobots: 2",proc.stdout)

    def test_runtime_node_syntax_and_inline_js(self):
        node=shutil.which("node")
        if node is None:self.skipTest("Node not installed")
        proc=subprocess.run([node,"--check",str(SOURCE)],
                            capture_output=True,text=True,timeout=15)
        self.assertEqual(proc.returncode,0,proc.stderr)

if __name__=="__main__":
    unittest.main(verbosity=2)
