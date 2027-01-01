
import pytest
from scripts import start_web as s
from scripts import web_managed as m

@pytest.mark.parametrize("options,result",[
    ({},True),
    ({"stdin_tty":True,"stdout_tty":True},False),
    ({"stdin_tty":True,"stdout_tty":False},True),
    ({"stdin_tty":True,"stdout_tty":True,"restart":True},True),
    ({"stdin_tty":True,"stdout_tty":True,"restart":True,"foreground":True},False),
    ({"foreground":True},False),
    ({"reload":True},False),
    ({"check":True},False),
    ({"platform":"linux"},False),
    ({"managed":True,"stdin_tty":True,"stdout_tty":True},True),
])
def test_effective_launch_mode(options,result):
    args=dict(platform="win32",foreground=False,managed=False,reload=False,check=False,stdin_tty=False,stdout_tty=False)
    args.update(options)
    assert s.use_managed_default(**args) is result

def test_conflicting_modes():
    with pytest.raises(ValueError):s.use_managed_default(platform="win32",foreground=True,managed=True,reload=False,check=False,stdin_tty=False,stdout_tty=False)

def fixture(monkeypatch,initial="ALPHAMINI_RUNNING",managed=False,ensure_error=False):
    events=[];state=[initial];running=[managed]
    monkeypatch.setattr(s,"inspect_port",lambda port:state[0])
    monkeypatch.setattr(s,"_owned_server_process",lambda port:object() if state[0]=="ALPHAMINI_RUNNING" else None)
    def stop_owned(port):
        events.append("stop_owned");state[0]="FREE";return True
    monkeypatch.setattr(s,"_stop_owned_server",stop_owned)
    class Task:
        name="test-task"
        def __init__(self,root,port):events.append("task")
        def status(self):return {"exists":True,"state":"Running" if running[0] else "Ready"}
        def ensure(self):
            events.append("ensure")
            if ensure_error:raise RuntimeError("registration refused")
            return self.status()
        def stop(self):events.append("stop_task");running[0]=False;state[0]="FREE";return self.status()
        def start(self):events.append("start_task");running[0]=True;state[0]="ALPHAMINI_RUNNING";return self.status()
    monkeypatch.setattr(m,"ManagedWebTask",Task)
    return events,state

def test_ensure_precedes_stopping_owned_web(monkeypatch):
    events,state=fixture(monkeypatch)
    assert s.start_managed(restart=True)==0
    assert events==["task","ensure","stop_owned","start_task"]

def test_restart_managed_does_not_terminate_unrelated_process(monkeypatch):
    events,state=fixture(monkeypatch,managed=True)
    assert s.start_managed(restart=True)==0
    assert events==["task","ensure","stop_task","start_task"]

def test_other_port_occupant_refused(monkeypatch):
    events,state=fixture(monkeypatch,initial="OCCUPIED")
    assert s.start_managed(restart=True)==2 and not events

def test_no_stop_if_registration_fails(monkeypatch):
    events,state=fixture(monkeypatch,ensure_error=True)
    assert s.start_managed(restart=True)==4
    assert events==["task","ensure"] and state[0]=="ALPHAMINI_RUNNING"

def test_reuse_running_no_restart(monkeypatch):
    events,state=fixture(monkeypatch)
    assert s.start_managed()==0 and not events
