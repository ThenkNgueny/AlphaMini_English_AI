"""Tests cho /api/ingest (async background-thread ingest PDF → Fuseki).

Chỉ test:
  - validation (file missing, book_id missing, wrong type)
  - queue behavior (return QUEUED ngay, không block)
  - state status progression (IDLE → RUNNING → SUCCESS/FAILED)
  - concurrent guard (409 nếu worker đang chạy)

KHÔNG chạy scripts.ingest_book thật — monkeypatch subprocess.run.
"""
from __future__ import annotations

import io
import threading
import time
from typing import Any
from unittest.mock import patch, MagicMock

import pytest
from fastapi.testclient import TestClient

from src.ingestion.web import app, state


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture(autouse=True)
def reset_state():
    """Đảm bảo mỗi test bắt đầu với state clean (không có worker chạy)."""
    # Drain state về idle (chờ worker cũ nếu có)
    if state.worker and state.worker.is_alive():
        # Wait tối đa 1s cho worker cũ kết thúc
        state.stop_event.set() if state.stop_event else None
        state.worker.join(timeout=1.0)
    state.status = "IDLE"
    state.error = None
    state.result_summary = {}
    state.progress = {"completed": 0, "total": 0}
    state.logs = []
    state.worker = None
    state.stop_event = None
    yield


# --- Validation ---

def test_ingest_missing_book_id(client):
    """Thiếu book_id → 422."""
    pdf = io.BytesIO(b"%PDF-1.4\nfake pdf content")
    r = client.post(
        "/api/ingest",
        files={"pdf": ("test.pdf", pdf, "application/pdf")},
    )
    assert r.status_code == 422


def test_ingest_missing_pdf(client):
    """Thiếu pdf → 422."""
    r = client.post("/api/ingest", data={"book_id": "gs-g3-b1"})
    assert r.status_code == 422


# --- Happy path (mock subprocess) ---

def test_ingest_returns_queued_immediately(client):
    """POST /api/ingest phải trả {status:"QUEUED",...} ngay, không block."""
    fake_result = MagicMock()
    fake_result.returncode = 0
    fake_result.stdout = "Pipeline finished.\nUpload 42 triples.\n"
    fake_result.stderr = ""

    with patch("src.ingestion.web.subprocess.run", return_value=fake_result):
        pdf = io.BytesIO(b"%PDF-1.4\nfake")
        r = client.post(
            "/api/ingest",
            data={"book_id": "gs-g3-b1"},
            files={"pdf": ("gs-g3-b1.pdf", pdf, "application/pdf")},
        )

    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "QUEUED"
    assert body["book_id"] == "gs-g3-b1"
    assert body["poll_url"] == "/api/state"
    assert "pdf_path" in body


def test_ingest_worker_runs_subprocess(client):
    """Worker thread phải gọi subprocess.run với đúng command."""
    fake_result = MagicMock()
    fake_result.returncode = 0
    fake_result.stdout = "OK"
    fake_result.stderr = ""

    with patch("src.ingestion.web.subprocess.run", return_value=fake_result) as mock_run:
        pdf = io.BytesIO(b"%PDF-1.4\nfake")
        r = client.post(
            "/api/ingest",
            data={"book_id": "gs-g3-b1"},
            files={"pdf": ("test.pdf", pdf, "application/pdf")},
        )

    assert r.status_code == 200
    # Đợi worker chạy xong (max 2s)
    if state.worker:
        state.worker.join(timeout=2.0)

    # Subprocess đã được gọi
    assert mock_run.called
    cmd = mock_run.call_args[0][0]
    assert "--pdf" in cmd
    assert "--book-id" in cmd
    assert "gs-g3-b1" in cmd


