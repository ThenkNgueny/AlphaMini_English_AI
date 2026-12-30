from datetime import datetime
from types import SimpleNamespace

import pytest
import psutil

from scripts import start_web as web


@pytest.mark.parametrize(("args", "same_workspace", "owned"), [
    (["-B", "-m", "scripts.start_web", "--restart"], True, True),
    (["-B", "-m", "uvicorn", "src.web.app:app"], True, True),
    (["-B", "-m", "scripts.start_web"], False, False),
    (["-B", "-c", "print('scripts.start_web')"], True, False),
    (["-B", "-m", "uvicorn", "other.app:app"], True, False),
])
def test_web_entrypoint_accepts_project_bytecode_flag_only(tmp_path, monkeypatch, args, same_workspace, owned):
    monkeypatch.setattr(web, "PROJECT_ROOT", tmp_path)
    executable = tmp_path / ".venv" / "Scripts" / "python.exe"
    process = SimpleNamespace(
        cmdline=lambda: [str(executable), *args],
        cwd=lambda: str(tmp_path if same_workspace else tmp_path.parent),
    )
    assert web._is_owned_web_entrypoint(process) is owned


@pytest.mark.parametrize(("fault", "expected"), [
    (None, True), ("live_parent", False), ("wrong_root", False),
    ("wrong_worker_id", False), ("old_pid", False), ("wrong_spawn_parent", False),
    ("shut_down", False), ("wrong_port", False), ("unknown_interpreter", False),
])
def test_orphan_recovery_requires_all_independent_project_checks(tmp_path, monkeypatch, fault, expected):
    monkeypatch.setattr(web, "PROJECT_ROOT", tmp_path)
    py = tmp_path / "base" / "python.exe"
    monkeypatch.setattr(web, "sys", SimpleNamespace(platform="win32", _base_executable=str(py)))
    folder = tmp_path / ".runtime"
    folder.mkdir()
    (folder / "web_start.err.log").write_text(
        f"INFO: Will watch for changes in these directories: {[str(tmp_path / 'src')]}\n"
        "INFO: Uvicorn running on http://127.0.0.1:8000 (Press CTRL+C to quit)\n"
        "INFO: Started reloader process [701] using StatReload\n"
        "INFO: Started server process [702]\n"
        "2026-12-17 22:51:26,438 INFO web DB initialized, schema_version=7\n"
        "INFO: Application startup complete.\n"
        + ("INFO: Shutting down\n" if fault == "shut_down" else ""),
        encoding="utf-8",
    )
    worker = SimpleNamespace(
        cwd=lambda: str(tmp_path.parent if fault == "wrong_root" else tmp_path),
        exe=lambda: str(tmp_path / "other" / "python.exe" if fault == "unknown_interpreter" else py),
        cmdline=lambda: [str(py), "-B", "-s", "-c",
                         "from multiprocessing.spawn import spawn_main; spawn_main(parent_pid="
                         + ("444" if fault == "wrong_spawn_parent" else "701")
                         + ", pipe_handle=909)", "--multiprocessing-fork"],
        ppid=lambda: 701,
        create_time=lambda: datetime(2026, 12, 17, 22, 51, 25).timestamp()
        - (40 if fault == "old_pid" else 0),
    )

    def process(pid):
        assert pid == 702
        if fault == "wrong_worker_id":
            raise psutil.NoSuchProcess(pid)
        return worker

    api = SimpleNamespace(pid_exists=lambda _: fault == "live_parent", Error=psutil.Error,
                          Process=process)
    result = web._orphaned_reload_worker(api, 701, 8001 if fault == "wrong_port" else 8000)
    assert (result is worker) is expected
