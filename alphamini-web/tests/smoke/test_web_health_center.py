"""ASR persistence, safe System Health, UI and portable camera regression tests."""
from __future__ import annotations

import ast
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))
from system_health import collect_health, probe_local_json


def fake_probe(endpoint: str, path: str):
    if endpoint.endswith(":8770"):
        return {"reachable": True, "ok": True, "latency_ms": 6}
    if endpoint.endswith(":8766"):
        return {"reachable": True, "ok": True, "latency_ms": 2}
    if endpoint.endswith(":8798"):
        return {"reachable": True, "ok": True, "latency_ms": 14,
                "model": "whisper-small", "compute_type": "int8"}
    return {"reachable": False, "error": "not available"}


def health(**updates):
    inputs = {
        "robot_rows": [], "slot_rows": [{"port": 8770}],
        "asr_enabled": True, "asr_url": "http://127.0.0.1:8798",
        "worker_url": "http://127.0.0.1:8770",
        "ble_url": "http://127.0.0.1:8766",
        "camera_helper_available": True,
        "listening_track_count": 5,
        "probe": fake_probe,
    }
    inputs.update(updates)
    return collect_health(**inputs)


def extract_functions(*names: str):
    source = ast.parse((BACKEND / "bridge.py").read_text(encoding="utf-8"))
    nodes = [node for node in source.body
             if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
             and node.name in names]
    assert len(nodes) == len(names), f"missing functions: {names}"
    compile_source = ast.Module(body=[ast.ImportFrom(
        module="__future__", names=[ast.alias(name="annotations")], level=0
    ), *nodes], type_ignores=[])
    return compile(ast.fix_missing_locations(compile_source), str(BACKEND / "bridge.py"), "exec")


