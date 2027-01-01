from types import SimpleNamespace
import pytest
from scripts import start_web as web

@pytest.mark.parametrize("fault,expected",[ (None,True), ("wrong_base",False), ("wrong_parent",False), ("wrong_cwd",False), ("other_project",False), ("wrong_args",False), ("old_parent",False), ("reload",False), ("system_temp",True), ("unrelated_parent_cwd",False)])
def test_project_venv_child_has_exact_identity(tmp_path,monkeypatch,fault,expected):
    base=tmp_path/"base"/"python.exe";venv=tmp_path/".venv"/"Scripts"/"python.exe"
    monkeypatch.setattr(web,"PROJECT_ROOT",tmp_path)
    monkeypatch.setattr(web,"sys",SimpleNamespace(platform="win32",_base_executable=str(base)))
    args=["-m","scripts.start_web"]
    if fault=="other_project":args=["-m","other.app"]
    if fault=="reload":args.append("--reload")
    parent=SimpleNamespace(pid=41,cmdline=lambda:[str(venv),*args],exe=lambda:str(venv if fault!="wrong_parent" else base),
        cwd=lambda:str(web.tempfile.gettempdir() if fault=="system_temp" else tmp_path.parent if fault=="unrelated_parent_cwd" else tmp_path/".runtime"/"embedding"/"tmp"),create_time=lambda:1.0)
    child=SimpleNamespace(parent=lambda:parent,ppid=lambda:41,cmdline=lambda:[str(base),*(args if fault!="wrong_args" else ["-m","other.app"])],
        exe=lambda:str(base if fault!="wrong_base" else venv),cwd=lambda:str(tmp_path if fault!="wrong_cwd" else tmp_path.parent),
        create_time=lambda:2.0 if fault!="old_parent" else 90.0)
    assert web._is_venv_shim_web_child(child) is expected
