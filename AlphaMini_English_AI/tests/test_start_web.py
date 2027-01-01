"""Regression for safe launcher: never bind twice or stop an unrelated server."""
from __future__ import annotations

import io
import json
import sys
from types import SimpleNamespace

import pytest

from scripts import start_web


class _Response:
    def __init__(self, content):
        self._io=io.BytesIO(json.dumps(content).encode("utf-8"))

    def __enter__(self):
        return self._io

    def __exit__(self, *args):
        self._io.close()


def test_inspect_free_port(monkeypatch):
    def refused(*args, **kwargs):
        raise ConnectionRefusedError("no listener")
    monkeypatch.setattr(start_web.socket, "create_connection", refused)
    assert start_web.inspect_port(8000) == "FREE"


def test_inspect_project_already_running(monkeypatch):
    monkeypatch.setattr(start_web.socket, "create_connection",
                        lambda *args, **kwargs: _Response({}))
    def probe(url, timeout):
        if url.endswith("/openapi.json"):
            return _Response({"info": {"title": start_web.APP_TITLE}})
        return _Response({"status": "ok", "version": "0.11.0"})
    monkeypatch.setattr(start_web, "urlopen", probe)
    assert start_web.inspect_port(8000) == "ALPHAMINI_RUNNING"


def test_inspect_unrelated_listener(monkeypatch):
    monkeypatch.setattr(start_web.socket, "create_connection",
                        lambda *args, **kwargs: _Response({}))
    monkeypatch.setattr(start_web, "urlopen",
                        lambda *args, **kwargs: _Response({"info": {"title": "Other app"}}))
    assert start_web.inspect_port(8000) == "OCCUPIED"


def test_start_reuses_own_server_without_uvicorn(monkeypatch, capsys):
    monkeypatch.setattr(start_web, "inspect_port", lambda port: "ALPHAMINI_RUNNING")
    assert start_web.start() == 0
    assert "Không khởi động trùng" in capsys.readouterr().out


def test_start_never_terminates_or_overwrites_unrelated_listener(monkeypatch, capsys):
    monkeypatch.setattr(start_web, "inspect_port", lambda port: "OCCUPIED")
    assert start_web.start() == 2
    assert "do tiến trình khác chiếm" in capsys.readouterr().err


def test_check_free_port_does_not_start_uvicorn(monkeypatch):
    monkeypatch.setattr(start_web, "inspect_port", lambda port: "FREE")
    assert start_web.start(check=True) == 0


def test_start_free_port_invokes_uvicorn_once(monkeypatch):
    monkeypatch.setattr(start_web, "inspect_port", lambda port: "FREE")
    called=[]
    monkeypatch.setitem(sys.modules, "uvicorn",
                        SimpleNamespace(run=lambda *args, **kw: called.append((args,kw))))
    assert start_web.start(port=8001) == 0
    assert len(called) == 1
    assert called[0][1]["port"] == 8001
    assert called[0][1]["host"] == "127.0.0.1"


@pytest.mark.parametrize("state,expected", [("OCCUPIED", 2), ("ALPHAMINI_RUNNING", 3)])
def test_restart_refuses_non_owned_or_unverified_process(monkeypatch, state, expected):
    monkeypatch.setattr(start_web, "inspect_port", lambda port: state)
    monkeypatch.setattr(start_web, "_stop_owned_server", lambda port: False)
    assert start_web.start(restart=True) == expected


def test_restart_own_server_then_starts_with_live_access_log(monkeypatch):
    states = iter(["ALPHAMINI_RUNNING", "FREE"])
    monkeypatch.setattr(start_web, "inspect_port", lambda port: next(states))
    calls = []
    monkeypatch.setattr(start_web, "_stop_owned_server", lambda port: calls.append(("stop", port)) or True)
    monkeypatch.setitem(sys.modules, "uvicorn", SimpleNamespace(
        run=lambda *args, **kwargs: calls.append(("run", args, kwargs))))
    assert start_web.start(restart=True) == 0
    assert calls[0] == ("stop", 8000)
    assert calls[1][0] == "run"
    assert calls[1][2]["port"] == 8000
    assert calls[1][2]["access_log"] is True


