"""Safety and registration tests for the optional AlphaMini MCP sidecar.

No actual robot, running bridge, PIN, or MCP package required.
"""
from __future__ import annotations

import importlib.util
import os
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parents[2] / "backend" / "alphamini_mcp.py"


class FakeMCP:
    def __init__(self, name):
        self.name = name
        self.tools = {}

    def tool(self):
        def wrap(func):
            self.tools[func.__name__] = func
            return func
        return wrap

    def run(self, transport="stdio"):
        if transport != "stdio":
            raise AssertionError("MCP server must not expose HTTP by default")


def load_sidecar(control=False, movement=False, fleet_stop=False, allowed_ids="mini-1"):
    fake_mcp = types.ModuleType("mcp")
    fake_mcp.__path__ = []
    fake_server = types.ModuleType("mcp.server")
    fake_server.MCPServer = FakeMCP
    fake_mcp.server = fake_server
    env = {
        "ALPHA_MINI_MCP_ENABLE_CONTROL": "1" if control else "0",
        "ALPHA_MINI_MCP_ENABLE_MOVEMENT": "1" if movement else "0",
        "ALPHA_MINI_MCP_ENABLE_FLEET_STOP": "1" if fleet_stop else "0",
        "ALPHA_MINI_MCP_ALLOWED_ROBOT_IDS": allowed_ids,
        "ALPHA_MINI_MCP_BRIDGE_URL": "http://127.0.0.1:8765",
        "ALPHA_MINI_MCP_PIN": "",
    }
    with patch.dict(sys.modules, {"mcp": fake_mcp, "mcp.server": fake_server}):
        with patch.dict(os.environ, env):
            spec = importlib.util.spec_from_file_location("alphamini_mcp_test", SOURCE)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module


def response(method, path, data=None):
    if method == "GET" and path == "/api/robots":
        return {"robots": [
            {"robot_id": "mini-1", "name": "Mini One", "connected": True, "ip": "private"},
            {"robot_id": "mini-2", "name": "Mini Two", "connected": False},
        ]}
    if path == "/api/status":
        return {"connected": True, "connected_count": 1, "worker_pool_size": 4}
    if path == "/api/robots/actions":
        return {"source_robot_id": "mini-1", "actions": [
            {"id": "hello_avatar", "name": "hello_avatar", "display_name": "Vay chao"},
        ]}
    if path == "/api/robots/queues":
        return {"shared_queue": {"pending": []}, "queues": []}
    if path == "/api/robots/broadcast":
        if data == {"robot_ids": [], "command": "stop_current_action"}:
            return {"ok": True, "sent": 1, "targets": 1}
        return {"ok": True, "sent": 1, "targets": 1, "results": [
            {"robot_id": data["robot_ids"][0], "ok": True, "queued": True},
        ]}
    raise AssertionError(f"Unexpected request {method} {path}")


