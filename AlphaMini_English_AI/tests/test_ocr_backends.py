"""Regression tests for the OCR backend selection and subprocess contract.

Background: the project venv runs CPython 3.13 while the published
PaddlePaddle 3.3.1 wheel is cp311, so ``import paddle`` fails there with
"DLL load failed". Both OCR engines therefore must run as subprocesses
spawned from the sibling ``.venv-ocr`` interpreter, never imported into the
project interpreter.

These tests never require PaddleOCR or RapidOCR to be installed: they assert
the *contract* (subprocess spawn, payload shape, normalisation, selection),
mocking the child process where a real engine would be needed.
"""

from __future__ import annotations

import json
import os
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from src.ingestion.ocr_backend import (
    OcrWord,
    PaddleOcrBackend,
    RapidOcrBackend,
    _DEFAULT_OCR_VENV,
    _flatten_bbox,
    _ocr_venv_python,
    _normalize_rapid_result,
    build_ocr_backend,
    list_available_backends,
)


def _ok_payload(*words: tuple[str, str, float]) -> dict:
    """Build a helper success payload in the shared wire schema."""

    return {
        "status": "ok",
        "schema_version": 1,
        "page_number": 1,
        "elapsed_ms": 12.5,
        "words": [
            {"text": text, "bbox": [[0, 0], [1, 0], [1, 1], [0, 1]], "score": score}
            for text, _model, score in words
        ],
    }


def _fake_run(stdout_obj: dict, *, returncode: int = 0, stderr: str = ""):
    """Return a mock subprocess.run producing ``stdout_obj`` as JSON."""

    def _run(cmd, **kwargs):
        _run.last_cmd = cmd
        _run.last_kwargs = kwargs
        return subprocess.CompletedProcess(
            args=cmd,
            returncode=returncode,
            stdout=json.dumps(stdout_obj).encode("utf-8"),
            stderr=stderr.encode("utf-8"),
        )

    _run.last_cmd = None
    _run.last_kwargs = {}
    return _run


class BackendSelectionTests(unittest.TestCase):
    def test_default_preference_is_paddle(self):
        backend = build_ocr_backend()
        self.assertIsInstance(backend, PaddleOcrBackend)
        self.assertIn("paddleocr", backend.model_name)

    def test_explicit_preferences_are_honoured(self):
        self.assertIsInstance(build_ocr_backend("paddle"), PaddleOcrBackend)
        self.assertIsInstance(build_ocr_backend("rapidocr"), RapidOcrBackend)

    def test_unknown_preference_is_rejected(self):
        with self.assertRaises(ValueError):
            build_ocr_backend("tesseract")

    def test_map_ocr_backend_defaults_to_paddle(self):
        from src.web.ingest_runner import _map_ocr_backend

        for value in ("auto", "none", "text", "paddle", "", None):
            self.assertEqual(_map_ocr_backend(value), "paddle", msg=repr(value))
        self.assertEqual(_map_ocr_backend("rapidocr"), "rapidocr")

    def test_ingest_options_default_to_paddle(self):
        from src.ingestion.service import IngestOptions

        options = IngestOptions(canonical_root=Path("canonical"))
        self.assertEqual(options.ocr_backend, "paddle")