def test_restart_without_existing_server_does_not_stop_any_process(monkeypatch):
    monkeypatch.setattr(start_web, "inspect_port", lambda port: "FREE")
    monkeypatch.setattr(start_web, "_stop_owned_server",
                        lambda port: pytest.fail("Must not stop any process when port is free"))
    called = []
    monkeypatch.setitem(sys.modules, "uvicorn", SimpleNamespace(
        run=lambda *args, **kwargs: called.append(kwargs)))
    assert start_web.start(restart=True) == 0
    assert len(called) == 1 and called[0]["port"] == 8000


def test_restart_check_is_rejected():
    with pytest.raises(ValueError, match="--check"):
        start_web.start(check=True, restart=True)


def test_restart_ownership_requires_exact_project_venv_workdir_and_command(monkeypatch):
    from pathlib import Path
    from unittest.mock import Mock
    process = Mock()
    process.pid = 12345
    process.cwd.return_value = str(start_web.PROJECT_ROOT)
    local_python = str(start_web.PROJECT_ROOT / ".venv" / "Scripts" / "python.exe")
    process.exe.return_value = local_python
    process.cmdline.return_value = [local_python, "-m", "scripts.start_web"]

    connection = SimpleNamespace(
        status="LISTEN", pid=12345,
        laddr=SimpleNamespace(port=8000),
    )
    fake_psutil = SimpleNamespace(
        net_connections=lambda kind: [connection],
        CONN_LISTEN="LISTEN",
        Process=lambda pid: process,
        Error=type("FakePsutilError", (Exception,), {}),
    )
    monkeypatch.setitem(sys.modules, "psutil", fake_psutil)
    assert start_web._owned_server_process(8000) is process

    process.cwd.return_value = str(Path(start_web.PROJECT_ROOT).parent)
    assert start_web._owned_server_process(8000) is None
    process.cwd.return_value = str(start_web.PROJECT_ROOT)

    process.cmdline.return_value = [local_python, "-m", "unrelated.app"]
    assert start_web._owned_server_process(8000) is None
    process.cmdline.return_value = [str(start_web.PROJECT_ROOT / "wrong-env/python.exe"),
                                    "-m", "scripts.start_web"]
    assert start_web._owned_server_process(8000) is None


def test_foreground_dev_script_present():
    from pathlib import Path
    path = Path(__file__).resolve().parents[1] / "scripts" / "dev_web.ps1"
    content = path.read_text(encoding="utf8")
    assert "activate_e5_local.ps1" in content
    assert "scripts.start_web --restart --reload" in content
    assert "Auto Reload: ON" in content
    assert "127.0.0.1:8000" in content


def test_dev_reload_watches_only_project_python_code(monkeypatch):
    monkeypatch.setattr(start_web, "inspect_port", lambda port: "FREE")
    calls = []
    monkeypatch.setitem(
        sys.modules, "uvicorn",
        SimpleNamespace(run=lambda *args, **kw: calls.append((args, kw))),
    )
    assert start_web.start(reload=True) == 0
    assert len(calls) == 1
    args, kw = calls[0]
    assert args == ("src.web.app:app",)
    assert kw["host"] == "127.0.0.1"
    assert kw["port"] == 8000
    assert kw["reload"] is True
    assert kw["access_log"] is True
    assert kw["reload_dirs"] == [
        str(start_web.PROJECT_ROOT / "src"),
        str(start_web.PROJECT_ROOT / "scripts"),
    ]
    assert "tests" not in " ".join(kw["reload_dirs"])
    assert "data" not in " ".join(kw["reload_dirs"])


