"""Test migration v2 cho dedup identity columns — Phase 11.6.

Mục tiêu:
- Fresh DB: schema_version = 2, có các cột mới + index idx_job_identity.
- Legacy DB (v1, đã có upload + job không fingerprint): upgrade v2 OK,
  các row cũ giữ nguyên, cột mới = NULL.
- Index idx_job_identity + idx_job_upload_created tồn tại.
"""
from __future__ import annotations

import sqlite3
import tempfile
import time
from pathlib import Path

import pytest

from src.web import db
from src.web.db import LATEST_SCHEMA_VERSION


@pytest.fixture
def tmp_db(monkeypatch, tmp_path: Path) -> Path:
    """Mỗi test dùng 1 DB riêng, override DEFAULT_DB_PATH."""
    dbp = tmp_path / "test.db"
    monkeypatch.setattr(db, "DEFAULT_DB_PATH", dbp)
    return dbp


def test_fresh_db_applies_v2(tmp_db: Path) -> None:
    v = db.init_db(tmp_db)
    assert v == LATEST_SCHEMA_VERSION
    info = db.db_status(tmp_db)
    assert info["schema_version"] == LATEST_SCHEMA_VERSION


def test_v2_creates_new_columns(tmp_db: Path) -> None:
    db.init_db(tmp_db)
    with db.connect(tmp_db) as con:
        cols = {r["name"] for r in con.execute("PRAGMA table_info(ingest_job)")}
    expected = {
        "source_sha256",
        "pages_from",
        "pages_to",
        "page_selection",
        "page_selection_fingerprint",
        "pipeline_fingerprint",
    }
    missing = expected - cols
    assert not missing, f"missing columns: {missing}"


def test_v2_creates_indexes(tmp_db: Path) -> None:
    db.init_db(tmp_db)
    with db.connect(tmp_db) as con:
        idx = {
            r["name"]
            for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='index' "
                "AND tbl_name='ingest_job'"
            )
        }
    assert "idx_job_identity" in idx
    assert "idx_job_upload_created" in idx


def test_legacy_v1_upgrades_to_v2_preserves_data(tmp_db: Path) -> None:
    """Mô phỏng DB cũ (chỉ có schema v1), gọi init_db → schema v2, row cũ giữ nguyên."""
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with sqlite3.connect(str(tmp_db)) as con:
        con.executescript(db.MIGRATIONS[0][2])
        con.execute(
            "INSERT INTO schema_version (version, applied_at, description) "
            "VALUES (?, ?, ?)",
            (1, now, db.MIGRATIONS[0][1]),
        )
        con.execute(
            "INSERT INTO upload (filename, sha256, size_bytes, status, stored_path, "
            "created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
            ("legacy.pdf", "abc123" * 11, 999, "SUCCESS", "/tmp/legacy.pdf", now, now),
        )
        con.execute(
            "INSERT INTO ingest_job (id, upload_id, status, progress_events, "
            "created_at, updated_at) VALUES (?,?,?,?,?,?)",
            ("legacyjob001", 1, "SUCCESS", "[]", now, now),
        )
        con.commit()

    # Run init_db again — should apply v2, v3, and v5, not break legacy data
    v = db.init_db(tmp_db)
    assert v == LATEST_SCHEMA_VERSION

    with sqlite3.connect(str(tmp_db)) as con:
        con.row_factory = sqlite3.Row
        row = con.execute(
            "SELECT id, source_sha256, page_selection, page_selection_fingerprint, "
            "pipeline_fingerprint, status FROM ingest_job WHERE id=?",
            ("legacyjob001",),
        ).fetchone()

    # Legacy row preserved, new columns NULL
    assert row["id"] == "legacyjob001"
    assert row["status"] == "SUCCESS"
    assert row["source_sha256"] is None
    assert row["page_selection"] is None
    assert row["page_selection_fingerprint"] is None
    assert row["pipeline_fingerprint"] is None
