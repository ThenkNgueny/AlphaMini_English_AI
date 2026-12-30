"""Button-triggered native robot service startup, no physical robot used.

All spawn, Bluetooth scan, SDK connection, and voice capture are replaced by
mocks; only a real user request may bootstrap optional services.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock,patch
import json
from pathlib import Path

import pytest
from starlette.requests import Request

from src.robot import ble_runtime as ble
from src.robot import service as s
from src.robot import voice_runtime as asr
from src.web import routes_robot as api


HEALTH={"ok":True,"service":"windows-ble-shared","backend":"bleak-windows",
        "bleak":True}


def local_request(path="/api/robot/bluetooth/scan"):
    return Request({
        "type":"http","method":"POST","scheme":"http","path":path,
        "headers":[(b"host",b"127.0.0.1:8000"),
                   (b"content-type",b"application/json")],
        "client":("127.0.0.1",54712),
        "server":("127.0.0.1",8000),
    })


def test_explicit_bluetooth_scan_autostarts_then_uses_service():
    actions=[]
    with (patch.object(ble,"ensure_ble_bridge",
            side_effect=lambda:actions.append("bridge_ready")),
          patch.object(s,"_ble_request",
            side_effect=lambda *args,**kw:
                (actions.append("scan"),{"devices":[{"name":"Alpha Mini"}]})[1])):
        out=s.bluetooth_devices()
    assert actions==["bridge_ready","scan"]
    assert out==[{"name":"Alpha Mini"}]


def test_scan_api_dispatches_only_after_auth_and_uses_just_in_time_boot():
    with (patch.object(s,"start_runtime"),
          patch.object(s,"_auth_required",return_value=False),
          patch.object(s,"bluetooth_devices",
                       return_value=[{"name":"Alpha Mini"}]) as scan):
        payload=api.bluetooth_scan(local_request())
    assert payload=={"devices":[{"name":"Alpha Mini"}]}
    scan.assert_called_once_with()


def test_chat_prepares_browser_whisper_without_robot_or_microphone():
    with (patch.object(s, "start_runtime"),
          patch.object(asr, "ensure_preview_asr") as prepare,
          patch.object(s, "prepare_robot_asr") as robot_prepare):
        assert api.asr_prepare(api.RobotId(), local_request("/api/robot/asr/prepare")) == {"ok": True}
    prepare.assert_called_once_with()
    robot_prepare.assert_not_called()


def test_chat_prepares_whisper_for_authorized_robot_without_starting_assistant():
    request = local_request("/api/robot/asr/prepare")
    body = api.RobotId(robot_id="robot-for-chat")
    with (patch.object(s, "start_runtime"),
          patch.object(s, "_auth_required", return_value=True),
          patch.object(s, "_auth_validate", side_effect=[False, True]),
          patch.object(s, "prepare_robot_asr") as prepare,
          patch.object(s, "_assistant_start_education") as start):
        with pytest.raises(api.HTTPException) as denied:
            api.asr_prepare(body, request)
        assert denied.value.status_code == 401
        prepare.assert_not_called()
        assert api.asr_prepare(body, request) == {"ok": True}
    prepare.assert_called_once_with("robot-for-chat")
    start.assert_not_called()


@pytest.mark.parametrize("name", ["fuseki", "ollama"])
def test_system_start_button_calls_only_the_requested_dependency(name):
    with (patch.object(s, "start_runtime"),
          patch.object(s, "_auth_required", return_value=False),
          patch.object(api.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as run):
        assert api.dependency_prepare(name, local_request()) == {"ok": True}
    assert run.call_args.args[0][-2:] == ["-Service", name]


def test_existing_local_ble_service_reused_without_spawning():
    with (patch.object(ble,"_health",return_value=HEALTH),
          patch.object(ble,"_occupied") as occupied,
          patch.object(ble.subprocess,"Popen") as spawn):
        assert ble.ensure_ble_bridge()==HEALTH
    spawn.assert_not_called()
    occupied.assert_not_called()


def test_foreign_service_on_ble_port_blocks_new_launch():
    with (patch.object(ble,"_health",return_value=None),
          patch.object(ble,"_occupied",return_value=True),
          patch.object(ble.subprocess,"Popen") as spawn):
        with pytest.raises(RuntimeError, match="8766"):
            ble.ensure_ble_bridge()
    spawn.assert_not_called()


def test_ble_button_launches_sdk_venv_localhost_and_waits_for_ready(tmp_path):
    python=tmp_path/".runtime/robot/.venv/Scripts/python.exe"
    script=tmp_path/"src/robot/workers/ble_bridge_windows.py"
    python.parent.mkdir(parents=True)
    script.parent.mkdir(parents=True)
    python.write_bytes(b"test binary")
    script.write_text("# mocked, never executed",encoding="utf8")
    process=MagicMock()
    process.poll.return_value=None
    with (patch.object(ble,"ROOT",tmp_path),
          patch.object(ble,"_health",side_effect=[None,HEALTH]),
          patch.object(ble,"_occupied",return_value=False),
          patch.object(ble.subprocess,"Popen",return_value=process) as spawn):
        assert ble.ensure_ble_bridge()==HEALTH
    kwargs=spawn.call_args.kwargs
    assert kwargs["cwd"]==str(tmp_path/".runtime/robot")
    assert kwargs["env"]["ALPHA_MINI_BLE_HOST"]=="127.0.0.1"
    assert kwargs["env"]["ALPHA_MINI_BLE_PORT"]=="8766"
    assert kwargs["env"]["PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION"]=="python"
    assert str(script)==spawn.call_args.args[0][1]
    assert (tmp_path/".runtime/robot/logs/8766-on-demand.log").is_file()


def test_no_ble_spawn_when_sdk_environment_missing(tmp_path):
    with (patch.object(ble,"ROOT",tmp_path),
          patch.object(ble,"_health",return_value=None),
          patch.object(ble,"_occupied",return_value=False),
          patch.object(ble.subprocess,"Popen") as spawn):
        with pytest.raises(RuntimeError,match="SDK/BLE"):
            ble.ensure_ble_bridge()
    spawn.assert_not_called()


def test_sdk_worker_foreign_listener_never_spawn_duplicate():
    slot={"port":s.ALPHA_WORKER_PORT,
          "base_url":f"http://127.0.0.1:{s.ALPHA_WORKER_PORT}"}
    sock=MagicMock()
    sock.__enter__.return_value=sock
    with (patch.object(s,"_worker_status",return_value=None),
          patch.object(s.socket,"create_connection",return_value=sock),
          patch.object(s.subprocess,"Popen") as spawn):
        with pytest.raises(RuntimeError,match="chưa xác minh"):
            s._ensure_worker(slot)
    spawn.assert_not_called()


def test_click_voice_starts_asr_even_with_legacy_eager_flag_disabled():
    # Never open a real mic. The on-demand service is already verified by a
    # mocked /health, so voice starts only after a real connected robot slot.
    thread=MagicMock()
    robot="autostart_voice_test_robot"
    with (patch.dict(s.robots,{robot:{
            "robot_id":robot,"address":"192.168.52.220"}},clear=False),
          patch.object(s,"_slot_for_robot",return_value={
              "port":8770,"base_url":"http://127.0.0.1:8770"}),
          patch.object(s,"ALPHA_MULTILINGUAL_ASR_ENABLED",False),
          patch.object(s,"_assistant_threads",{}),
          patch.object(s,"_assistant_stop_events",{}),
          patch.object(s.threading,"Thread",return_value=thread),
          patch.object(s,"_assistant_update"),
          patch.object(s,"_assistant_status",return_value={"running":True}),
          patch.object(asr,"ensure_voice_asr",return_value={
              "ok":True,"runtime":"alphamini-native",
              "model":"small","offline":True,"lan_ip":"192.168.52.96"}) as ensure):
        result=s._assistant_start_education(robot,direct=True)
        assert s.ALPHA_MULTILINGUAL_ASR_ENABLED is True
    assert result["running"] is True
    ensure.assert_called_once_with("192.168.52.220")
    thread.start.assert_called_once()


def test_voice_button_does_not_launch_asr_without_connected_robot():
    with (patch.object(s,"_slot_for_robot",return_value=None),
          patch.object(asr,"ensure_voice_asr") as ensure):
        with pytest.raises(RuntimeError,match="Robot"):
            s._assistant_start_education("disconnected_robot",direct=True)
    ensure.assert_not_called()


def test_blutooth_port_and_asr_never_start_on_readonly_health_request():
    # Static regression: read-only /health does not call startup.
    from pathlib import Path
    source=(Path(__file__).resolve().parents[1]/
            "src/robot/service.py").read_text(encoding="utf8")
    health=source.split("def _system_health_snapshot()",1)[1].split(
        "\ndef ",1)[0]
    assert "ensure_ble_bridge(" not in health
    assert "ensure_voice_asr(" not in health
