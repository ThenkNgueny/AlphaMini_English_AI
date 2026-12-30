"""Robot chat focus layout: preserve all existing controls and test the
new compact, accessible chat/voice visual interaction without a physical robot.
"""
from html.parser import HTMLParser
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = (ROOT/"src/web/templates/robot_chat.html").read_text("utf8")
BASE = (ROOT/"src/web/templates/base.html").read_text("utf8")
CSS = (ROOT/"src/web/static/css/robot-chat-focus.css").read_text("utf8")
JS = (ROOT/"src/web/static/js/robot-chat.js").read_text("utf8")
VOICE = (ROOT/"src/web/static/js/robot-chat-voice-ui.js").read_text("utf8")


class Parser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids = []
        self.tags = []
        self.stack = []
        self.errors = []
        self.void = {"area","base","br","col","embed","hr","img","input",
                     "link","meta","param","source","track","wbr"}

    def handle_starttag(self, tag, attrs):
        props = dict(attrs)
        if props.get("id"):
            self.ids.append(props["id"])
        self.tags.append((tag, props))
        if tag not in self.void:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag not in self.stack:
            self.errors.append("Unexpected closing " + tag)
            return
        # Ensure layout nesting is balanced; browser HTML auto-fixes are risky.
        if self.stack[-1] != tag:
            self.errors.append("Misnested " + tag + " under " + self.stack[-1])
            return
        self.stack.pop()


def test_unique_elements_and_well_nested_html():
    p = Parser()
    p.feed(TEMPLATE)
    assert not p.errors, p.errors
    assert not p.stack, p.stack
    assert len(p.ids) == len(set(p.ids))


def test_focus_stylesheet_is_after_student_overrides_and_cache_busted():
    assert BASE.index("student-experience.css") < BASE.index("robot-chat-focus.css")
    assert 'robot-chat-focus.css?v=focus-room-20261209-2' in BASE
    assert 'robot-chat.js?v=no-study-session-20261222' in TEMPLATE
    assert 'robot-chat-voice-ui.js?reconnect=no-study-session-20261222' in TEMPLATE
    assert "body[data-page=\"robot_chat\"]" in CSS


def test_large_thread_collapsed_preview_and_compact_composer():
    for token in [
        ".rb-command-bar", ".rb-sim-summary", ".rb-voice-expanded",
        ".rb-voice-progress[hidden]", ".messages", "flex: 1 1 auto",
        ".rb-typing-dots", "@keyframes rb-dot-bounce",
        "@keyframes rb-orb-breathe", "@keyframes rb-stage-ripple",
        ".rb-browser-mic", "@media (max-width:650px)",
        "@media (prefers-reduced-motion:reduce)"
    ]:
        assert token in CSS
    assert '<details id="simulatorPanel"' in TEMPLATE
    assert '<summary class="rb-sim-summary"' in TEMPLATE
    assert 'id="progressSteps" hidden' in TEMPLATE
    assert "progress.hidden=!active" in JS
    assert "progress.dataset.mode" in JS
    assert "typingBubble()" in JS
    assert 'if(pending&&!pendingReview)root.append(typingBubble());' in JS
    assert 'root.append(pending,typing)' in JS
    assert 'id="robotDeviceOptions"' in TEMPLATE
    assert TEMPLATE.index('id="simulatorPanel"') < TEMPLATE.index('</aside>')
    assert TEMPLATE.index('id="robot"') > TEMPLATE.index('</aside>')  # Visible device toolbar is in Chat, not settings


def test_real_and_web_mode_controls_still_present():
    p = Parser()
    p.feed(TEMPLATE)
    expected = {
        "voiceProgress","progressTitle","progressClock","progressDetail",
        "captureProgress","progressSteps","robot","robotStatus","start",
        "stop","directListen","speak","asrFeedback","messages","compose",
        "question","send","chatError","simulatorPanel","simulatorText",
        "simulatorPlay","simulatorStop","simulatorVoice","simulatorRate",
        "browserMic","browserVoiceStage","browserVoiceTitle",
        "browserVoiceTranscript","browserVoiceStop","browserVoiceUse",
        "rbVoiceControls","toggleSettings","advancedSettings",
    }
    assert expected.issubset(set(p.ids))
    assert "robotPath(\"start\")" in JS
    assert "robotPath(\"listen-once\")" in JS
    assert "robotPath(\"stop\")" in JS
    assert "api(\"/api/robot/education/chat\"" in JS


def test_microphone_requires_consent_and_never_auto_sends():
    assert 'navigator.mediaDevices.getUserMedia' in VOICE
    assert '$("browserMic").addEventListener("click", () => continuous ? stop() : beginContinuous())' in VOICE
    assert 'getTracks().forEach(x => x.stop())' in VOICE
    assert 'window.AlphaMiniRobotVoiceUI' in VOICE
    assert 'window.AlphaMiniRobotFetch || fetch' in VOICE
    assert '/api/robot/education/browser-transcript' in VOICE
    assert 'credentials: "same-origin"' in VOICE
    assert 'field.dispatchEvent(new Event("input"' in VOICE
    assert 'requestSubmit(' not in VOICE
    assert 'SpeechRecognition' not in VOICE


def test_listening_animates_from_microphone_volume_not_fake_claims():
    assert 'event.inputBuffer.getChannelData(0)' in VOICE
    assert 'samples.reduce' in VOICE and 'Math.abs(b)' in VOICE
    assert 'bar.style.height' in VOICE
    assert 'r.node.onaudioprocess = null' in VOICE
    assert 'speak_education_answer' not in VOICE
