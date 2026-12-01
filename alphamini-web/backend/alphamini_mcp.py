"""Optional AlphaMini Studio MCP sidecar (no robot firmware changes).

Default is read-only. It connects to the already running Windows bridge at
127.0.0.1:8765. Its own transport is stdio: the AI host starts this file.

Python MCP SDK: v1 (FastMCP) or v2 (MCPServer).
Tested install (v1 maintenance SDK): python -m pip install "mcp==1.29.0"

To permit physical actions, the operator must explicitly set
ALPHA_MINI_MCP_ENABLE_CONTROL=1 and pass confirm=True for every write.
Movement has an additional ALPHA_MINI_MCP_ENABLE_MOVEMENT=1 gate.
Writes also require ALPHA_MINI_MCP_ALLOWED_ROBOT_IDS to list permitted IDs.
The stop-current-FLEET tool requires a separate ENABLE_FLEET_STOP gate.
Never expose this stdio bridge as public HTTP without a separate secure
authentication and authorization design.
"""

from __future__ import annotations

import http.cookiejar
import json
import os
import threading
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPCookieProcessor, Request, build_opener

try:
    # Official MCP Python SDK 2.x.
    from mcp.server import MCPServer
except ImportError:
    try:
        # Maintenance line 1.x.
        from mcp.server.fastmcp import FastMCP as MCPServer
    except ImportError as exc:
        raise SystemExit(
            "MCP Python SDK missing: python -m pip install 'mcp==1.29.0'"
        ) from exc


