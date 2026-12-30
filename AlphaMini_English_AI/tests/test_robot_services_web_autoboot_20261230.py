"""Verify automatic integrated runtime startup without connecting hardware."""
from unittest.mock import patch, Mock
from pathlib import Path
import json
import pytest
from src.robot import runtime_startup as boot
from scripts import start_web as launcher


@pytest.mark.parametrize("argv,env,platform,expected",[
 (["start_web.py","--reload"],{},"win32",True),
 (["uvicorn.exe","src.web.app:app"],{},"win32",True),
 (["pytest.exe"],{},"win32",False),
 (["script.py"],{boot.FLAG:"1"},"win32",True),
 (["start_web.py"],{boot.FLAG:"0"},"win32",False),
 (["start_web.py"],{boot.FLAG:"1"},"linux",False),
 (["uvicorn.exe","other.app:app"],{},"win32",False),
])
def test_real_launch_only(argv,env,platform,expected):
    assert boot.enabled(argv=argv,environ=env,platform=platform) is expected


def test_warms_only_four_integrated_services_independently(monkeypatch):
    calls=[]
    def step(name, fail=False):
        def f():
            calls.append(name)
            if fail: raise RuntimeError("test port unavailable")
        return f
    with patch("src.robot.service.prepare_sdk_worker",side_effect=step("sdk")), \
         patch("src.robot.ble_runtime.ensure_ble_bridge",side_effect=step("ble",True)), \
         patch.object(boot,"_native_asr",side_effect=step("native")), \
         patch("src.robot.voice_runtime.ensure_preview_asr",side_effect=step("preview")), \
         patch("src.robot.service.connect_robot_by_ip",side_effect=AssertionError("no connect")):
        states=boot.warm_services()
    assert calls==["sdk","ble","native","preview"]
    assert states=={"SDK Worker":"READY","Bluetooth Bridge":"DEGRADED","Whisper Robot":"READY","Whisper Web":"READY"}


def test_native_start_uses_known_robot_route_not_guessed_ip(tmp_path,monkeypatch):
    monkeypatch.setattr(boot,"ROOT",tmp_path)
    cfg=tmp_path/".runtime/robot/runtime/audio_network.json";cfg.parent.mkdir(parents=True)
    cfg.write_text(json.dumps({"robot_ip":"192.168.52.29","pc_lan_ip":"192.168.52.96"}))
    with patch("src.robot.voice_runtime.ensure_voice_asr",return_value={"ok":True}) as prepare:
        assert boot._native_asr()=={"ok":True}
        prepare.assert_called_once_with("192.168.52.29")
    cfg.unlink()
    with patch("src.robot.voice_runtime.ensure_voice_asr") as prepare:
        with pytest.raises(RuntimeError):boot._native_asr()
        prepare.assert_not_called()


def test_existing_web_reuses_port_and_warms_services_but_check_is_readonly(monkeypatch):
    monkeypatch.setattr(launcher,"inspect_port",lambda _:"ALPHAMINI_RUNNING")
    with patch.object(boot,"warm_once",return_value={"SDK Worker":"READY"}) as warm, \
         patch.object(launcher,"_stop_owned_server",side_effect=AssertionError("no stop")):
        assert launcher.start(check=True)==0
        warm.assert_not_called()
        assert launcher.start()==0
        warm.assert_called_once_with()


def test_new_web_launch_enables_autoboot_flag(monkeypatch):
    monkeypatch.delenv(boot.FLAG,raising=False)
    monkeypatch.setattr(launcher,"inspect_port",lambda _:"FREE")
    with patch("uvicorn.run") as run:
        assert launcher.start(reload=True)==0
        assert __import__("os").environ[boot.FLAG]=="1"
        assert run.call_args.kwargs["reload"] is True


def test_background_guard_does_not_duplicate_thread(monkeypatch):
    monkeypatch.setattr(boot,"_thread",None)
    fake=Mock();fake.is_alive.return_value=True
    with patch.object(boot,"enabled",return_value=False),patch.object(boot.threading,"Thread") as factory:
        assert not boot.start_in_background();factory.assert_not_called()
    with patch.object(boot,"enabled",return_value=True),patch.object(boot.threading,"Thread",return_value=fake) as factory:
        assert boot.start_in_background();assert not boot.start_in_background()
        factory.assert_called_once();fake.start.assert_called_once()


def test_no_manual_integrated_service_buttons_in_ui():
    root=Path(__file__).resolve().parents[1]/"src/web"
    for filename,markers in [("robot_connect.html",["id=\"prepareSdk\""]), ("robot_chat.html",["id=\"prepareWhisper\""]), ("robot_system.html",["id=\"systemSdk\"","id=\"systemBle\""])]:
        html=(root/"templates"/filename).read_text(encoding="utf8")
        assert all(marker not in html for marker in markers)
    system=(root/"templates/robot_system.html").read_text(encoding="utf8")
    assert "systemFuseki" in system and "systemOllama" in system
    assert 'await api("/sdk/prepare",{})' in (root/"static/js/robot-native.js").read_text(encoding="utf8")
    assert 'void prepareWhisper()' in (root/"static/js/robot-chat.js").read_text(encoding="utf8")
