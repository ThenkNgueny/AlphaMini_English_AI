"""Offline ASR contract tests: no robot, internet or model weights."""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import sys
import threading
import time
import types
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import numpy as np

ASR_FILE = Path(__file__).resolve().parents[2] / "backend" / "multilingual_asr_service.py"

class FakeWhisperModel:
    instances = []
    def __init__(self, model_name, **kwargs):
        self.model_name = model_name
        self.last_options = None
        self.last_audio_samples = 0
        self.instances.append(self)

    def transcribe(self, audio, **kwargs):
        self.last_options = kwargs
        self.last_audio_samples = len(audio)
        time.sleep(0.8)  # Simulate CPU decoding slower than upload ACK.
        return iter([types.SimpleNamespace(text="Xin chào Mini.")]), types.SimpleNamespace(
            language="vi", language_probability=0.92
        )

class FakeVadOptions:
    def __init__(self, **kwargs):
        self.parameters = kwargs

def fake_vad(audio, **kwargs):
    return [{"start": 0, "end": len(audio)}]

def load_service():
    fw = types.ModuleType("faster_whisper")
    fw.__path__ = []
    fw.WhisperModel = FakeWhisperModel
    vad = types.ModuleType("faster_whisper.vad")
    vad.VadOptions = FakeVadOptions
    vad.get_speech_timestamps = fake_vad
    with patch.dict(sys.modules, {"faster_whisper": fw, "faster_whisper.vad": vad}), patch.dict(
        os.environ, {"ALPHA_ASR_MODEL": "small", "ALPHA_ASR_BEAM_SIZE": "3", "ALPHA_ASR_LANGUAGE": "auto"},
    ):
        spec = importlib.util.spec_from_file_location("alphamini_asr_test_module", ASR_FILE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

def json_request(url, payload=None, raw=False):
    data = None if payload is None else (payload if raw else json.dumps(payload).encode("utf-8"))
    request = Request(url, data=data, headers={"Content-Type": "application/octet-stream" if raw else "application/json"})
    with urlopen(request, timeout=3) as response:
        return response.status, json.loads(response.read().decode("utf-8"))

class MultilingualASRTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from http.server import ThreadingHTTPServer
        cls.service = load_service()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), cls.service.Handler)
        cls.server.daemon_threads = True
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=3)

    def prepare(self):
        status, reply = json_request(self.base + "/prepare", {
            "expected_ip": "127.0.0.1", "initial_prompt": "DNTU, Đồng Nai",
        })
        self.assertEqual(status, 200)
        return reply["token"]

    def pcm(self):
        samples = np.arange(38400, dtype=np.float32)
        samples = 0.16 * np.sin(2 * np.pi * 250 * samples / 32000)
        return (samples * 32767).astype("<i2").tobytes()

    def wait_result(self, token):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            _, result = json_request(self.base + "/result/" + token)
            if result["status"] in {"done", "error"}:
                return result
            time.sleep(0.04)
        self.fail("decode did not finish")

    def test_upload_acknowledges_before_decoding_and_preserves_full_audio(self):
        token = self.prepare()
        _, pending = json_request(self.base + "/result/" + token)
        self.assertEqual(pending["status"], "waiting_audio")
        pcm = self.pcm()
        started = time.monotonic()
        status, accepted = json_request(self.base + "/ingest/" + token, pcm, raw=True)
        elapsed = time.monotonic() - started
        self.assertEqual(status, 202)
        self.assertEqual(accepted["status"], "transcribing")
        self.assertLess(elapsed, 0.7, "upload must not wait for decoding")
        with self.assertRaises(HTTPError) as error:
            json_request(self.base + "/ingest/" + token, pcm, raw=True)
        self.assertEqual(error.exception.code, 409)
        error.exception.close()
        result = self.wait_result(token)
        self.assertTrue(result["ok"])
        self.assertEqual(result["text"], "Xin chào Mini.")
        self.assertEqual(result["language"], "vi")
        self.assertEqual(result["audio_bytes"], len(pcm))
        self.assertIn("speech_segments", result["voice_stats"])
        model = self.service.model
        self.assertEqual(model.model_name, "small")
        self.assertEqual(model.last_options["beam_size"], 3)
        self.assertEqual(model.last_options["no_repeat_ngram_size"], 0)
        self.assertEqual(model.last_options["max_new_tokens"], 128)
        self.assertFalse(self.service.VOICE_NOISE_GATE_ENABLED)
        self.assertTrue(self.service.ASR_PRESERVE_PAUSES)
        self.assertIsNone(model.last_options["language"])
        self.assertFalse(model.last_options["vad_filter"], "do not apply Silero VAD twice")
        self.assertGreaterEqual(model.last_audio_samples, 14000)
        self.assertLessEqual(model.last_audio_samples, 23000)

    def test_silent_audio_rejected_without_hallucinating(self):
        result = self.service._transcribe_pcm(bytes(32000), "DNTU")
        self.assertEqual(result[0], "")
        self.assertIn("energy", result[-1])

    def test_english_names_are_not_mistranslated(self):
        canonicalize = self.service._canonicalize_known_names
        self.assertEqual(
            canonicalize("I study at dong nai technology university in dong nai.", "en"),
            "I study at Dong Nai Technology University in Dong Nai.",
        )
        self.assertEqual(
            canonicalize("tôi học đại học công nghệ đồng nai tại dong nai.", "vi"),
            "tôi học đại học công nghệ đồng nai tại Đồng Nai.",
        )
        self.assertEqual(
            canonicalize("dai hoc cong nghe dong nai", "vi"),
            "Đại học Công nghệ Đồng Nai",
        )
        self.assertEqual(canonicalize("I am from viet nam", "en"), "I am from Viet Nam")

    def test_speech_pauses_keep_original_duration(self):
        # The 0.3-second real pause must not become a synthesized 80-ms gap.
        n = 24000
        x = np.arange(n, dtype=np.float32)
        waveform = (0.1 * np.sin(2 * np.pi * 250 * x / 16000)).astype(np.float32)
        spans = [{"start": 1000, "end": 5000}, {"start": 10000, "end": 15000}]
        with patch.object(self.service, "get_speech_timestamps", return_value=spans):
            trimmed, stats, error = self.service._speech_only_preprocess(waveform)
        self.assertEqual(error, "")
        self.assertTrue(stats["pauses_preserved"])
        self.assertEqual(len(trimmed), 14000)
        self.assertEqual(stats["filtered_samples"], 14000)

    def test_noise_gate_is_opt_in(self):
        x = np.arange(16000, dtype=np.float32)
        waveform = (0.02 * np.sin(2 * np.pi * 200 * x / 16000)).astype(np.float32)
        with patch.object(self.service, "VOICE_NOISE_GATE_ENABLED", False):
            _, stats, error = self.service._speech_only_preprocess(waveform)
        self.assertEqual(error, "")
        self.assertFalse(stats["noise_gate_applied"])
        with patch.object(self.service, "VOICE_NOISE_GATE_ENABLED", True):
            _, gated, error = self.service._speech_only_preprocess(waveform)
        self.assertEqual(error, "")
        self.assertTrue(gated["noise_gate_applied"])

    def test_health_reports_accuracy_config(self):
        _, result = json_request(self.base + "/health")
        self.assertEqual(result["max_new_tokens"], 128)
        self.assertTrue(result["pauses_preserved"])
        self.assertFalse(result["noise_gate_enabled"])

    def test_alphabet_mode_keeps_letters_but_general_mode_rejects_them(self):
        segment = types.SimpleNamespace(text="A.")
        info = types.SimpleNamespace(language="en", language_probability=0.96)
        with patch.object(self.service.model, "transcribe", return_value=(iter([segment]), info)):
            text, language, _, _, stats, reason = self.service._transcribe_pcm(
                self.pcm(), "", language="en", lesson_mode="alphabet"
            )
        self.assertEqual(text, "A.")
        self.assertEqual(language, "en")
        self.assertFalse(reason)
        self.assertEqual(stats["lesson_mode"], "alphabet")
        with patch.object(self.service.model, "transcribe", return_value=(iter([segment]), info)):
            text, _, _, _, _, reason = self.service._transcribe_pcm(
                self.pcm(), "", language="en", lesson_mode="general"
            )
        self.assertFalse(text)
        self.assertEqual(reason, "single-character transcript")

    def test_short_valid_speech_is_allowed_in_alphabet_mode(self):
        n = 64000
        x = np.arange(n, dtype=np.float32)
        waveform = (0.08 * np.sin(2 * np.pi * 300 * x / 16000)).astype(np.float32)
        spans = [{"start": 1000, "end": 2600}]  # 100 ms speech within 4 seconds
        with patch.object(self.service, "get_speech_timestamps", return_value=spans):
            _, regular_stats, regular_reason = self.service._speech_only_preprocess(waveform, "general")
        self.assertTrue(regular_reason)
        with patch.object(self.service, "get_speech_timestamps", return_value=spans):
            _, alphabet_stats, alphabet_reason = self.service._speech_only_preprocess(waveform, "alphabet")
        self.assertFalse(alphabet_reason)
        self.assertEqual(alphabet_stats["min_speech_ms"], 85)
        self.assertEqual(regular_stats["min_speech_ms"], 180)

    def test_language_and_lesson_hotwords_are_request_scoped(self):
        segment = types.SimpleNamespace(text="red")
        info = types.SimpleNamespace(language="en", language_probability=0.99)
        with patch.object(self.service.model, "transcribe", return_value=(iter([segment]), info)) as decoder:
            result = self.service._transcribe_pcm(
                self.pcm(), "", language="en", lesson_mode="vocabulary", hotwords="red, blue, green"
            )
        self.assertEqual(result[0], "red")
        self.assertEqual(decoder.call_args.kwargs["language"], "en")
        self.assertEqual(decoder.call_args.kwargs["hotwords"], "red, blue, green")
        with patch.object(self.service.model, "transcribe", return_value=(iter([segment]), info)) as decoder:
            result = self.service._transcribe_pcm(
                self.pcm(), "", language="auto", lesson_mode="general", hotwords="red, blue"
            )
        self.assertEqual(result[0], "red")
        self.assertIsNone(decoder.call_args.kwargs["language"])
        self.assertIsNone(decoder.call_args.kwargs["hotwords"])

    def test_http_prepare_language_mode_and_vocabulary_validation(self):
        status, reply = json_request(self.base + "/prepare", {
            "expected_ip": "127.0.0.1",
            "language": "en",
            "lesson_mode": "alphabet",
            "hotwords": "A, B, C",
        })
        self.assertEqual(status, 200)
        token = reply["token"]
        status, accepted = json_request(self.base + "/ingest/" + token, self.pcm(), raw=True)
        self.assertEqual(status, 202)
        result = self.wait_result(token)
        self.assertEqual(result["requested_language"], "en")
        self.assertEqual(result["lesson_mode"], "alphabet")
        self.assertEqual(result["voice_stats"]["lesson_mode"], "alphabet")
        for key,value in (
            ("language","xx"), ("lesson_mode","false"), ("hotwords","A"*241),
        ):
            with self.subTest(key=key), self.assertRaises(HTTPError) as err:
                json_request(self.base + "/prepare", {"expected_ip":"127.0.0.1",key:value})
            self.assertEqual(err.exception.code, 400)
            err.exception.close()

    def test_asr_failure_is_returned_as_error_state(self):
        token = self.prepare()
        with patch.object(self.service, "_transcribe_pcm", side_effect=RuntimeError("decoder unavailable")):
            status, _ = json_request(self.base + "/ingest/" + token, self.pcm(), raw=True)
            self.assertEqual(status, 202)
            result = self.wait_result(token)
        self.assertEqual(result["status"], "error")
        self.assertFalse(result["ok"])
        self.assertIn("decoder unavailable", result["error"])

if __name__ == "__main__":
    unittest.main(verbosity=2)