def test_ingest_polls_state_after_worker_succeeds(client):
    """Sau QUEUED, poll /api/state vài lần — phải thấy status=SUCCESS cuối cùng."""
    fake_result = MagicMock()
    fake_result.returncode = 0
    fake_result.stdout = "OK"
    fake_result.stderr = ""

    with patch("src.ingestion.web.subprocess.run", return_value=fake_result):
        pdf = io.BytesIO(b"%PDF-1.4\nfake")
        r = client.post(
            "/api/ingest",
            data={"book_id": "gs-g3-b1"},
            files={"pdf": ("test.pdf", pdf, "application/pdf")},
        )
    assert r.status_code == 200

    # Đợi worker (max 3s)
    for _ in range(30):
        if state.worker is None or not state.worker.is_alive():
            break
        time.sleep(0.1)

    s = client.get("/api/state").json()
    assert s["status"] == "SUCCESS"
    assert s["result_summary"]["mode"] == "INGEST"
    assert s["result_summary"]["book_id"] == "gs-g3-b1"
    assert s["result_summary"]["returncode"] == 0


def test_ingest_worker_failure_sets_status_failed(client):
    """Nếu subprocess exit != 0 → state.status = FAILED."""
    fake_result = MagicMock()
    fake_result.returncode = 1
    fake_result.stdout = "Some output"
    fake_result.stderr = "Some error"

    with patch("src.ingestion.web.subprocess.run", return_value=fake_result):
        pdf = io.BytesIO(b"%PDF-1.4\nfake")
        r = client.post(
            "/api/ingest",
            data={"book_id": "gs-g3-b1"},
            files={"pdf": ("test.pdf", pdf, "application/pdf")},
        )
    assert r.status_code == 200

    if state.worker:
        state.worker.join(timeout=2.0)

    s = client.get("/api/state").json()
    assert s["status"] == "FAILED"
    assert "exit=1" in (s.get("error") or "")


def test_ingest_worker_exception_sets_failed(client):
    """Subprocess raises exception → status FAILED + error captured."""
    with patch("src.ingestion.web.subprocess.run", side_effect=RuntimeError("boom")):
        pdf = io.BytesIO(b"%PDF-1.4\nfake")
        r = client.post(
            "/api/ingest",
            data={"book_id": "gs-g3-b1"},
            files={"pdf": ("test.pdf", pdf, "application/pdf")},
        )
    assert r.status_code == 200

    if state.worker:
        state.worker.join(timeout=2.0)

    s = client.get("/api/state").json()
    assert s["status"] == "FAILED"
    assert "RuntimeError" in s["error"]
    assert "boom" in s["error"]


# --- Concurrent guard ---

def test_ingest_rejects_concurrent_request(client):
    """Nếu đã có worker đang chạy → 409 Conflict."""
    # Bắt đầu 1 long-running worker
    fake_slow = MagicMock()
    done_flag = threading.Event()
    def slow_run(*args, **kwargs):
        done_flag.wait(timeout=5.0)
        fake_result = MagicMock()
        fake_result.returncode = 0
        fake_result.stdout = "OK"
        fake_result.stderr = ""
        return fake_result
    fake_slow.side_effect = slow_run

    with patch("src.ingestion.web.subprocess.run", side_effect=slow_run):
        pdf1 = io.BytesIO(b"%PDF-1.4\nfirst")
        r1 = client.post(
            "/api/ingest",
            data={"book_id": "gs-g3-b1"},
            files={"pdf": ("first.pdf", pdf1, "application/pdf")},
        )
        assert r1.status_code == 200
        assert r1.json()["status"] == "QUEUED"

        # Đợi 50ms cho worker spin up
        time.sleep(0.05)
        assert state.worker and state.worker.is_alive()

        # Request thứ 2 trong khi worker 1 còn chạy
        pdf2 = io.BytesIO(b"%PDF-1.4\nsecond")
        r2 = client.post(
            "/api/ingest",
            data={"book_id": "gs-g3-b2"},
            files={"pdf": ("second.pdf", pdf2, "application/pdf")},
        )
        assert r2.status_code == 409

    # Cleanup
    done_flag.set()
    if state.worker:
        state.worker.join(timeout=2.0)
