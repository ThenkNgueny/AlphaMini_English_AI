"""Safely run the AlphaMini Web UI on the ONE official port (8000).

From the project root:
    .venv/Scripts/python.exe -m scripts.start_web
    .venv/Scripts/python.exe -m scripts.start_web --check
    .venv/Scripts/python.exe -m scripts.start_web --restart
    .venv/Scripts/python.exe -m scripts.start_web --restart --reload

Without --restart, reuse an existing server without binding twice.
On Windows, non-interactive commands (including MCP) run the on-demand managed
Web service, which survives the caller's timeout. With --restart, stop ONLY a
verified project-owned Web process, then launch the managed service. For a
manual terminal, --foreground preserves live Uvicorn logging. --managed
explicitly selects the independent service.
With --reload (for dev_web.ps1), watch src/ and scripts/ Python changes and
restart ONLY Uvicorn's worker; never restart Fuseki, Ollama or the whole PC.
Never stop an unrelated listener or create another Web on port 8001.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
import re
import socket
import sys
import tempfile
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
    if args is None:
        return False
    # The project launch command can disable bytecode writes with -B.
    if args[:1] == ["-B"]:
        args = args[1:]
    return (
        args[:2] == ["-m", "scripts.start_web"]
        or args[:3] == ["-m", "uvicorn", "src.web.app:app"]
    )


def _is_venv_shim_web_child(process):
    """Verify Windows venv redirector child; its base Python owns the socket.

    Require exact workspace, both actual interpreters, direct parent, identical
    non-reload web entrypoint arguments and launch time. Never trust port alone.
    """
    if sys.platform != "win32":
        return False
    root = PROJECT_ROOT.resolve()
    expected = (root / ".venv" / "Scripts" / "python.exe").resolve()
    base = Path(sys._base_executable).resolve()
    parent = process.parent()
    if parent is None or process.ppid() != parent.pid:
        return False
    argv, pargv = process.cmdline(), parent.cmdline()
    if not argv or not pargv:
        return False
    # The Windows venv redirector can retain the launcher job's exact
    # system temporary cwd even though its Python child starts in the repo.
    # Continue requiring the real repo venv, base binary, args, direct PPID,
    # child cwd and close launch times; arbitrary parent directories fail.
    parent_workdirs = {root, root / ".runtime" / "embedding" / "tmp", Path(tempfile.gettempdir()).resolve()}
    if Path(process.cwd()).resolve() != root or Path(parent.cwd()).resolve() not in parent_workdirs:
        return False
    if Path(argv[0]).resolve() != base or Path(process.exe()).resolve() != base:
        return False
    if Path(pargv[0]).resolve() != expected or Path(parent.exe()).resolve() != expected:
        return False
    if argv[1:] != pargv[1:] or "--reload" in argv[1:] or not 0 <= process.create_time() - parent.create_time() <= 30:
        return False
    args = argv[1:]
    if args[:1] == ["-B"]:
        args = args[1:]
    return args[:2] == ["-m", "scripts.start_web"] or args[:3] == ["-m", "uvicorn", "src.web.app:app"]


def _is_reload_worker(process, *, parent_pid=None):
    """Prove the spawned Uvicorn worker, including the Windows base Python."""
    argv = process.cmdline()
    if not argv or Path(process.cwd()).resolve() != PROJECT_ROOT:
        return False
    venv_python = PROJECT_ROOT / ".venv" / "Scripts" / "python.exe"
    allowed = {p.resolve() for p in (venv_python, Path(sys._base_executable))}
    executable = Path(argv[0])
    if not executable.is_absolute():
        executable = PROJECT_ROOT / executable
    if executable.resolve() not in allowed or Path(process.exe()).resolve() not in allowed:
        return False
    args = argv[1:]
    while args and args[0] in {"-B", "-s", "-E", "-I"}:
        args = args[1:]
    if len(args) != 3 or args[0] != "-c" or args[2] != "--multiprocessing-fork":
        return False
    match = re.fullmatch(
        r"from multiprocessing\.spawn import spawn_main; spawn_main\(parent_pid=(\d+), pipe_handle=\d+\)",
        args[1],
    )
    return bool(match and int(match[1]) == (parent_pid if parent_pid is not None else process.ppid()))


def _orphaned_reload_worker(psutil, parent_pid: int, port: int):
    """Recover only a ghost Windows listener from a proven project reload log."""
    if sys.platform != "win32" or port != DEFAULT_PORT or psutil.pid_exists(parent_pid):
        return None
    log = PROJECT_ROOT / ".runtime" / "web_start.err.log"
    try:
        with log.open("rb") as stream:
            # Require the launch header too; a truncated or rotated log is not
            # sufficient proof. Fail closed for excessively large files.
            raw = stream.read(4 * 1024 * 1024 + 1)
        if len(raw) > 4 * 1024 * 1024:
            return None
        lines = raw.decode("utf-8", errors="replace")
    except OSError:
        return None
    parent = re.findall(r"(?m)^INFO:\s+Started reloader process \[(\d+)\]", lines)
    launch = rf"Uvicorn running on http://127\.0\.0\.1:{port}(?:[ \r\n]|$)"
    if (parent != [str(parent_pid)] or not re.search(launch, lines)
            or "Stopping reloader process" in lines
            or repr(str(PROJECT_ROOT / "src")) not in lines):
        return None
    starts = list(re.finditer(r"(?m)^INFO:\s+Started server process \[(\d+)\]", lines))
    if not starts:
        return None
    worker_pid = int(starts[-1][1])
    recent = lines[starts[-1].end():]
    if (not re.search(r"(?m)^INFO:\s+Application startup complete\.\s*$", recent)
            or "Shutting down" in recent or "Finished server process" in recent):
        return None
    boot = re.search(
        r"(?m)^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3}) INFO web DB initialized,", recent,
    )
    if not boot:
        return None
    try:
        worker = psutil.Process(worker_pid)
        boot_time = datetime.strptime(boot[1], "%Y-%m-%d %H:%M:%S,%f").timestamp()
        if (worker.ppid() == parent_pid
                and 0 <= boot_time - worker.create_time() <= 20
                and _is_reload_worker(worker, parent_pid=parent_pid)
                and not psutil.pid_exists(parent_pid)):
            return worker
    except (psutil.Error, OSError, ValueError):
        pass
    return None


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
            try:
                process = psutil.Process(listener.pid)
            except psutil.NoSuchProcess:
                return _orphaned_reload_worker(psutil, listener.pid, port)
            if _is_owned_web_entrypoint(process) or _is_venv_shim_web_child(process):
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
            if not check:
                from src.robot.runtime_startup import warm_once
                try:
                    states = warm_once()
                    if states:
                        print("Dịch vụ tích hợp: " + ", ".join(f"{k}={v}" for k, v in states.items()), flush=True)
                except Exception as exc:
                    print(f"Không kiểm tra được dịch vụ tích hợp: {exc}", file=sys.stderr)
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
    from src.robot.runtime_startup import FLAG
    os.environ.setdefault(FLAG, "1")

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



def start_managed(*, port: int = DEFAULT_PORT, restart: bool = False) -> int:
    """Persistent on-demand Windows service. All stops retain ownership guards."""
    if port != DEFAULT_PORT:
        raise ValueError("Dịch vụ nền chỉ hỗ trợ cổng Web chính 8000")
    from scripts.web_managed import ManagedWebTask
    state = inspect_port(port)
    if state == "OCCUPIED":
        print("Cổng đang bị chiếm hoặc Web chưa xác minh được. Không dừng tiến trình khác.",file=sys.stderr)
        return 2
    if state == "ALPHAMINI_RUNNING" and not restart:
        print(f"AlphaMini đã chạy: http://{HOST}:{port}. Không khởi động trùng.")
        return 0
    if state == "ALPHAMINI_RUNNING" and _owned_server_process(port) is None:
        print("Không xác minh được Web hiện tại. Từ chối restart.",file=sys.stderr)
        return 3
    try:
        task=ManagedWebTask(PROJECT_ROOT,port)
        status=task.ensure()  # Verify registration before touching a live server.
        if restart and status.get("exists") and status.get("state")=="Running":
            task.stop()
            for _ in range(30):
                if inspect_port(port)=="FREE":break
                time.sleep(.2)
        state=inspect_port(port)
        if state=="ALPHAMINI_RUNNING":
            if not restart or not _stop_owned_server(port):return 3
        elif state!="FREE":
            print("Cổng chưa trống. Không dừng listener chưa xác minh.",file=sys.stderr)
            return 3
        if inspect_port(port)!="FREE":return 3
        task.start()
        deadline=time.monotonic()+45
        while time.monotonic()<deadline:
            if inspect_port(port)=="ALPHAMINI_RUNNING":
                status=task.status()
                if status.get("state")=="Running" and _owned_server_process(port) is not None:
                    print(f"AlphaMini Web ONLINE: http://{HOST}:{port}; dịch vụ Windows độc lập {task.name}.",flush=True)
                    return 0
            time.sleep(.5)
        print("Dịch vụ Web chưa sẵn sàng; xem .runtime/web-managed/web.log.",file=sys.stderr)
        return 4
    except (RuntimeError,OSError,ValueError) as exc:
        print(f"Không khởi động được dịch vụ Web: {exc}",file=sys.stderr)
        return 4


def stop_managed(*,port: int=DEFAULT_PORT) -> int:
    if port!=DEFAULT_PORT:raise ValueError("Chỉ dừng dịch vụ Web chính 8000")
    from scripts.web_managed import ManagedWebTask
    try:
        task=ManagedWebTask(PROJECT_ROOT,port)
        status=task.status()
        if not status.get("exists"):return 0
        state=inspect_port(port)
        if state=="OCCUPIED" or (state=="ALPHAMINI_RUNNING" and _owned_server_process(port) is None):
            print("Không xác minh được listener; từ chối dừng.",file=sys.stderr);return 3
        task.stop()
        print("Đã yêu cầu dừng đúng dịch vụ nền AlphaMini Web.",flush=True)
        return 0
    except (RuntimeError,OSError,ValueError) as exc:
        print(f"Không dừng được dịch vụ nền: {exc}",file=sys.stderr);return 4


def use_managed_default(*,platform,foreground,managed,reload,check,stdin_tty,stdout_tty,restart=False):
    if managed and (foreground or reload or check):
        raise ValueError("--managed không dùng cùng --foreground/--reload/--check")
    return platform=="win32" and not foreground and not reload and not check and (
        managed or restart or not stdout_tty)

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
        help="Restart verified Web in the Windows managed service by default",
    )
    parser.add_argument(
        "--reload", action="store_true",
        help="Auto restart Web worker on Python changes (dev only; port 8000)",
    )
    parser.add_argument("--foreground",action="store_true",help="Giữ Web trong terminal (debug thủ công)")
    parser.add_argument("--managed",action="store_true",help="Chạy dịch vụ Windows nền độc lập")
    parser.add_argument("--stop-managed",action="store_true",help="Dừng đúng dịch vụ nền AlphaMini Web")
    args = parser.parse_args()
    if args.stop_managed:
        if args.restart or args.reload or args.check or args.foreground or args.managed:parser.error("--stop-managed dùng riêng")
        return stop_managed(port=args.port)
    try:
        managed=use_managed_default(platform=sys.platform,foreground=args.foreground,managed=args.managed,
            reload=args.reload,check=args.check,stdin_tty=sys.stdin.isatty(),stdout_tty=sys.stdout.isatty(),restart=args.restart)
    except ValueError as exc:parser.error(str(exc))
    if args.managed and sys.platform!="win32":parser.error("--managed chỉ hỗ trợ Windows")
    if managed:return start_managed(port=args.port,restart=args.restart)
    return start(port=args.port, check=args.check,
                 restart=args.restart, reload=args.reload)


if __name__ == "__main__":
    raise SystemExit(main())
