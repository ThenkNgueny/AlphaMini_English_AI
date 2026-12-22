from src.robot.system_health import collect_health


def _snapshot(*, auth_required, track_count):
    return {item["id"]: item for item in collect_health(
        robot_rows=[], slot_rows=[], asr_enabled=False, asr_url="", ble_url="",
        worker_url="", camera_helper_available=False, listening_track_count=track_count,
        auth_required=auth_required,
        probe=lambda *args: {"reachable": True, "ok": True},
    )["components"]}


def test_health_login_detail_matches_active_auth_mode():
    local = _snapshot(auth_required=False, track_count=0)["bridge"]
    protected = _snapshot(auth_required=True, track_count=0)["bridge"]
    assert local["meta"]["auth_required"] is False
    assert "không yêu cầu đăng nhập" in local["detail"]
    assert protected["meta"]["auth_required"] is True
    assert "đăng nhập bằng PIN" in protected["detail"]


def test_listening_health_does_not_equate_mp3_with_txt():
    missing = _snapshot(auth_required=False, track_count=0)["listening"]
    installed = _snapshot(auth_required=False, track_count=2)["listening"]
    assert missing["meta"]["sample_tracks"] == 0
    assert "transcript TXT" in missing["detail"]
    assert installed["meta"]["sample_tracks"] == 2
    assert installed["state"] == "ready"