class HealthCenterTests(unittest.TestCase):
    def test_standby_not_fake_robot_live(self):
        snapshot = health()
        self.assertEqual(snapshot["overall"], "standby")
        self.assertEqual(snapshot["summary"]["connected_robots"], 0)
        self.assertEqual(snapshot["robots"], [])
        camera = next(c for c in snapshot["components"] if c["id"] == "camera")
        self.assertEqual(camera["state"], "standby")
        self.assertFalse(camera["meta"]["live_verified"])

    def test_connected_robot_and_healthy_services(self):
        data = health(robot_rows=[{
            "name": "Mini One", "robot_id": "r1", "connected": True, "online": True
        }])
        self.assertEqual(data["overall"], "ready")
        self.assertEqual(data["summary"]["connected_robots"], 1)
        self.assertEqual(data["robots"][0]["name"], "Mini One")

    def test_missing_camera_asset_is_degraded(self):
        data = health(camera_helper_available=False)
        self.assertEqual(data["overall"], "degraded")
        self.assertEqual(next(c for c in data["components"] if c["id"] == "camera")["state"], "degraded")

    def test_whisper_disabled_is_not_reported_ready(self):
        data = health(asr_enabled=False)
        asr = next(c for c in data["components"] if c["id"] == "asr")
        self.assertEqual(asr["state"], "standby")
        self.assertFalse(asr["meta"]["enabled"])

    def test_broken_worker_detected(self):
        def broken(url, path):
            if url.endswith(":8770"):
                return {"reachable": False, "error": "not available"}
            return fake_probe(url, path)
        self.assertEqual(health(probe=broken)["overall"], "degraded")

    def test_rejects_non_loopback_and_unsafe_urls(self):
        for address in ("http://192.168.1.10:8766", "https://127.0.0.1:8766",
                        "http://example.com:8770", "file:///etc/passwd",
                        "http://admin:pass@localhost:8766"):
            with self.subTest(address=address):
                self.assertFalse(probe_local_json(address, "/health")["reachable"])

    def test_smart_asr_config_round_trip(self):
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "assistant.json"
            config = {
                "provider": "openai", "wake_word": "hello mini", "wake_mode": "strict_phrase",
                "asr_language": "en", "asr_lesson_mode": "vocabulary",
                "asr_vocabulary": "red, blue, green",
                "provider_profiles": {"openai": {"model": "offline-test", "base_url": ""}},
            }
            env = {
                "ASSISTANT_CONFIG_PATH": target,
                "_assistant_config": config,
                "_assistant_provider_keys": {"openai": ""},
                "ASSISTANT_PROVIDER_PRESETS": {"openai": {"default_model": "offline-test"}},
                "json": json, "os": os, "log": Mock(),
            }
            exec(extract_functions("_save_assistant_config", "_load_assistant_config"), env)
            env["_save_assistant_config"]()
            saved = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(saved["asr_language"], "en")
            config.update(asr_language="auto", asr_lesson_mode="general", asr_vocabulary="")
            env["_load_assistant_config"]()
            self.assertEqual(config["asr_language"], "en")
            self.assertEqual(config["asr_lesson_mode"], "vocabulary")
            self.assertEqual(config["asr_vocabulary"], "red, blue, green")
            saved.update(asr_language="unknown", asr_lesson_mode="unsafe",
                         asr_vocabulary="X" * 300)
            target.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
            config.update(asr_language="auto", asr_lesson_mode="general", asr_vocabulary="")
            env["_load_assistant_config"]()
            self.assertEqual(config["asr_language"], "auto")
            self.assertEqual(config["asr_lesson_mode"], "general")
            self.assertEqual(config["asr_vocabulary"], "")

    def test_camera_preview_is_explicitly_packaged(self):
        helper = ROOT / "tools" / "camera" / "silent_preview.dex"
        self.assertGreater(helper.stat().st_size, 1024)
        builder = (ROOT / "tools" / "build_portable_release.py").read_text(encoding="utf-8")
        self.assertIn('copy(preview_dex, STAGE / "tools" / "camera" / "silent_preview.dex")', builder)
        self.assertIn('"tools/camera/silent_preview.dex"', builder)

    def test_six_pages_have_single_canonical_nav(self):
        for name in ("index", "control", "assistant", "camera", "listening", "system"):
            src = (ROOT / "frontend" / f"{name}.html").read_text(encoding="utf-8")
            with self.subTest(page=name):
                self.assertEqual(src.count('class="premium-nav shell"'), 1)
                self.assertEqual(src.count('id="alphamini-premium-ui"'), 1)
                self.assertIn('href="system.html"', src)
                self.assertIn('href="assistant.html"', src)
                self.assertIn('href="camera.html"', src)
        script = (ROOT / "tools" / "apply_premium_ui.py").read_text(encoding="utf-8")
        self.assertIn('"system"', script)

    def test_diagnostics_panel_displays_only_recorded_audio_statistics(self):
        html = (ROOT / "frontend" / "assistant.html").read_text(encoding="utf-8")
        for key in ("asrDiagSource", "asrDiagLanguage", "asrDiagSpeech",
                    "asrDiagDecode", "asrDiagBytes", "asrDiagLevel"):
            self.assertIn('id="' + key + '"', html)
        self.assertIn("renderAsrDiagnostics(s);", html)
        bridge = (BACKEND / "bridge.py").read_text(encoding="utf-8")
        self.assertIn('asr_diagnostics={', bridge)
        self.assertIn('robot_id=robot_id)', bridge)


    def test_cockpit_design_uses_real_vendored_mit_icons(self):
        icon_root = ROOT / "frontend" / "vendor" / "tabler-icons"
        self.assertTrue((icon_root / "LICENSE").is_file())
        self.assertIn("MIT License", (icon_root / "LICENSE").read_text(encoding="utf-8"))
        source_info = (icon_root / "SOURCE.md").read_text(encoding="utf-8")
        self.assertIn("https://github.com/tabler/tabler-icons", source_info)
        self.assertIn("Commit:", source_info)
        for name in ("layout-dashboard", "robot", "microphone", "camera",
                     "headphones", "activity-heartbeat", "menu-2"):
            svg = (icon_root / f"{name}.svg").read_text(encoding="utf-8")
            with self.subTest(icon=name):
                self.assertIn("<svg", svg)
                self.assertIn("</svg>", svg)
                self.assertNotIn("<script", svg.lower())
        cockpit = (ROOT / "frontend" / "cockpit.css").read_text(encoding="utf-8")
        for marker in (".studio-topbar", ".studio-sidebrand",
                       "@media(max-width:860px)", ".studio-mobile-backdrop",
                       "prefers-reduced-motion"):
            self.assertIn(marker, cockpit)
        self.assertNotIn("@import url", cockpit)
        for name in ("index", "control", "assistant", "camera", "listening", "system"):
            markup = (ROOT / "frontend" / f"{name}.html").read_text(encoding="utf-8")
            with self.subTest(page=name):
                self.assertEqual(markup.count('id="studioNavToggle"'), 1)
                self.assertEqual(markup.count('id="studioNavBackdrop"'), 1)
                self.assertEqual(markup.count('class="studio-topbar"'), 1)
                self.assertEqual(markup.count('class="studio-sidebrand"'), 1)
                self.assertEqual(markup.count('<!-- BEGIN AlphaMini Studio Shared Script -->'), 1)
                self.assertGreaterEqual(markup.count('class="studio-svg"'), 9)
                self.assertIn("SHARED_JS", (ROOT / "tools" / "apply_premium_ui.py").read_text(encoding="utf-8"))

    def test_ui_inline_javascript_valid(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node is optional")
        with tempfile.TemporaryDirectory() as temp:
            for name in ("index", "control", "assistant", "camera", "listening", "system"):
                html = (ROOT / "frontend" / f"{name}.html").read_text(encoding="utf-8")
                scripts = re.findall(r"<script[^>]*>(.*?)</script\s*>", html, re.I | re.S)
                self.assertTrue(scripts, name)
                for index, script in enumerate(scripts):
                    target = Path(temp) / f"{name}-{index}.js"
                    target.write_text(script, encoding="utf-8")
                    result = subprocess.run([node, "--check", str(target)],
                                            capture_output=True, text=True, timeout=15)
                    self.assertEqual(result.returncode, 0,
                                     f"{name}/{index}: {result.stderr[:1000]}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
