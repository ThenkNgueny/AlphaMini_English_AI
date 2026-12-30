"""Local SDK preparation and passive robot readiness; no robot hardware or traffic."""
from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from src.robot import service as s
from src.web import routes_robot as api

HOST = "192.168.52.29"
ROBOT = {"r": {"alpha_mini": True, "address": HOST, "desired_connected": False}}


def test_prepare_reuses_verified_primary_worker_without_hardware_or_spawn():
    slot = {"base_url": "http://127.0.0.1:8770", "port": s.ALPHA_WORKER_PORT}
    status = {"runtime": "alphamini-native", "connected": False}
    with (patch.object(s, "_worker_slots", {s.ALPHA_WORKER_PORT: slot}),
          patch.object(s, "_worker_status", return_value=status) as checked,
          patch.object(s.subprocess,"Popen") as spawn,
          patch.object(s,"connect_robot") as connect):
        first = s.prepare_sdk_worker()
        second = s.prepare_sdk_worker()
    assert first == second == {"ok": True, "worker_ready": True, "connected": False, "robot_sdk_port": 8800}
    assert checked.call_count == 4
    spawn.assert_not_called()
    connect.assert_not_called()


def test_prepare_starts_primary_worker_only_not_robot():
    slot = {"base_url": "http://127.0.0.1:8770", "port": s.ALPHA_WORKER_PORT}
    with (patch.object(s, "_worker_slots", {s.ALPHA_WORKER_PORT: slot}),
          patch.object(s, "_ensure_worker") as ensure,
          patch.object(s, "_worker_status", return_value={"runtime":"alphamini-native", "connected":False}),
          patch.object(s, "connect_robot") as connect):
        assert s.prepare_sdk_worker()["worker_ready"] is True
    ensure.assert_called_once_with(slot)
    connect.assert_not_called()


@pytest.mark.parametrize("host", ["127.0.0.1", "8.8.8.8", "169.254.1.4", "192.168.52.90", "invalid"])
def test_probe_rejects_unidentified_private_and_disallowed_hosts_before_worker(host):
    with (patch.object(s, "robots", ROBOT), patch.object(s,"prepare_sdk_worker") as prepare,
          patch.object(s.socket,"create_connection") as tcp):
        with pytest.raises(ValueError):
            s.probe_known_robot_sdk(host)
    prepare.assert_not_called()
    tcp.assert_not_called()


def test_probe_retries_closed_port_and_never_claims_connected_or_changes_state():
    original = {"r": {**ROBOT["r"]}}
    connection = MagicMock()
    with (patch.object(s, "robots", original), patch.object(s,"_worker_slots", {}),
          patch.object(s,"prepare_sdk_worker"), patch.object(s.time,"sleep"),
          patch.object(s.socket,"create_connection", side_effect=[ConnectionRefusedError(), connection]) as tcp,
          patch.object(s,"connect_robot") as connect, patch.object(s,"_remember_robot") as remember):
        response = s.probe_known_robot_sdk(HOST)
    assert tcp.call_count == 2
    assert all(call.args[0] == (HOST,8800) for call in tcp.call_args_list)
    assert response["sdk_ready"] is True and response["connected"] is False
    assert original == ROBOT
    connect.assert_not_called()
    remember.assert_not_called()


def test_probe_still_closed_is_honest_and_bounded():
    with (patch.object(s, "robots", ROBOT), patch.object(s,"_worker_slots", {}),
          patch.object(s,"prepare_sdk_worker"), patch.object(s.time,"sleep"),
          patch.object(s.socket,"create_connection", side_effect=ConnectionRefusedError()) as tcp):
        response = s.probe_known_robot_sdk(HOST)
    assert tcp.call_count == 3
    assert response["worker_ready"] is True and response["sdk_ready"] is False
    assert response["connected"] is False and "8800" in response["message"]


def test_probe_reports_connected_only_for_matching_live_sdk_session():
    slot = {"address": HOST}
    with (patch.object(s, "robots", ROBOT), patch.object(s,"_worker_slots", {8770:slot}),
          patch.object(s,"prepare_sdk_worker"),
          patch.object(s,"_worker_status", return_value={"runtime":"alphamini-native", "connected":True, "device":{"address":HOST}}),
          patch.object(s.socket,"create_connection") as tcp):
        response = s.probe_known_robot_sdk(HOST)
    assert response["sdk_ready"] is True and response["connected"] is True
    tcp.assert_not_called()


def test_mismatched_live_session_cannot_certify_connection():
    slot = {"address": HOST}
    with (patch.object(s, "robots", ROBOT), patch.object(s,"_worker_slots", {8770:slot}),
          patch.object(s,"prepare_sdk_worker"),
          patch.object(s,"_worker_status", return_value={"runtime":"alphamini-native", "connected":True, "device":{"address":"192.168.52.200"}}),
          patch.object(s.socket,"create_connection", return_value=MagicMock())):
        response = s.probe_known_robot_sdk(HOST)
    assert response["sdk_ready"] is True and response["connected"] is False


def test_prepare_and_probe_are_guarded_by_local_auth():
    app=FastAPI();app.include_router(api.router)
    with (patch.object(s,"start_runtime"), patch.object(s,"_auth_required",return_value=True),
          patch.object(s,"_auth_validate",return_value=False),
          patch.object(s,"prepare_sdk_worker") as prepare,patch.object(s,"probe_known_robot_sdk") as probe):
        with TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",52525)) as c:
            assert c.post("/api/robot/sdk/prepare",json={}).status_code==401
            assert c.post("/api/robot/sdk/probe",json={"ip":HOST}).status_code==401
        prepare.assert_not_called();probe.assert_not_called()
        with TestClient(app,base_url="http://127.0.0.1:8000",client=("192.168.52.90",52525)) as c:
            assert c.post("/api/robot/sdk/prepare",json={}).status_code==403
            assert c.post("/api/robot/sdk/probe",json={"ip":HOST}).status_code==403
        prepare.assert_not_called();probe.assert_not_called()


def test_authenticated_routes_call_only_readiness_services():
    app=FastAPI();app.include_router(api.router)
    with (patch.object(s,"start_runtime"), patch.object(s,"_auth_required",return_value=False),
          patch.object(s,"prepare_sdk_worker",return_value={"worker_ready":True}) as prepare,
          patch.object(s,"probe_known_robot_sdk",return_value={"sdk_ready":False,"connected":False}) as probe,
          patch.object(s,"connect_robot_by_ip") as connect):
        with TestClient(app,base_url="http://127.0.0.1:8000",client=("127.0.0.1",52525)) as c:
            assert c.post("/api/robot/sdk/prepare",json={}).json()=={"worker_ready":True}
            assert c.post("/api/robot/sdk/probe",json={"ip":HOST}).json()=={"sdk_ready":False,"connected":False}
    prepare.assert_called_once_with();probe.assert_called_once_with(HOST);connect.assert_not_called()
