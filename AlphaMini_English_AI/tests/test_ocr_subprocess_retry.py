"""Tests for OCR subprocess retry-on-transient-error behavior.

Background
----------
PaddlePaddle 3.3.1 + OneDNN intermittently raises
``NotImplementedError: ConvertPirAttribute2RuntimeAttribute not support
[pir::ArrayAttribute<pir::DoubleAttribute>]`` during cold-start init.
Re-running the same OCR request inside a fresh subprocess almost always
succeeds. To keep user-facing jobs robust without hiding real failures,
``src.ingestion.ocr_backend._run_ocr_subprocess`` retries once on
known-transient stderr markers and surfaces a ``RuntimeError`` when the
second attempt also fails (or when the error is not transient).

These tests pin the retry contract:

  * exit-0 on first try → no retry, return immediately
  * exit-1 with a transient marker on try 1, exit-0 on try 2 → retry succeeds
  * exit-1 with a transient marker on both tries → raise RuntimeError
  * exit-1 with a non-transient stderr (e.g. missing image) → no retry, raise
  * markers in the stderr are matched case-sensitively (substring)
"""

from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from src.ingestion.ocr_backend import (
    _HELPER_MODULE,
    _run_ocr_subprocess,
    _should_retry_stderr,
)


def _completed(returncode: int, stdout: str = "", stderr: str = "") -> mock.Mock:
    """Build a mock CompletedProcess with the given exit/stdout/stderr."""

    proc = mock.Mock(spec=subprocess.CompletedProcess)
    proc.returncode = returncode
    proc.stdout = stdout.encode("utf-8")
    proc.stderr = stderr.encode("utf-8")
    return proc


class TestShouldRetryStderr(unittest.TestCase):
    """Pure string detection — no subprocess, no I/O."""

    def test_onednn_double_attribute_marks_retry(self) -> None:
        self.assertTrue(
            _should_retry_stderr(
                "NotImplementedError: ConvertPirAttribute2RuntimeAttribute "
                "not support [pir::ArrayAttribute<pir::DoubleAttribute>]"
            )
        )

    def test_missing_model_files_marks_retry(self) -> None:
        self.assertTrue(
            _should_retry_stderr(
                "INFO: Could not find files for the given pattern(s)."
            )
        )

    def test_generic_init_failure_marks_retry(self) -> None:
        self.assertTrue(_should_retry_stderr("PaddleOCR init failed: foo"))

    def test_missing_image_path_does_not_mark_retry(self) -> None:
        self.assertFalse(
            _should_retry_stderr(
                "image_path missing or not a file: '/tmp/does-not-exist.png'"
            )
        )

    def test_empty_stderr_does_not_mark_retry(self) -> None:
        self.assertFalse(_should_retry_stderr(""))

    def test_malformed_request_does_not_mark_retry(self) -> None:
        # Real permanent failure must surface, not be retried indefinitely.
        self.assertFalse(_should_retry_stderr("Malformed JSON request: ..."))


class TestRunOcrSubprocessHappyPath(unittest.TestCase):
    """No retry when first attempt succeeds."""

    def test_first_attempt_ok_returns_immediately(self) -> None:
        ok_proc = _completed(0, stdout=json.dumps({"status": "ok"}))
        with mock.patch(
            "src.ingestion.ocr_backend.subprocess.run", return_value=ok_proc
        ) as run_mock:
            result = _run_ocr_subprocess(
                python="python",
                helper_module=_HELPER_MODULE,
                request_payload={"k": "v"},
                project_root=Path("."),
                timeout=30.0,
                label="PaddleOCR",
            )
        self.assertIs(result, ok_proc)
        self.assertEqual(run_mock.call_count, 1)


