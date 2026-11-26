"""Tests for the persistent OCR worker.

The worker keeps a PaddleOCR helper process alive so the models stay
loaded across pages.  The tests below never start a real PaddleOCR — they
drive the worker with a stub helper module so the transport contract can
be checked deterministically.
"""

from __future__ import annotations

import json
import subprocess
import sys
import textwrap
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from src.ingestion.ocr_backend import _PersistentOcrWorker


STUB_HELPER = textwrap.dedent(
    '''
    """Stub helper: echoes a fixed answer, or fails when asked to."""
    import json
    import sys

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        request = json.loads(line)
        if request.get("op") == "shutdown":
            print(json.dumps({"status": "ok", "words": []}), flush=True)
            break
        if request.get("fail"):
            print(json.dumps({"status": "error", "error": "boom"}), flush=True)
            continue
        print(
            json.dumps(
                {
                    "status": "ok",
                    "words": [
                        {"text": request.get("echo", "?"), "score": 1.0}
                    ],
                }
            ),
            flush=True,
        )
    '''
).strip()


class PersistentOcrWorkerTests(unittest.TestCase):
    def _write_stub(self, directory: Path) -> Path:
        module = directory / "stub_helper.py"
        module.write_text(STUB_HELPER, encoding="utf-8")
        return module

    def _worker(self, directory: Path, module: Path) -> _PersistentOcrWorker:
        return _PersistentOcrWorker(
            python=sys.executable,
            helper_module=module.stem,
            project_root=directory,
            timeout=30.0,
            label="Stub",
        )

    def test_worker_answers_many_requests_on_one_process(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            module = self._write_stub(root)
            worker = self._worker(root, module)
            try:
                first = worker.request({"echo": "one"})
                second = worker.request({"echo": "two"})
            finally:
                worker.close()

            self.assertEqual("ok", first["status"])
            self.assertEqual("one", first["words"][0]["text"])
            self.assertEqual("two", second["words"][0]["text"])

    def test_worker_reuses_the_same_process(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            module = self._write_stub(root)
            worker = self._worker(root, module)
            try:
                worker.request({"echo": "a"})
                process = worker._process
                worker.request({"echo": "b"})
                self.assertIs(process, worker._process)
            finally:
                worker.close()

    def test_worker_error_response_raises(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            module = self._write_stub(root)
            worker = self._worker(root, module)
            try:
                with self.assertRaises(RuntimeError) as ctx:
                    worker.request({"fail": True})
            finally:
                worker.close()
            self.assertIn("boom", str(ctx.exception))

    def test_worker_survives_a_dead_process(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            module = self._write_stub(root)
            worker = self._worker(root, module)
            try:
                worker.request({"echo": "a"})
                worker._process.kill()
                worker._process.wait(timeout=10)
                # The next request must respawn the worker and succeed.
                response = worker.request({"echo": "b"})
            finally:
                worker.close()
            self.assertEqual("b", response["words"][0]["text"])

    def test_close_is_idempotent(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            module = self._write_stub(root)
            worker = self._worker(root, module)
            worker.request({"echo": "a"})
            worker.close()
            worker.close()
            self.assertIsNone(worker._process)

    def test_close_terminates_the_helper_process(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            module = self._write_stub(root)
            worker = self._worker(root, module)
            worker.request({"echo": "a"})
            process = worker._process
            worker.close()
            self.assertIsNotNone(process.poll())
            self.assertIsNotNone(process.returncode)


if __name__ == "__main__":
    unittest.main()
