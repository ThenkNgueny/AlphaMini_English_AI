"""Simplified AlphaMini Chat native UI contract.

No live robot calls: verify stable JS bindings and responsive layout.
"""
from html.parser import HTMLParser
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "src/web/templates/robot_chat.html").read_text(encoding="utf-8")
JS = (ROOT / "src/web/static/js/robot-chat.js").read_text(encoding="utf-8")
CSS = (ROOT / "src/web/static/css/robot-chat-simple.css").read_text(encoding="utf-8")
BASE = (ROOT / "src/web/templates/base.html").read_text(encoding="utf-8")


class Elements(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids = []
        self.tags = []

    def handle_starttag(self, tag, attrs):
        props = dict(attrs)
        if props.get("id"):
            self.ids.append(props["id"])
        self.tags.append((tag, props))


def parse():
    result = Elements()
    result.feed(HTML)
    return result


def test_all_robot_chat_js_controls_exist_exactly_once():
    document = parse()
    ids = set(document.ids)
    assert len(ids) == len(document.ids), "Duplicate element IDs break chat controls"
    js_ids = set(re.findall(r'\$\("([a-zA-Z][a-zA-Z0-9]*)"\)', JS))
    missing = js_ids - ids
    assert not missing, f"JS references non-existent controls: {sorted(missing)}"
    expected = {
        "app", "login", "loginForm", "pin", "loginError",
        "robot", "robotStatus", "voiceHint", "refresh",
        "start", "directListen", "stop", "speak",
        "source", "grade", "gradeLabel",
        "apply", "asrLanguage", "reviewSpeech", "reset", "sideError",
        "messages", "state", "session", "toggleSettings",
        "voiceProgress", "captureProgress", "progressSteps",
        "progressTitle", "progressClock", "progressDetail",
        "compose", "question", "send", "chatError", "spokenPreview",
        "repeatSpeech", "speechDetails",
    }
    assert expected.issubset(ids)


def test_primary_controls_visible_outside_advanced_settings():
    html = HTML
    advanced_begin = html.index('<details class="rb-advanced"')
    advanced_end = html.index("</details>", advanced_begin)
    advanced = html[advanced_begin:advanced_end]
    assert all(f'id="{key}"' in advanced for key in ("reviewSpeech",))
    assert all(f'id="{key}"' not in advanced for key in ("robot", "start", "directListen", "stop", "speak", "question", "send"))
    # The current compact microphone picker lives in the composer.
    assert html.index('id="messages"') < html.index('id="start"') < html.index('id="send"')
    assert html.index('id="robot"') < html.index('id="messages"')
    assert html.index('id="send"') > html.index('id="messages"')


def test_first_visit_robot_autoselection_respects_user_choice():
    assert "hasDevicePreference" in JS
    assert 'if(!hasDevicePreference&&rid==="web")' in JS
    assert 'rows.find(device=>device.connected===true)' in JS
    assert "rememberDevice()" in JS
    assert 'robotPath("start")' in JS
    assert 'robotPath("listen-once")' in JS
    assert 'robotPath("stop")' in JS


def test_layout_has_no_fixed_voice_countdown_and_works_on_mobile():
    document = parse()
    assert "listenSeconds" not in document.ids
    assert 'id="advancedSettings"' in HTML
    assert 'id="robot"' in HTML
    assert 'robot-chat-simple.css?v=studio-simplified-20261208' in BASE
    assert 'robot-chat.js?v=no-study-session-20261222' in HTML
    assert '@container (max-width:780px)' in CSS
    assert '@container (max-width:510px)' in CSS
    assert '.robot-chat-native .rb-voice-toolbar' in CSS
    assert '.robot-chat-native .rb-spoken-details' in CSS
    assert 'const continuous=a.capture_mode==="continuous"' in JS


def test_no_inert_controls_and_keyboard_accessible():
    document = parse()
    buttons = [props for tag, props in document.tags if tag == "button"]
    assert buttons
    assert all(props.get("id") or props.get("type") == "submit" for props in buttons)
    assert any(props.get("id") == "send" and props.get("type") == "submit" for props in buttons)
    assert any(tag == "details" and props.get("id") == "advancedSettings"
               for tag, props in document.tags)
    assert 'role="status"' in HTML
    assert 'aria-live="polite"' in HTML
