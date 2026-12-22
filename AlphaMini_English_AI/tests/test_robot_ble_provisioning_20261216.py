"""BLE provisioning is scoped to explicit Alpha Mini selection and Wi-Fi scan."""
from unittest.mock import patch

import pytest

from src.robot import provisioning as p
from src.robot import service as s

ADDRESS = "AA:BB:CC:DD:EE:FF"
WIFI = {"ssid": "classroom", "bssid": "12:34:56:78:9A:BC",
        "capabilities": "[WPA2-PSK-CCMP]", "level": -40}


@pytest.fixture(autouse=True)
def clear_scan():
    p.remember_scan([])
    yield
    p.remember_scan([])


def select():
    p.remember_scan([{"address": ADDRESS, "name": "EDU_12345", "alpha_mini_candidate": True}])


def test_unselected_or_non_robot_ble_rejected():
    p.remember_scan([{"address": ADDRESS, "name": "Headset", "alpha_mini_candidate": False}])
    with patch.object(p, "_request") as request:
        with pytest.raises(ValueError):
            p.scan_wifi(ADDRESS)
        request.assert_not_called()


def test_wifi_provision_uses_robot_scan_and_keeps_credentials_out_of_response():
    select()
    with patch.object(p, "_request", side_effect=[
        {"ok": True, "networks": [WIFI]},
        {"ok": True, "wifi_link_connected": True, "verified_by_ble": True,
         "robot_responses": [{"data": "secret-test-password"}]},
    ]) as request:
        assert p.scan_wifi(ADDRESS)["networks"][0]["ssid"] == WIFI["ssid"]
        with pytest.raises(ValueError):
            p.configure_wifi(ADDRESS, "other-network", WIFI["bssid"], "secret-test-password")
        result = p.configure_wifi(ADDRESS, WIFI["ssid"], WIFI["bssid"], "secret-test-password")
    assert result["ok"] and result["wifi_link_connected"] is True
    assert "secret-test-password" not in repr(result)
    assert request.call_args.args[1]["capabilities"] == WIFI["capabilities"]
    assert request.call_args.args[1]["password"] == "secret-test-password"


def test_ble_scan_failure_propagates():
    from src.robot import ble_runtime
    with patch.object(ble_runtime, "ensure_ble_bridge"), patch.object(s, "_ble_request", return_value={"scan_error": "radio off"}):
        with pytest.raises(RuntimeError, match="radio off"):
            s.bluetooth_devices()