class TestRunOcrSubprocessRetry(unittest.TestCase):
    """Retry semantics on transient errors."""

    def test_transient_error_then_success_retries_once(self) -> None:
        fail_proc = _completed(
            1,
            stderr="ConvertPirAttribute2RuntimeAttribute not support "
            "[pir::ArrayAttribute<pir::DoubleAttribute>]",
        )
        ok_proc = _completed(0, stdout=json.dumps({"status": "ok"}))
        with mock.patch(
            "src.ingestion.ocr_backend.subprocess.run",
            side_effect=[fail_proc, ok_proc],
        ) as run_mock:
            result = _run_ocr_subprocess(
                python="python",
                helper_module=_HELPER_MODULE,
                request_payload={"k": "v"},
                project_root=Path("."),
                timeout=30.0,
                label="PaddleOCR",
            )
        self.assertIs(result, ok_proc)
        self.assertEqual(run_mock.call_count, 2)

    def test_two_transient_failures_raise_runtime_error(self) -> None:
        transient = _completed(
            1, stderr="ConvertPirAttribute2RuntimeAttribute not support [..]"
        )
        with mock.patch(
            "src.ingestion.ocr_backend.subprocess.run", return_value=transient
        ) as run_mock:
            with self.assertRaises(RuntimeError) as ctx:
                _run_ocr_subprocess(
                    python="python",
                    helper_module=_HELPER_MODULE,
                    request_payload={"k": "v"},
                    project_root=Path("."),
                    timeout=30.0,
                    label="PaddleOCR",
                )
        self.assertIn("PaddleOCR helper exited with code 1", str(ctx.exception))
        # Two attempts, then surface — never silently loop forever.
        self.assertEqual(run_mock.call_count, 2)

    def test_non_transient_error_does_not_retry(self) -> None:
        permanent = _completed(
            1, stderr="image_path missing or not a file: '/x.png'"
        )
        with mock.patch(
            "src.ingestion.ocr_backend.subprocess.run", return_value=permanent
        ) as run_mock:
            with self.assertRaises(RuntimeError):
                _run_ocr_subprocess(
                    python="python",
                    helper_module=_HELPER_MODULE,
                    request_payload={"k": "v"},
                    project_root=Path("."),
                    timeout=30.0,
                    label="PaddleOCR",
                )
        # No retry when the error isn't a known transient marker.
        self.assertEqual(run_mock.call_count, 1)

    def test_max_attempts_three_runs_three_times_then_raises(self) -> None:
        transient = _completed(
            1, stderr="PaddleOCR init failed: cold start hiccup"
        )
        with mock.patch(
            "src.ingestion.ocr_backend.subprocess.run", return_value=transient
        ) as run_mock:
            with self.assertRaises(RuntimeError):
                _run_ocr_subprocess(
                    python="python",
                    helper_module=_HELPER_MODULE,
                    request_payload={"k": "v"},
                    project_root=Path("."),
                    timeout=30.0,
                    label="PaddleOCR",
                    max_attempts=3,
                )
        self.assertEqual(run_mock.call_count, 3)


class TestRunOcrSubprocessWiring(unittest.TestCase):
    """Verify the helper is invoked with the expected subprocess contract."""

    def test_subprocess_invocation_shape(self) -> None:
        ok_proc = _completed(0, stdout=json.dumps({"status": "ok"}))
        with mock.patch(
            "src.ingestion.ocr_backend.subprocess.run", return_value=ok_proc
        ) as run_mock:
            _run_ocr_subprocess(
                python="C:/fake/python.exe",
                helper_module="src.ingestion._paddleocr_helper",
                request_payload={"schema_version": 1, "image_path": "/x.png"},
                project_root=Path("D:/proj"),
                timeout=42.0,
                label="PaddleOCR",
            )
        self.assertEqual(run_mock.call_count, 1)
        call = run_mock.call_args
        # Positional/keyword args — first positional is the command list.
        cmd = call.args[0] if call.args else call.kwargs.get("args") or []
        self.assertEqual(
            cmd, ["C:/fake/python.exe", "-m", "src.ingestion._paddleocr_helper"]
        )
        # PYTHONPATH must be cleared so .venv doesn't pollute .venv-ocr.
        env = call.kwargs.get("env", {})
        self.assertEqual(env.get("PYTHONPATH", "<missing>"), "")
        # Input must be the JSON-encoded request payload.
        payload = call.kwargs.get("input")
        if payload is not None:
            decoded = (
                payload.decode("utf-8")
                if isinstance(payload, (bytes, bytearray))
                else payload
            )
            self.assertEqual(json.loads(decoded)["schema_version"], 1)
        self.assertEqual(call.kwargs.get("timeout"), 42.0)
        self.assertFalse(call.kwargs.get("check", True))


if __name__ == "__main__":
    unittest.main()
