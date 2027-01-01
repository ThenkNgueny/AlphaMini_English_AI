from fastapi.testclient import TestClient
from unittest.mock import patch
from src.audio_transcripts.verified_catalog import listing, open_track
from src.audio_transcripts import recording_catalog, verified_catalog
from src.audio_transcripts.recording_catalog import open_recording
from src.web.app import app
from src.web import routes_robot
import pytest

SAMPLE = "gs-11-unit-1-track-2"
UNREGISTERED = "gs-11-unit-1-track-3"

@pytest.fixture
def sample_registry(monkeypatch):
    actual = recording_catalog._load()
    assert SAMPLE in actual
    sample = {SAMPLE: actual[SAMPLE]}
    monkeypatch.setattr(recording_catalog, "_load", lambda: sample)
    monkeypatch.setattr(verified_catalog, "_load", lambda: sample)
    return sample

def test_linked_audio_only_for_registered_tracks(sample_registry):
    assert listing(grade=11, section_kind="unit", section_number=1)["audio_binary_count"] == 1
    assert listing(grade=7, section_kind="unit", section_number=1)["audio_binary_count"] == 0
    assert open_track(SAMPLE)["audio_available"] is True
    assert open_track(SAMPLE)["audio_verification"] == "asr_header_match"
    assert open_track(UNREGISTERED)["audio_available"] is False
    with pytest.raises(KeyError):
        open_recording(UNREGISTERED)

def test_http_range_only_for_registered_track(sample_registry):
    with patch.object(routes_robot, "require_auth", return_value=None):
        with TestClient(app, base_url="http://127.0.0.1:8000") as c:
            r = c.get("/api/robot/listening/preview/" + SAMPLE, headers={"Range": "bytes=0-127"})
            assert r.status_code == 206
            assert len(r.content) == 128
            assert c.get("/api/robot/listening/preview/" + UNREGISTERED).status_code == 404

def test_live_registry_count_is_consistent(monkeypatch):
    snapshot = recording_catalog._load()
    monkeypatch.setattr(verified_catalog, '_load', lambda: snapshot)
    total = listing()["audio_binary_count"]
    assert total >= 7
    assert total == sum(listing(grade=g)["audio_binary_count"] for g in range(1,13))