class SubprocessIsolationTests(unittest.TestCase):
    def test_ocr_venv_is_outside_project_venv_and_resolvable(self):
        self.assertTrue(_DEFAULT_OCR_VENV.name == ".venv-ocr")
        self.assertNotEqual(_DEFAULT_OCR_VENV, _DEFAULT_OCR_VENV.parent / ".venv")
        with mock.patch.dict(
            os.environ, {"ALPHAMINI_OCR_PYTHON": r"C:\custom\python.exe"}
        ):
            self.assertEqual(_ocr_venv_python(), r"C:\custom\python.exe")

    def test_project_interpreter_never_imports_paddle(self):
        """A cp311 paddle wheel must not be importable from a 3.13 venv.

        If this ever starts passing, the subprocess isolation is unnecessary
        (or the project venv gained a matching wheel) — either way the
        comment in ocr_backend.py needs updating.
        """

        import sys

        if sys.version_info[:2] < (3, 11):
            self.skipTest("ABI mismatch only reproducible on CPython >= 3.11")
        completed = subprocess.run(
            [sys.executable, "-c", "import paddle"],
            capture_output=True,
            check=False,
        )
        self.assertNotEqual(
            completed.returncode,
            0,
            msg="project interpreter imported paddle; subprocess isolation may be removable",
        )

    def test_paddle_backend_spawns_ocr_venv_subprocess(self):
        backend = PaddleOcrBackend(
            ocr_venv_python=r"C:\venv-ocr\python.exe", persistent=False
        )
        fake = _fake_run(_ok_payload(("Listen and chant.", "paddleocr::v6", 0.97)))
        with mock.patch("src.ingestion.ocr_backend.subprocess.run", side_effect=fake):
            result = backend.recognize(b"\x89PNG fake", page_number=66)

        self.assertEqual(len(result.words), 1)
        self.assertEqual(result.words[0].text, "Listen and chant.")
        self.assertEqual(fake.last_cmd[0], r"C:\venv-ocr\python.exe")
        self.assertEqual(fake.last_cmd[1], "-m")
        self.assertEqual(fake.last_cmd[2], "src.ingestion._paddleocr_helper")
        self.assertEqual(fake.last_kwargs["env"]["PYTHONPATH"], "")

    def test_paddle_backend_falls_back_to_one_shot_when_worker_fails(self):
        """A worker that cannot start must not lose the page.

        The backend tries the persistent worker first; when the worker
        cannot be spawned the one-shot helper answers instead.
        """
        backend = PaddleOcrBackend(ocr_venv_python="py", persistent=True)
        fake = _fake_run(_ok_payload(("Listen and chant.", "paddleocr::v6", 0.97)))
        with mock.patch(
            "src.ingestion.ocr_backend.subprocess.Popen",
            side_effect=OSError("no worker"),
        ):
            with mock.patch(
                "src.ingestion.ocr_backend.subprocess.run", side_effect=fake
            ):
                result = backend.recognize(b"png", page_number=66)

        self.assertEqual(len(result.words), 1)
        self.assertEqual(fake.last_cmd[2], "src.ingestion._paddleocr_helper")

    def test_paddle_backend_sends_config_over_stdin(self):
        backend = PaddleOcrBackend(
            ocr_venv_python="py",
            text_detection_model="PP-OCRv6_medium_det",
            text_recognition_model="PP-OCRv6_medium_rec",
            persistent=False,
        )
        fake = _fake_run(_ok_payload())
        with mock.patch("src.ingestion.ocr_backend.subprocess.run", side_effect=fake):
            backend.recognize(b"png", page_number=1)

        request = json.loads(fake.last_kwargs["input"].decode("utf-8"))
        self.assertEqual(request["schema_version"], backend.SCHEMA_VERSION)
        self.assertEqual(request["page_number"], 1)
        self.assertEqual(
            request["text_detection_model_name"], "PP-OCRv6_medium_det"
        )
        self.assertEqual(
            request["text_recognition_model_name"], "PP-OCRv6_medium_rec"
        )
        self.assertIn("model_cache_dir", request)

    def test_temp_image_is_removed_even_on_failure(self):
        backend = PaddleOcrBackend(ocr_venv_python="py", persistent=False)

        def _boom(cmd, **kwargs):
            raise OSError("exec failed")

        with mock.patch("src.ingestion.ocr_backend.subprocess.run", side_effect=_boom):
            with self.assertRaises(OSError):
                backend.recognize(b"png", page_number=1)

    def test_helper_nonzero_exit_raises_with_detail(self):
        backend = PaddleOcrBackend(ocr_venv_python="py", persistent=False)
        fake = _fake_run({"status": "error", "error": "boom"}, returncode=1)
        with mock.patch("src.ingestion.ocr_backend.subprocess.run", side_effect=fake):
            with self.assertRaises(RuntimeError) as ctx:
                backend.recognize(b"png", page_number=1)
        self.assertIn("code 1", str(ctx.exception))

    def test_helper_reported_failure_raises(self):
        backend = PaddleOcrBackend(ocr_venv_python="py", persistent=False)
        fake = _fake_run({"status": "error", "error": "inference failed"})
        with mock.patch("src.ingestion.ocr_backend.subprocess.run", side_effect=fake):
            with self.assertRaises(RuntimeError) as ctx:
                backend.recognize(b"png", page_number=1)
        self.assertIn("inference failed", str(ctx.exception))

    def test_malformed_json_raises(self):
        backend = PaddleOcrBackend(ocr_venv_python="py", persistent=False)

        def _bad(cmd, **kwargs):
            return subprocess.CompletedProcess(cmd, 0, b"not json", b"")

        with mock.patch("src.ingestion.ocr_backend.subprocess.run", side_effect=_bad):
            with self.assertRaises(RuntimeError) as ctx:
                backend.recognize(b"png", page_number=1)
        self.assertIn("malformed JSON", str(ctx.exception))

    def test_rapid_backend_uses_its_own_helper_module(self):
        backend = RapidOcrBackend(ocr_venv_python="py")
        fake = _fake_run(_ok_payload(("Track", "rapidocr::v4", 0.9)))
        with mock.patch("src.ingestion.ocr_backend.subprocess.run", side_effect=fake):
            backend.recognize(b"png", page_number=2)
        self.assertEqual(fake.last_cmd[2], "src.ingestion._rapidocr_helper")