def enabled(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes")


BASE_URL = os.getenv("ALPHA_MINI_MCP_BRIDGE_URL", "http://127.0.0.1:8765").rstrip("/")
parsed = urlsplit(BASE_URL)
if parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
    raise SystemExit(
        "AlphaMini MCP only connects to the local bridge via HTTP. "
        "Run the MCP process on the same PC as AlphaMini Studio."
    )
if parsed.path or parsed.query or parsed.fragment or not parsed.port:
    raise SystemExit("ALPHA_MINI_MCP_BRIDGE_URL must be a loopback origin with a port.")

ENABLE_CONTROL = enabled("ALPHA_MINI_MCP_ENABLE_CONTROL")
ENABLE_MOVEMENT = enabled("ALPHA_MINI_MCP_ENABLE_MOVEMENT")
ENABLE_FLEET_STOP = enabled("ALPHA_MINI_MCP_ENABLE_FLEET_STOP")
ALLOWED_IDS = {s.strip() for s in os.environ.get("ALPHA_MINI_MCP_ALLOWED_ROBOT_IDS", "").split(",") if s.strip()}
if ENABLE_CONTROL and not ALLOWED_IDS:
    raise SystemExit("Control requires ALPHA_MINI_MCP_ALLOWED_ROBOT_IDS=robot-id[,robot-id...]")
MCP_PIN = os.getenv("ALPHA_MINI_MCP_PIN", "").strip()


class BridgeError(RuntimeError):
    """A controlled AlphaMini bridge failure, without credentials."""


class BridgeClient:
    def __init__(self, base_url: str = BASE_URL, pin: str = MCP_PIN):
        self.base_url = base_url
        self.pin = pin
        self.cookies = http.cookiejar.CookieJar()
        self.opener = build_opener(HTTPCookieProcessor(self.cookies))
        self.lock = threading.RLock()

    def _send(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        encoded = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        req = Request(
            self.base_url + path,
            data=encoded,
            method=method,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
        )
        try:
            with self.opener.open(req, timeout=13) as response:
                decoded = json.load(response)
            if not isinstance(decoded, dict):
                raise BridgeError("Unexpected AlphaMini JSON response")
            return decoded
        except HTTPError as error:
            try:
                payload = json.loads(error.read().decode("utf-8"))
            except Exception:
                payload = {}
            msg = str(payload.get("error") or f"HTTP {error.code}")[:200]
            if error.code == 401:
                raise BridgeError("401: "+msg) from error
            raise BridgeError(f"AlphaMini bridge HTTP {error.code}: {msg}") from error
        except (OSError, URLError, ValueError) as error:
            raise BridgeError(f"Cannot reach AlphaMini bridge: {type(error).__name__}") from error

    def request(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        with self.lock:
            try:
                return self._send(method, path, body)
            except BridgeError as error:
                if not str(error).startswith("401:"):
                    raise
                if not self.pin:
                    raise BridgeError(
                        "Bridge requires PIN. Set ALPHA_MINI_MCP_PIN in the MCP "
                        "process environment; never include it in tool arguments."
                    ) from error
                try:
                    login = self._send("POST", "/api/auth/login", {"pin": self.pin})
                except BridgeError as login_error:
                    raise BridgeError("MCP authentication failed: "+str(login_error)) from login_error
                if not login.get("authenticated"):
                    raise BridgeError("MCP authentication was not accepted")
                return self._send(method, path, body)


bridge = BridgeClient()
mcp = MCPServer("AlphaMini Studio")


def _connected_robot(robot_id: str) -> dict[str, Any]:
    if not isinstance(robot_id, str) or not robot_id or len(robot_id) > 160:
        raise BridgeError("Select a valid robot_id first")
    robots = bridge.request("GET", "/api/robots").get("robots", [])
    for r in robots:
        if isinstance(r, dict) and r.get("robot_id") == robot_id and r.get("connected"):
            return r
    raise BridgeError("Robot is offline or robot_id is unknown; no command sent")


def _authorized_write(confirmed: bool) -> None:
    if not ENABLE_CONTROL:
        raise BridgeError("Physical control is disabled by the MCP server configuration")
    if confirmed is not True:
        raise BridgeError("Explicit confirm=true is required before controlling a physical robot")


_last_write = 0.0
_write_lock = threading.Lock()


def _broadcast(robot_id: str, body: dict[str, Any], confirmed: bool) -> dict[str, Any]:
    global _last_write
    _authorized_write(confirmed)
    if not isinstance(robot_id, str) or not robot_id or len(robot_id) > 160:
        raise BridgeError("Select a valid robot_id first")
    if robot_id not in ALLOWED_IDS:
        raise BridgeError("Robot ID not in MCP operator allowlist")
    _connected_robot(robot_id)
    with _write_lock:
        if time.monotonic() - _last_write < 1:
            raise BridgeError("MCP command rate limit: allow 1 second between writes")
        # Do not retry physical commands after ambiguous network errors: they
        # might already have entered the server's shared action queue.
        _last_write = time.monotonic()
        result = bridge.request("POST", "/api/robots/broadcast", {
            "robot_ids": [robot_id],
            **body,
        })
    if int(result.get("sent") or 0) != 1 or int(result.get("targets") or 0) != 1:
        errors = [str(r.get("error", "")) for r in result.get("results", []) if isinstance(r, dict)]
        raise BridgeError("Bridge did not accept the command: "+("; ".join(errors)[:200] or "sent=0"))
    return {
        "ok": True,
        "robot_id": robot_id,
        "queued_or_accepted": True,
        "physically_completed": False,
        "note": "Bridge accepted the command; this is not a guarantee of completed robot motion.",
        "response": result,
    }


@mcp.tool()
def list_robots() -> dict[str, Any]:
    """List AlphaMini fleet robots and SDK connection flags (read-only)."""
    rows = bridge.request("GET", "/api/robots").get("robots", [])
    safe = [
        {"robot_id": r.get("robot_id"), "name": r.get("name"), "connected": bool(r.get("connected"))}
        for r in rows if isinstance(r, dict)
    ]
    return {"robots": safe, "connected_count": sum(1 for r in safe if r["connected"])}


@mcp.tool()
def get_system_status() -> dict[str, Any]:
    """Read the existing bridge/SDK status; does not change robot state."""
    status = bridge.request("GET", "/api/status")
    return {
        "connected": bool(status.get("connected")),
        "connected_count": status.get("connected_count", 0),
        "worker_pool_size": status.get("worker_pool_size"),
        "error": status.get("error"),
    }


@mcp.tool()
def list_robot_actions() -> dict[str, Any]:
    """List SDK-verified action names supported by the connected robot."""
    data = bridge.request("GET", "/api/robots/actions")
    return {
        "source_robot_id": data.get("source_robot_id"),
        "actions": data.get("actions", []),
    }


@mcp.tool()
def get_fleet_queue() -> dict[str, Any]:
    """Inspect shared action queue, including current and pending actions (read-only)."""
    data = bridge.request("GET", "/api/robots/queues")
    return {"shared_queue": data.get("shared_queue"), "queues": data.get("queues", [])}


if ENABLE_CONTROL:
    @mcp.tool()
    def robot_say(robot_id: str, text: str, confirm: bool = False) -> dict[str, Any]:
        """Speak on one connected robot (operator opt-in plus confirm=true; host must verify human approval)."""
        text = text.strip()
        if not text or len(text) > 500:
            raise BridgeError("TTS text must be 1-500 characters")
        return _broadcast(robot_id, {"text": text}, confirm)

    @mcp.tool()
    def robot_play_action(robot_id: str, action_name: str, confirm: bool = False) -> dict[str, Any]:
        """Queue one SDK-listed action on an allowed robot; MCP host must require operator approval."""
        if not isinstance(action_name, str) or not action_name or len(action_name) > 160:
            raise BridgeError("Invalid action_name")
        _connected_robot(robot_id)
        data = bridge.request("GET", "/api/robots/actions")
        if data.get("source_robot_id") != robot_id:
            raise BridgeError("Cannot verify this robot's action catalog; no action sent")
        available = {
            a if isinstance(a, str) else str(a.get("id") or a.get("name") or "")
            for a in data.get("actions", [])
            if isinstance(a, (str, dict))
        }
        if action_name not in available:
            raise BridgeError("Action not confirmed by the current SDK catalog; no command sent")
        return _broadcast(robot_id, {"action": action_name}, confirm)

    if ENABLE_FLEET_STOP:
        @mcp.tool()
        def robot_stop_current_fleet_action(confirm: bool = False) -> dict[str, Any]:
            """Stop the shared fleet action (may affect robots outside the individual allowlist)."""
            _authorized_write(confirm)
            result = bridge.request("POST", "/api/robots/broadcast", {
                "robot_ids": [], "command": "stop_current_action"
            })
            return {"ok": bool(result.get("sent", 0)), "fleet_wide": True, "response": result}

    if ENABLE_MOVEMENT:
        @mcp.tool()
        def robot_move_one_step(
            robot_id: str, direction: str, confirm: bool = False
        ) -> dict[str, Any]:
            """Move one SDK step; user must verify free physical space and approve in host."""
            direction = direction.upper()
            if direction not in {"FORWARD", "BACKWARD", "LEFTWARD", "RIGHTWARD"}:
                raise BridgeError("Direction must be FORWARD, BACKWARD, LEFTWARD or RIGHTWARD")
            return _broadcast(robot_id, {"direction": direction, "step": 1}, confirm)


if __name__ == "__main__":
    mcp.run(transport="stdio")