class AlphaMiniMCPTests(unittest.TestCase):
    def test_default_registers_readonly_only(self):
        m = load_sidecar()
        self.assertEqual(
            set(m.mcp.tools),
            {"list_robots", "get_system_status", "list_robot_actions", "get_fleet_queue"},
        )
        with patch.object(m.bridge, "request", side_effect=response) as call:
            result = m.list_robots()
            self.assertEqual(result["connected_count"], 1)
            self.assertNotIn("ip", str(result))
            self.assertTrue(m.get_system_status()["connected"])
            self.assertEqual(m.list_robot_actions()["source_robot_id"], "mini-1")
            self.assertEqual(m.get_fleet_queue()["shared_queue"], {"pending": []})
        self.assertTrue(call.called)

    def test_control_optin_needs_explicit_confirmation_and_connected_id(self):
        m = load_sidecar(control=True, allowed_ids="mini-1,mini-2")
        self.assertIn("robot_say", m.mcp.tools)
        self.assertIn("robot_play_action", m.mcp.tools)
        self.assertNotIn("robot_stop_current_fleet_action", m.mcp.tools)
        self.assertNotIn("robot_move_one_step", m.mcp.tools)
        sent = []
        def capture(method, path, data=None):
            if method == "POST":
                sent.append(data)
            return response(method, path, data)
        with patch.object(m.bridge, "request", side_effect=capture):
            with self.assertRaisesRegex(m.BridgeError, "confirm=true"):
                m.robot_say("mini-1", "Hello")
            with self.assertRaisesRegex(m.BridgeError, "offline"):
                m.robot_say("mini-2", "Hello", True)
            with self.assertRaisesRegex(m.BridgeError, "catalog"):
                m.robot_play_action("mini-1", "unsafe-arbitrary-action", True)
            self.assertEqual(sent, [])
            result = m.robot_play_action("mini-1", "hello_avatar", True)
            self.assertTrue(result["queued_or_accepted"])
            self.assertFalse(result["physically_completed"])
            self.assertEqual(sent, [{"robot_ids": ["mini-1"], "action": "hello_avatar"}])
            self.assertEqual(sent[-1], {"robot_ids": ["mini-1"], "action": "hello_avatar"})

    def test_fleet_stop_requires_separate_optin(self):
        m = load_sidecar(control=True, fleet_stop=True)
        self.assertIn("robot_stop_current_fleet_action", m.mcp.tools)
        with patch.object(m.bridge, "request", side_effect=response):
            with self.assertRaisesRegex(m.BridgeError, "confirm=true"):
                m.robot_stop_current_fleet_action()
            result = m.robot_stop_current_fleet_action(True)
            self.assertTrue(result["fleet_wide"])

    def test_missing_operator_allowlist_fails_closed(self):
        with self.assertRaisesRegex(SystemExit, "ALPHA_MINI_MCP_ALLOWED_ROBOT_IDS"):
            load_sidecar(control=True, allowed_ids="")

    def test_move_needs_second_optin_and_limits_steps(self):
        m = load_sidecar(control=True, movement=True)
        self.assertIn("robot_move_one_step", m.mcp.tools)
        with patch.object(m.bridge, "request", side_effect=response):
            with self.assertRaisesRegex(m.BridgeError, "Direction"):
                m.robot_move_one_step("mini-1", "jump", True)
            result = m.robot_move_one_step("mini-1", "forward", True)
            self.assertTrue(result["queued_or_accepted"])
            with self.assertRaisesRegex(m.BridgeError, "rate limit"):
                m.robot_move_one_step("mini-1", "forward", True)

    def test_login_never_exposes_pin_or_bypasses_auth(self):
        m = load_sidecar()
        client = m.BridgeClient(pin="")
        with patch.object(client, "_send", side_effect=m.BridgeError("401: Required")):
            with self.assertRaisesRegex(m.BridgeError, "Set ALPHA_MINI_MCP_PIN"):
                client.request("GET", "/api/robots")
        client = m.BridgeClient(pin="SECRET_FOR_TEST")
        with patch.object(client, "_send", side_effect=[
            m.BridgeError("401: Required"), {"authenticated": True}, {"robots": []}
        ]) as send:
            self.assertEqual(client.request("GET", "/api/robots"), {"robots": []})
            self.assertEqual(send.call_args_list[1].args[2]["pin"], "SECRET_FOR_TEST")

    def test_empty_and_unknown_robot_never_sent(self):
        m = load_sidecar(control=True)
        with patch.object(m.bridge, "request", side_effect=response):
            with self.assertRaisesRegex(m.BridgeError, "robot_id"):
                m.robot_say("", "Hi", True)
            with self.assertRaisesRegex(m.BridgeError, "allowlist"):
                m.robot_say("not-a-mini", "Hi", True)

    def test_bridge_reports_sent_zero_as_failure(self):
        m = load_sidecar(control=True)
        def rejects(method, path, data=None):
            if path == "/api/robots/broadcast":
                return {"ok": False, "sent": 0, "targets": 1, "results": [
                    {"robot_id": "mini-1", "ok": False, "error": "SDK offline"},
                ]}
            return response(method, path, data)
        with patch.object(m.bridge, "request", side_effect=rejects):
            with self.assertRaisesRegex(m.BridgeError, "SDK offline"):
                m.robot_say("mini-1", "Hello", True)


if __name__ == "__main__":
    unittest.main()
