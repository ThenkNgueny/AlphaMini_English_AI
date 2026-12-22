"""P4/P5: offline acceptance audit must not invent physical evidence."""
import json
import math
import struct
import wave

from scripts.robot_voice_acceptance import (
    accuracy, edit_distance, evaluate, inspect_wav, main, normalize, safe_audio_path
)


def _manifest():
    return {
        "thresholds": {
            "max_wer": 0.2, "max_cer": 0.12,
            "max_p95_e2e_seconds": 18, "min_tts_clarity": 4,
            "min_tts_samples": 1,
        },
        "cases": [
            {"id": "q1", "kind": "question",
             "reference": "Từ employ có nghĩa là gì?", "wav": "q1.wav"},
            {"id": "w1", "kind": "wake", "reference": "Hello Mini",
             "expected_wake": True, "wav": "w1.wav"},
        ]
    }


def _write_wav(path, *, silent=False):
    samples = [
        0 if silent else int(6500 * math.sin(2 * math.pi * 440 * index / 32000))
        for index in range(32000)
    ]
    with wave.open(str(path), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(32000)
        stream.writeframes(struct.pack("<" + "h" * len(samples), *samples))


def _capture(utterance, *, wake_accepted=None):
    row = {
        "recognized_text": utterance,
        "audio_source": "robot_mic_pcm",
        "source_verified": True,
        "source_robot_ip": "192.168.10.110",
        "e2e_seconds": 6.5,
    }
    if wake_accepted is not None:
        row["wake_accepted"] = wake_accepted
    return row


def _physical_observations():
    return {
        "tts": {
            "q1": {
                "sdk_ack_confirmed": True,
                "audible": True,
                "clarity": 5,
                "meaning_matches_core": True,
            }
        },
        "hardware": {
            "connected": True,
            "verified_robot_microphone": True,
            "stop_interrupts_mic_and_tts": True,
            "reconnect_recovered": True,
            "no_tts_listening_overlap": True,
        }
    }


def test_vietnamese_metrics_preserve_diacritics():
    assert normalize("TỪ EMPLOY, có nghĩa là gì?!") == "từ employ có nghĩa là gì"
    assert accuracy("có", "co")["cer"] > 0
    assert accuracy("Từ book có nghĩa là gì?", "từ book có nghĩa là gì") == {
        "wer": 0, "cer": 0
    }
    assert edit_distance("xin", "xịn") == 1


def test_no_real_audio_must_remain_pending(tmp_path):
    report = evaluate(_manifest(), {}, {}, tmp_path)
    assert report["overall"] == "PENDING_HARDWARE"
    assert report["asr_completed"] == 0
    assert report["tts_completed"] == 0
    assert report["latency_p95_seconds"] is None
    assert report["pending_reasons"]


def test_wav_metadata_and_silence_not_accepted(tmp_path):
    _write_wav(tmp_path / "q1.wav", silent=True)
    _write_wav(tmp_path / "w1.wav")
    assert inspect_wav(tmp_path / "q1.wav")["has_audio_energy"] is False
    report = evaluate(
        _manifest(),
        {"q1": _capture("Từ employ có nghĩa là gì?"),
         "w1": _capture("Hello Mini", wake_accepted=True)},
        _physical_observations(), tmp_path,
    )
    assert report["cases"][0]["status"] == "FAIL"
    assert report["overall"] == "FAIL"


def test_unauthenticated_source_cannot_get_pass_even_with_valid_file(tmp_path):
    _write_wav(tmp_path / "q1.wav")
    _write_wav(tmp_path / "w1.wav")
    wrong = _capture("Từ employ có nghĩa là gì?")
    wrong["source_verified"] = False
    report = evaluate(_manifest(), {"q1": wrong}, _physical_observations(), tmp_path)
    assert report["overall"] == "PENDING_HARDWARE"
    assert report["cases"][0]["status"] == "PENDING"
    assert not report["cases"][0]["verified_capture_declared"]


def test_metric_and_gating_pass_with_explicit_mocked_observations(tmp_path):
    """Only unit-tests acceptance logic; sine waves are not human speech."""
    _write_wav(tmp_path / "q1.wav")
    _write_wav(tmp_path / "w1.wav")
    report = evaluate(
        _manifest(),
        {"q1": _capture("Từ employ có nghĩa là gì?"),
         "w1": _capture("Hello Mini", wake_accepted=True)},
        _physical_observations(), tmp_path,
    )
    assert report["overall"] == "PASS"
    assert report["asr_pass"] == 2
    assert report["tts_pass"] == 1
    assert report["latency_p95_seconds"] == 6.5


def test_wrong_transcript_or_wake_fails(tmp_path):
    _write_wav(tmp_path / "q1.wav")
    _write_wav(tmp_path / "w1.wav")
    report = evaluate(
        _manifest(),
        {"q1": _capture("Tôi muốn đi chơi"),
         "w1": _capture("Hello Mini", wake_accepted=False)},
        _physical_observations(), tmp_path,
    )
    assert report["overall"] == "FAIL"
    assert all(case["status"] == "FAIL" for case in report["cases"])


def test_no_path_traversal_in_manifest(tmp_path):
    from pytest import raises
    with raises(ValueError):
        safe_audio_path(tmp_path, "../outside.wav")
    with raises(ValueError):
        safe_audio_path(tmp_path, "/tmp/test.wav")



def test_operator_supplied_pcm_conversion_preserves_data(tmp_path):
    from scripts.robot_pcm_to_wav import convert_pcm
    from pytest import raises
    _write_wav(tmp_path / "reference.wav")
    with wave.open(str(tmp_path / "reference.wav"), "rb") as wav:
        pcm_bytes = wav.readframes(wav.getnframes())
    source = tmp_path / "real_operator_sample.pcm"
    source.write_bytes(pcm_bytes)
    dest = tmp_path / "accepted.wav"
    status = convert_pcm(source, dest)
    assert status["seconds"] == 1.0
    assert inspect_wav(dest)["ok"] is True
    with wave.open(str(dest), "rb") as wav:
        assert wav.readframes(wav.getnframes()) == pcm_bytes
    with raises(FileExistsError):
        convert_pcm(source, dest)


def test_strict_mode_returns_pending_without_robot(tmp_path):
    manifest = tmp_path / "cases.json"
    manifest.write_text(json.dumps(_manifest()), encoding="utf8")
    report = tmp_path / "report.json"
    code = main([
        "--manifest", str(manifest),
        "--audio-dir", str(tmp_path / "empty"),
        "--captures", str(tmp_path / "nonexistent_captures.json"),
        "--observations", str(tmp_path / "nonexistent_hardware.json"),
        "--report", str(report), "--strict"
    ])
    assert code == 2
    assert json.loads(report.read_text(encoding="utf8"))["overall"] == "PENDING_HARDWARE"
