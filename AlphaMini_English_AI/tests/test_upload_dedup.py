"""Test dedup identity cho upload PDF — Phase 11.6.

Mục tiêu: verify rằng dedup theo (sha, page_selection, pipeline_fingerprint)
đúng các case:
- Cùng SHA + cùng selection + cùng pipeline → CACHE_HIT.
- Cùng SHA + khác selection → 2 job khác nhau.
- Cùng SHA + cùng selection nhưng pipeline khác → job mới.
- ALL khác list '[1,2,3]' → 2 job.

Test chạy trực tiếp các helper + FastAPI TestClient với isolated DB.
"""
from __future__ import annotations

import io
import os
from pathlib import Path

import pytest

# --- DB isolation setup ---------------------------------------------------

@pytest.fixture(autouse=True)
def isolated_db(monkeypatch, tmp_path: Path):
    """Mỗi test dùng 1 DB riêng. Re-init schema từ đầu."""
    from src.web import db

    dbp = tmp_path / "test.db"
    monkeypatch.setattr(db, "DEFAULT_DB_PATH", dbp)
    db.init_db(dbp)
    yield dbp


@pytest.fixture(autouse=True)
def isolated_upload_store(monkeypatch, tmp_path: Path):
    """Re-point upload_store để không ghi vào data/web/uploads thật."""
    from src.web import upload_store

    real_dir = tmp_path / "uploads"
    real_dir.mkdir()
    monkeypatch.setattr(upload_store, "UPLOAD_ROOT", real_dir)


@pytest.fixture(autouse=True)
def stub_runner(monkeypatch):
    """Tránh thread thật chạy pipeline ingest.

    Trả về True (như success) và set job SUCCESS ngay để test dedup.
    """
    from src.web import db as webdb
    from src.web import ingest_runner

    def _fake_schedule(*, job_id: str, **_kwargs) -> bool:
        webdb.update_job(job_id, status="SUCCESS", finished=True, duration_ms=1)
        return True

    monkeypatch.setattr(ingest_runner, "schedule", _fake_schedule)


@pytest.fixture
def client():
    """FastAPI TestClient với DB đã isolate."""
    from fastapi.testclient import TestClient

    from src.web.app import create_app

    app = create_app()
    return TestClient(app)


# --- helpers --------------------------------------------------------------

def _pdf_bytes(content: bytes = b"%PDF-1.4 test body") -> bytes:
    """Bytes 'PDF' tối thiểu — chỉ cần SHA ổn định."""
    return content


def _upload(client, content: bytes, pages_from: int = 1, pages_to: int = 0):
    """Helper POST /api/upload. Trả về response JSON."""
    return client.post(
        "/api/upload",
        files={"file": ("book.pdf", io.BytesIO(content), "application/pdf")},
        data={"pages_from": str(pages_from), "pages_to": str(pages_to)},
    )


# --- unit tests cho helpers ----------------------------------------------

def test_page_selection_normalize_all():
    from src.web.page_selection import normalize_page_selection

    sel, fp = normalize_page_selection(pages_from=1, pages_to=0)
    assert sel == "ALL"
    assert isinstance(fp, str) and len(fp) == 16


def test_page_selection_normalize_range():
    from src.web.page_selection import normalize_page_selection

    sel1, fp1 = normalize_page_selection(pages_from=1, pages_to=3)
    sel2, fp2 = normalize_page_selection(pages_from=1, pages_to=3)
    assert sel1 == "[1,2,3]"
    assert sel1 == sel2
    assert fp1 == fp2


def test_page_selection_normalize_different_ranges():
    from src.web.page_selection import normalize_page_selection

    _, fp_a = normalize_page_selection(pages_from=1, pages_to=2)
    _, fp_b = normalize_page_selection(pages_from=3, pages_to=5)
    assert fp_a != fp_b


def test_page_selection_all_vs_range_different():
    from src.web.page_selection import normalize_page_selection

    _, fp_all = normalize_page_selection(pages_from=1, pages_to=0)
    _, fp_range = normalize_page_selection(pages_from=1, pages_to=3)
    assert fp_all != fp_range


def test_pipeline_fingerprint_stable():
    from src.web.pipeline_fingerprint import compute_pipeline_fingerprint

    fp1 = compute_pipeline_fingerprint()
    fp2 = compute_pipeline_fingerprint()
    assert fp1 == fp2
    assert len(fp1) == 16


def test_pipeline_fingerprint_changes_when_module_version_changes(monkeypatch):
    """Nếu 1 module đổi __version__, fingerprint đổi."""
    from src.web import pipeline_fingerprint as pf
    import src.canonical.service as cs

    monkeypatch.setattr(cs, "__version__", "0.0.1", raising=False)
    fp1 = pf.compute_pipeline_fingerprint()
    monkeypatch.setattr(cs, "__version__", "999.999.999", raising=False)
    fp2 = pf.compute_pipeline_fingerprint()
    assert fp1 != fp2


# --- DB-level dedup -------------------------------------------------------

def test_db_find_succeeded_job_returns_none_for_new_sha():
    from src.web import db as webdb

    out = webdb.find_succeeded_job(
        source_sha256="newhash" + "0" * 56,
        page_selection_fingerprint="abcdef0123456789",
        pipeline_fingerprint="1234567890abcdef",
    )
    assert out is None


