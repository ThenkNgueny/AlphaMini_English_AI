"""Warm project-owned robot infrastructure with Web startup, never hardware actions.

Only Windows project launches opt in. Tests importing the FastAPI app do not
spawn services. External Fuseki/Ollama are intentionally not managed here.
Existing healthy ports are reused by the service launchers; foreign ports are
not stopped. Failure of one optional service cannot prevent Web startup.
"""
from __future__ import annotations

from contextlib import contextmanager
import json
import logging
import os
from pathlib import Path
import sys
import threading

ROOT = Path(__file__).resolve().parents[2]
log = logging.getLogger(__name__)
FLAG = "ALPHAMINI_AUTOSTART_ROBOT_SERVICES"
_guard = threading.Lock()
_thread: threading.Thread | None = None


def enabled(*, argv=None, environ=None, platform=None) -> bool:
    env = os.environ if environ is None else environ
    platform = sys.platform if platform is None else platform
    args = list(sys.argv if argv is None else argv)
    if platform != "win32" or env.get(FLAG, "1") == "0":
        return False
    if env.get(FLAG) == "1":
        return True
    # Support the original reload worker started before the launcher flag,
    # and direct uvicorn for this exact app. Never activate in pytest/TestClient.
    entry = Path(args[0]).name.casefold() if args else ""
    if entry == "start_web.py":
        return True
    return entry in {"uvicorn", "uvicorn.exe", "__main__.py", "uvicorn-script.py"} and "src.web.app:app" in args[1:]


def _native_asr():
    from .voice_runtime import ensure_voice_asr
    config = ROOT / ".runtime" / "robot" / "runtime" / "audio_network.json"
    try:
        robot_ip = str(json.loads(config.read_text(encoding="utf-8-sig"))["robot_ip"])
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise RuntimeError("Chưa có cấu hình LAN robot; Whisper robot sẽ chuẩn bị khi kết nối thiết bị.") from exc
    # Resolves the real current route to the configured robot without sending
    # audio, opening a physical SDK session, or changing firewall settings.
    return ensure_voice_asr(robot_ip)


def _steps():
    from .service import prepare_sdk_worker
    from .ble_runtime import ensure_ble_bridge
    from .voice_runtime import ensure_preview_asr
    return (("SDK Worker", prepare_sdk_worker), ("Bluetooth Bridge", ensure_ble_bridge),
            ("Whisper Robot", _native_asr), ("Whisper Web", ensure_preview_asr))


def warm_services(steps=None) -> dict[str, str]:
    states = {}
    for name, prepare in (_steps() if steps is None else steps):
        try:
            prepare()
        except Exception as exc:
            states[name] = "DEGRADED"
            log.warning("AlphaMini startup %s: %s", name, exc)
        else:
            states[name] = "READY"
            log.info("AlphaMini startup %s: READY", name)
    return states


@contextmanager
def _process_lock():
    # A reload or another launcher can briefly overlap this startup. Lock the
    # project's own small file across processes. No task or robot data changed.
    import msvcrt
    path = ROOT / ".runtime" / "robot" / "runtime" / "internal_services_boot.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as f:
        if f.seek(0, 2) == 0:
            f.write(b"0"); f.flush()
        f.seek(0)
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


def warm_once() -> dict[str, str]:
    if sys.platform != "win32" or os.environ.get(FLAG) == "0":
        return {}
    with _guard, _process_lock() as acquired:
        if not acquired:
            log.info("AlphaMini startup already warming services in another process.")
            return {}
        states = warm_services()
        log.info("AlphaMini startup internal services: %s", states)
        return states


def start_in_background() -> bool:
    global _thread
    if not enabled():
        return False
    if _thread is not None and _thread.is_alive():
        return False
    _thread = threading.Thread(target=warm_once, name="alphamini-services-autostart", daemon=True)
    _thread.start()
    return True
