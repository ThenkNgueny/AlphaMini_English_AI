"""Portable regression tests for Smart ASR profile UI and robot capture timing.

These tests extract the recording controller from the real worker with AST so
they do not import the Windows-only robot SDK, change robot state, or need Wi-Fi.
"""
from __future__ import annotations

import ast
from html.parser import HTMLParser
from pathlib import Path
import sys
import threading
import types
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
WORKER = ROOT / "backend" / "workers" / "windows_alpha_worker.py"
BRIDGE = ROOT / "backend" / "bridge.py"
HTML = ROOT / "frontend" / "assistant.html"


class _Inputs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get("id"):
            self.ids[attrs["id"]] = tag


class FakeClock:
    def __init__(self):
        self.now = 100.0
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def record_probe(recording_ack_seconds=0.0):
    parsed = ast.parse(WORKER.read_text(encoding="utf-8"))
    fn = next(
        node for node in parsed.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == "record_robot_audio_probe"
    )
    clock = FakeClock()
    sent = []

    class Start:
        def __init__(self, is_serial, time_limit):
            self.limit = time_limit

        def execute(self):
            return ("start", self.limit)

    class Stop:
        def __init__(self, is_serial):
            pass

        def execute(self):
            return ("stop",)

    def run(api_request, timeout):
        sent.append(api_request)
        if api_request[0] == "start":
            clock.now += recording_ack_seconds
            return "success", types.SimpleNamespace(
                id="fake-record-id", isSuccess=True, resultCode=0
            )
        return "success", types.SimpleNamespace(isSuccess=True)

    sound = types.ModuleType("mini.apis.api_sound")
    sound.RobotAudioStartRecord = Start
    sound.RobotAudioStopRecord = Stop
    base = types.ModuleType("mini.apis.base_api")
    base.MiniApiResultType = types.SimpleNamespace(Success="success")
    mini = types.ModuleType("mini")
    mini.__path__ = []
    apis = types.ModuleType("mini.apis")
    apis.__path__ = []
    ns = {
        "_require_connected_robot": lambda: True,
        "run": run,
        "time": clock,
        "speech_lock": threading.Lock(),
        "_protobuf_field": lambda response, key, default: getattr(response, key, default),
    }
    code = compile(ast.Module(body=[fn], type_ignores=[]), str(WORKER), "exec")
    exec(code, ns)
    with patch.dict(sys.modules, {
        "mini": mini, "mini.apis": apis,
        "mini.apis.api_sound": sound, "mini.apis.base_api": base,
    }):
        result = ns["record_robot_audio_probe"](5000)
    return result, clock, sent


class SmartASRSystemTests(unittest.TestCase):
    def test_start_ack_does_not_truncate_recording(self):
        result, clock, sent = record_probe(0)
        self.assertTrue(result["ok"])
        self.assertEqual(sent[0][0], "start")
        self.assertEqual(sent[1][0], "stop")
        self.assertAlmostEqual(sum(clock.sleeps), 5.0)
        self.assertGreaterEqual(result["wall_elapsed"], 5.0)

    def test_sdk_recording_wait_is_not_applied_twice(self):
        result, clock, sent = record_probe(5.0)
        self.assertTrue(result["ok"])
        self.assertEqual(clock.sleeps, [])
        self.assertEqual(sent[-1][0], "stop")
        self.assertAlmostEqual(result["wall_elapsed"], 5.0)

    def test_profile_fields_round_trip_in_frontend_and_bridge(self):
        html = HTML.read_text(encoding="utf-8")
        parser = _Inputs()
        parser.feed(html)
        for name in ("asrLanguage", "asrLessonMode", "asrVocabulary"):
            self.assertIn(name, parser.ids)
            self.assertTrue("config.asr_" in html, "ASR fields missing from config load")
        bridge = BRIDGE.read_text(encoding="utf-8")
        self.assertTrue('"language": asr_language' in bridge, "bridge must pass language")
        self.assertTrue('"lesson_mode": lesson_mode' in bridge, "bridge must pass lesson_mode")
        self.assertTrue('"hotwords": vocabulary if lesson_mode' in bridge, "bridge must pass hotwords")

    def test_ui_inline_javascript_parses(self):
        import shutil
        import subprocess
        import tempfile
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js is optional for smoke tests")
        html = HTML.read_text(encoding="utf-8")
        self.assertIn("<script>", html)
        js = html.split("<script>", 1)[1].split("</script>", 1)[0]
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "assistant-inline.js"
            src.write_text(js, encoding="utf-8")
            result = subprocess.run([node, "--check", str(src)], capture_output=True, text=True, timeout=12)
        self.assertEqual(result.returncode, 0, result.stderr[:1000])

    def test_wer_evaluator_uses_unicode_and_no_network(self):
        import importlib.util
        import tempfile
        source = ROOT / "tools" / "asr_evaluate.py"
        spec = importlib.util.spec_from_file_location("asr_evaluate_test", source)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual(module.normalize("MÀU  ĐỎ!"), "màu đỏ")
        with tempfile.TemporaryDirectory() as tmp:
            dataset = Path(tmp) / "dataset.jsonl"
            dataset.write_text(
                '{"reference":"Hello Mini", "prediction":"hello mini", "language":"en"}\n'
                '{"reference":"màu đỏ", "prediction":"màu đó", "language":"vi"}\n',
                encoding="utf-8",
            )
            result = module.evaluate(dataset)
        self.assertEqual(result["input_rows"], 2)
        self.assertEqual(result["languages"]["en"]["word_error_rate"], 0.0)
        self.assertGreater(result["languages"]["vi"]["character_error_rate"], 0.0)

    def test_worker_does_not_cap_command_at_eight_seconds(self):
        worker = WORKER.read_text(encoding="utf-8")
        self.assertIn("time_limit_ms = max(2500, min(int(time_limit_ms), 15000))", worker)


if __name__ == "__main__":
    unittest.main(verbosity=2)
