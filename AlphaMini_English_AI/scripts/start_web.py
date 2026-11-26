"""Safely run the AlphaMini Web UI on the ONE official port (8000).

From the project root:
    .venv/Scripts/python.exe -m scripts.start_web
    .venv/Scripts/python.exe -m scripts.start_web --check
    .venv/Scripts/python.exe -m scripts.start_web --restart
    .venv/Scripts/python.exe -m scripts.start_web --restart --reload

Without --restart, reuse an existing server without binding twice.
With --restart, stop ONLY a verified project-owned Web process, then run the
new server in the calling terminal with real-time Uvicorn access/error logs.
With --reload (for dev_web.ps1), watch src/ and scripts/ Python changes and
restart ONLY Uvicorn's worker; never restart Fuseki, Ollama or the whole PC.
Never stop an unrelated listener or create another Web on port 8001.
"""
from __future__ import annotations

import argparse
import json
import socket
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

from src.runtime_contract import RUNTIME

HOST = RUNTIME.host
DEFAULT_PORT = RUNTIME.port
APP_TITLE = f"{RUNTIME.name} — Web UI"
PROJECT_ROOT = Path(__file__).resolve().parents[1]


def inspect_port(port: int) -> str:
    """Return FREE, ALPHAMINI_RUNNING or OCCUPIED; does not alter processes."""
    try:
        with socket.create_connection((HOST, port), timeout=1.0):
            pass
    except OSError:
        return "FREE"

    url = f"http://{HOST}:{port}"
    try:
        with urlopen(url + "/openapi.json", timeout=2) as response:
            spec = json.load(response)
        with urlopen(url + "/health", timeout=2) as response:
            health = json.load(response)
        if (
            spec.get("info", {}).get("title") == APP_TITLE
            and health.get("status") == "ok"
            and "version" in health
        ):
            return "ALPHAMINI_RUNNING"
    except (OSError, ValueError, TypeError, KeyError, HTTPError, URLError):
        pass
    return "OCCUPIED"


def _project_python_args(process):
    """Only a Python process from this exact workspace and its virtualenv."""
    argv = process.cmdline()
    if not argv or Path(process.cwd()).resolve() != PROJECT_ROOT:
        return None
    executable = Path(argv[0])
    if not executable.is_absolute():
        executable = PROJECT_ROOT / executable
    expected = (PROJECT_ROOT / ".venv" / "Scripts" / "python.exe").resolve()
    return argv[1:] if executable.resolve() == expected else None


def _is_owned_web_entrypoint(process):
    args = _project_python_args(process)
    return args is not None and (
        args[:2] == ["-m", "scripts.start_web"]
        or args[:3] == ["-m", "uvicorn", "src.web.app:app"]
    )


def _is_reload_worker(process):
    """Windows Uvicorn reload child, not an arbitrary Python subprocess."""
    args = _project_python_args(process)
    return bool(
        args and len(args) >= 3 and args[0] == "-c"
        and "multiprocessing.spawn" in args[1]
        and "spawn_main" in args[1]
        and "--multiprocessing-fork" in args[2:]
    )


def _owned_server_process(port: int):
    """Verify the exact project Web listener before ever restarting it.

    With --reload, Windows may attribute the listening socket to the Python
    multiprocessing child. Its DIRECT parent must also be our verified
    launcher with --reload; otherwise we refuse to terminate anything.
    """
    try:
        import psutil
    except ImportError:
        return None
    try:
        for listener in psutil.net_connections(kind="tcp"):
            if (
                listener.status != psutil.CONN_LISTEN
                or not listener.laddr
                or not listener.pid
                or listener.laddr.port != port
            ):
                continue
            process = psutil.Process(listener.pid)
            if _is_owned_web_entrypoint(process):
                return process
            if _is_reload_worker(process):
                parent = process.parent()
                if (
                    parent is not None
                    and _is_owned_web_entrypoint(parent)
                    and "--reload" in parent.cmdline()[1:]
                ):
                    return parent
            return None
    except (OSError, ValueError, psutil.Error):
        return None
    return None