def test_db_find_succeeded_job_matches_identity():
    from src.web import db as webdb
    from src.web.page_selection import normalize_page_selection
    from src.web.pipeline_fingerprint import compute_pipeline_fingerprint

    sha = "deadbeef" * 8
    sel, sel_fp = normalize_page_selection(pages_from=1, pages_to=3)
    pipe_fp = compute_pipeline_fingerprint()

    upload_id = webdb.insert_upload(
        filename="a.pdf", sha256=sha, size_bytes=100,
        stored_path="/tmp/a.pdf",
    )
    job_id = webdb.insert_job(
        upload_id,
        source_sha256=sha,
        pages_from=1, pages_to=3,
        page_selection=sel,
        page_selection_fingerprint=sel_fp,
        pipeline_fingerprint=pipe_fp,
    )
    webdb.update_job(job_id, status="SUCCESS", finished=True, duration_ms=10)

    found = webdb.find_succeeded_job(
        source_sha256=sha,
        page_selection_fingerprint=sel_fp,
        pipeline_fingerprint=pipe_fp,
    )
    assert found is not None
    assert found.id == job_id


def test_db_find_succeeded_job_ignores_legacy_jobs():
    """Job insert cũ (không fingerprint) không nên cache-hit cho request mới."""
    from src.web import db as webdb
    from src.web.page_selection import normalize_page_selection
    from src.web.pipeline_fingerprint import compute_pipeline_fingerprint

    sha = "cafebabe" * 8
    sel_fp = normalize_page_selection(pages_from=1, pages_to=2)[1]
    pipe_fp = compute_pipeline_fingerprint()

    upload_id = webdb.insert_upload(
        filename="b.pdf", sha256=sha, size_bytes=200,
        stored_path="/tmp/b.pdf",
    )
    # insert_job kiểu cũ, không truyền identity
    legacy_id = webdb.insert_job(upload_id)
    webdb.update_job(legacy_id, status="SUCCESS", finished=True, duration_ms=10)

    found = webdb.find_succeeded_job(
        source_sha256=sha,
        page_selection_fingerprint=sel_fp,
        pipeline_fingerprint=pipe_fp,
    )
    assert found is None  # legacy job bị bỏ qua


# --- HTTP-level integration -----------------------------------------------

def test_same_sha_same_range_runs_again_after_bug5_6(client):
    """Bug 5.6 fix: re-uploading the same SHA + same range no longer
    short-circuits via ``find_succeeded_job`` cache hit — it always
    spawns a fresh ingest job so the dataset / KB state can be updated
    deterministically. See ``docs/phase13/`` and Bug 5.6 commit."""
    body = _pdf_bytes(b"%PDF-1.4 content-A")
    r1 = _upload(client, body, pages_from=1, pages_to=2)
    assert r1.status_code == 200
    assert r1.json()["deduplicated"] is False

    r2 = _upload(client, body, pages_from=1, pages_to=2)
    assert r2.status_code == 200
    # Re-upload must always re-run (Bug 5.6) — no short-circuit.
    assert r2.json()["deduplicated"] is False
    # New job_id (otherwise the dedup is wrong on the OTHER axis).
    assert r1.json()["job_id"] != r2.json()["job_id"]


def test_same_sha_different_range_runs_again(client):
    body = _pdf_bytes(b"%PDF-1.4 content-B")
    r1 = _upload(client, body, pages_from=1, pages_to=2)
    assert r1.json()["deduplicated"] is False
    r2 = _upload(client, body, pages_from=3, pages_to=5)
    # khác range → job mới, không cache-hit
    assert r2.json()["deduplicated"] is False
    # 2 job khác nhau
    assert r1.json()["job_id"] != r2.json()["job_id"]


def test_all_vs_range_runs_again(client):
    body = _pdf_bytes(b"%PDF-1.4 content-C")
    r1 = _upload(client, body, pages_from=1, pages_to=0)  # ALL
    assert r1.json()["deduplicated"] is False
    r2 = _upload(client, body, pages_from=1, pages_to=3)  # range
    assert r2.json()["deduplicated"] is False
    assert r1.json()["job_id"] != r2.json()["job_id"]


def test_same_sha_different_pipeline_runs_again(monkeypatch, client):
    """Cùng SHA + cùng selection nhưng pipeline_fingerprint khác → job mới."""
    import src.canonical.service as cs
    from src.web import pipeline_fingerprint as pf

    # Gắn version cũ trước để test r1 ổn định
    monkeypatch.setattr(cs, "__version__", "0.0.1", raising=False)
    fp_baseline = pf.compute_pipeline_fingerprint()

    body = _pdf_bytes(b"%PDF-1.4 content-D")
    r1 = _upload(client, body, pages_from=1, pages_to=3)
    assert r1.json()["deduplicated"] is False

    # Đổi version → fingerprint đổi
    monkeypatch.setattr(cs, "__version__", "9999.0.0", raising=False)
    fp_new = pf.compute_pipeline_fingerprint()
    assert fp_new != fp_baseline

    r2 = _upload(client, body, pages_from=1, pages_to=3)
    assert r2.json()["deduplicated"] is False
    assert r1.json()["job_id"] != r2.json()["job_id"]


def test_backward_compat_insert_job_without_identity(client):
    """insert_job(upload_id) cũ vẫn hoạt động — không phá code khác."""
    from src.web import db as webdb

    upload_id = webdb.insert_upload(
        filename="legacy.pdf", sha256="abc" * 22, size_bytes=100,
        stored_path="/tmp/legacy.pdf",
    )
    job_id = webdb.insert_job(upload_id)  # kiểu cũ
    job = webdb.get_job(job_id)
    assert job is not None
    # cột mới = None, không crash
    assert job.source_sha256 is None
    assert job.page_selection is None