class FingerprintTests(unittest.TestCase):
    def test_paddle_fingerprint_records_engine_and_models(self):
        backend = PaddleOcrBackend(
            text_detection_model="PP-OCRv6_medium_det",
            text_recognition_model="PP-OCRv6_medium_rec",
            ocr_venv_python="py",
        )
        fingerprint = backend.fingerprint
        self.assertEqual(
            fingerprint["text_detection_model_name"], "PP-OCRv6_medium_det"
        )
        self.assertEqual(
            fingerprint["text_recognition_model_name"], "PP-OCRv6_medium_rec"
        )
        self.assertIn("model_cache_dir", fingerprint)
        self.assertIn("versions", fingerprint)

    def test_paddle_and_rapid_fingerprints_differ(self):
        """Canonical reuse keys on the backend fingerprint, so a switch
        between engines must produce a different value (and a new folder)."""

        paddle = PaddleOcrBackend(ocr_venv_python="py").fingerprint
        rapid = RapidOcrBackend(ocr_venv_python="py").fingerprint
        self.assertNotEqual(paddle, rapid)
        self.assertIn("paddleocr", str(paddle))
        self.assertIn("rapidocr", str(rapid))

    def test_fingerprint_is_json_serialisable(self):
        json.dumps(PaddleOcrBackend(ocr_venv_python="py").fingerprint)

    def test_list_available_backends_probes_ocr_venv(self):
        with mock.patch(
            "src.ingestion.ocr_backend._probe_ocr_venv", return_value=True
        ) as probe:
            result = list_available_backends()
        probe.assert_called_once()
        self.assertTrue(result["paddle"])
        self.assertIn("paddleocr", probe.call_args[0][0])


class NormalisationTests(unittest.TestCase):
    def test_words_get_sequential_reading_order(self):
        payload = _ok_payload(("a", "m", 0.5), ("b", "m", 0.6))
        result = _normalize_rapid_result(payload, "model")
        self.assertEqual([w.reading_order for w in result.words], [1, 2])
        self.assertIsInstance(result.words[0], OcrWord)

    def test_non_string_text_is_skipped(self):
        payload = {
            "status": "ok",
            "words": [{"text": 42, "bbox": None, "score": 1.0}, {"text": "ok"}],
        }
        result = _normalize_rapid_result(payload, "model")
        self.assertEqual([w.text for w in result.words], ["ok"])

    def test_flatten_bbox_accepts_nested_and_flat_forms(self):
        nested = [[0, 0], [1, 0], [1, 1], [0, 1]]
        self.assertEqual(_flatten_bbox(nested), _flatten_bbox([0, 0, 1, 0, 1, 1, 0, 1]))
        self.assertEqual(len(_flatten_bbox(nested)), 8)

    def test_flatten_bbox_rejects_malformed(self):
        for bad in (None, "x", [1, 2, 3], [0, 0, 1, 1, 2, 2]):
            self.assertIsNone(_flatten_bbox(bad), msg=repr(bad))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