def _stop_owned_server(port: int) -> bool:
    """Stop only our proven project server and wait until the port is free."""
    process = _owned_server_process(port)
    if process is None:
        print(
            f"Từ chối restart cổng {port}: không xác minh được tiến trình "
            "Web của chính dự án. Không dừng tiến trình khác.",
            file=sys.stderr,
        )
        return False

    print(f"Dừng Web AlphaMini cũ (PID {process.pid}) để xem log trực tiếp...", flush=True)
    try:
        # Under Windows --reload, terminating the reloader alone can orphan
        # the multiprocessing worker and leave port 8000 occupied. Capture
        # ONLY the exact direct reload worker before stopping its parent.
        children = []
        if "--reload" in process.cmdline()[1:]:
            children = [
                child for child in process.children(recursive=False)
                if _is_reload_worker(child)
                and child.parent() is not None
                and child.parent().pid == process.pid
            ]
        process.terminate()
        for child in children:
            if child.is_running():
                child.terminate()
        process.wait(timeout=8)
        for child in children:
            child.wait(timeout=8)
    except Exception as exc:
        print(f"Không thể dừng an toàn Web cũ: {exc}", file=sys.stderr)
        return False

    for _ in range(40):
        if inspect_port(port) == "FREE":
            return True
        time.sleep(0.1)
    print(f"Cổng {port} chưa trống; không chạy trùng server.", file=sys.stderr)
    return False


def start(*, port: int = DEFAULT_PORT, check: bool = False,
          restart: bool = False, reload: bool = False) -> int:
    if not isinstance(port, int) or not 1024 <= port <= 65535:
        raise ValueError("Cổng phải nằm trong khoảng 1024..65535")
    if check and (restart or reload):
        raise ValueError("--check không được dùng cùng --restart/--reload")

    state = inspect_port(port)
    url = f"http://{HOST}:{port}"
    if state == "ALPHAMINI_RUNNING":
        if restart:
            if not _stop_owned_server(port):
                return 3
            # Prevent a restart race if another process took the port.
            if inspect_port(port) != "FREE":
                print("Cổng vừa bị chiếm lại; từ chối chạy trùng.", file=sys.stderr)
                return 3
        else:
            print(
                f"AlphaMini đã chạy: {url} (API docs: {url}/api/docs). "
                "Không khởi động trùng. Để xem log realtime trong terminal VS Code, "
                "chạy: .\\scripts\\dev_web.ps1"
            )
            return 0
    elif state == "OCCUPIED":
        print(
            f"Cổng {port} do tiến trình khác chiếm: không dừng hoặc ghi đè. "
            "Hãy kiểm tra đúng tiến trình đang chiếm cổng 8000.",
            file=sys.stderr,
        )
        return 2

    if check:
        print(f"Cổng {port} đang trống, có thể khởi động AlphaMini tại {url}.")
        return 0

    # The current terminal owns this server. Uvicorn prints access/error logs
    # to stdout/stderr and Ctrl+C stops this server, not Fuseki/Ollama.
    import uvicorn

    print(
        f"Đang khởi động AlphaMini: {url} (API docs: {url}/api/docs). "
        f"Auto Reload: {'ON (src/, scripts/)' if reload else 'OFF'}. "
        "Log realtime hiện ngay tại đây; Ctrl+C để tắt Web.",
        flush=True,
    )
    uvicorn.run(
        "src.web.app:app",
        host=HOST,
        port=port,
        log_level="info",
        access_log=True,
        reload=reload,
        reload_dirs=[str(PROJECT_ROOT / "src"), str(PROJECT_ROOT / "scripts")]
        if reload else None,
    )
    return 0


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description="Run the single AlphaMini Web at 8000")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--check", action="store_true", help="Inspect the desired port")
    parser.add_argument(
        "--restart",
        action="store_true",
        help="Restart the verified project server and show live access/error logs",
    )
    parser.add_argument(
        "--reload", action="store_true",
        help="Auto restart Web worker on Python changes (dev only; port 8000)",
    )
    args = parser.parse_args()
    return start(port=args.port, check=args.check,
                 restart=args.restart, reload=args.reload)


if __name__ == "__main__":
    raise SystemExit(main())