def test_normal_web_launcher_keeps_reload_off(monkeypatch):
    monkeypatch.setattr(start_web, "inspect_port", lambda port: "FREE")
    calls = []
    monkeypatch.setitem(
        sys.modules, "uvicorn",
        SimpleNamespace(run=lambda *args, **kw: calls.append(kw)),
    )
    assert start_web.start() == 0
    assert calls[0]["reload"] is False
    assert calls[0]["reload_dirs"] is None


def test_check_and_reload_must_not_start_any_server():
    with pytest.raises(ValueError, match="--check"):
        start_web.start(check=True, reload=True)


def test_reload_child_listener_maps_to_verified_project_parent(monkeypatch):
    from unittest.mock import Mock

    local = str(start_web.PROJECT_ROOT / ".venv" / "Scripts" / "python.exe")
    parent = Mock()
    parent.pid = 431
    parent.cwd.return_value = str(start_web.PROJECT_ROOT)
    parent.cmdline.return_value = [
        local, "-m", "scripts.start_web", "--restart", "--reload",
    ]

    child = Mock()
    child.pid = 432
    child.cwd.return_value = str(start_web.PROJECT_ROOT)
    child.exe.return_value = local
    child.ppid.return_value = 431
    child.cmdline.return_value = [
        local, "-c",
        "from multiprocessing.spawn import spawn_main; spawn_main(parent_pid=431, pipe_handle=123)",
        "--multiprocessing-fork",
    ]
    child.parent.return_value = parent
    conn = SimpleNamespace(
        status="LISTEN", pid=432,
        laddr=SimpleNamespace(port=8000),
    )
    fake_psutil = SimpleNamespace(
        net_connections=lambda kind: [conn],
        CONN_LISTEN="LISTEN",
        Process=lambda pid: child,
        Error=type("FakePsutilError", (Exception,), {}),
    )
    monkeypatch.setitem(sys.modules, "psutil", fake_psutil)

    assert start_web._owned_server_process(8000) is parent
    # Must not treat a generic Python subprocess or a non-reload parent as
    # an owned Web process, even when the listener responds like AlphaMini.
    parent.cmdline.return_value = [local, "-m", "scripts.start_web"]
    assert start_web._owned_server_process(8000) is None
    parent.cmdline.return_value += ["--reload"]
    child.cmdline.return_value = [local, "-m", "unrelated.app"]
    assert start_web._owned_server_process(8000) is None


def test_restart_stops_only_exact_verified_reload_worker(monkeypatch):
    from unittest.mock import Mock

    local = str(start_web.PROJECT_ROOT / ".venv" / "Scripts" / "python.exe")
    parent = Mock()
    parent.pid = 700
    parent.cwd.return_value = str(start_web.PROJECT_ROOT)
    parent.cmdline.return_value = [
        local, "-m", "scripts.start_web", "--restart", "--reload",
    ]
    worker = Mock()
    worker.pid = 701
    worker.cwd.return_value = str(start_web.PROJECT_ROOT)
    worker.exe.return_value = local
    worker.ppid.return_value = 700
    worker.cmdline.return_value = [
        local, "-c",
        "from multiprocessing.spawn import spawn_main; spawn_main(parent_pid=700, pipe_handle=123)",
        "--multiprocessing-fork",
    ]
    worker.parent.return_value = parent
    worker.is_running.return_value = True
    unrelated = Mock()
    unrelated.cwd.return_value = str(start_web.PROJECT_ROOT)
    unrelated.exe.return_value = local
    unrelated.cmdline.return_value = [local, "-m", "unrelated.module"]
    parent.children.return_value = [worker, unrelated]
    monkeypatch.setattr(start_web, "_owned_server_process", lambda port: parent)
    monkeypatch.setattr(start_web, "inspect_port", lambda port: "FREE")
    assert start_web._stop_owned_server(8000) is True
    parent.terminate.assert_called_once_with()
    worker.terminate.assert_called_once_with()
    unrelated.terminate.assert_not_called()


@pytest.mark.parametrize("port", [0, 80, 65536, -1])
def test_disallow_invalid_ports(port):
    with pytest.raises(ValueError):
        start_web.start(port=port)
