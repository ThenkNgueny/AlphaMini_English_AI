"""Test migration v3 cho fuseki_graph_uri column — Phase 11.7.

Mục tiêu:
- Fresh DB: schema_version = 3, có cột fuseki_graph_uri + index idx_job_graph_uri.
- Legacy DB (v2) upgrade lên v3 OK, cột mới = NULL cho row cũ.
- update_job(chỉ fuseki_graph_uri=...) ghi đúng giá trị, clear_fuseki_graph_uri=True → NULL.
- _row_to_job trả fuseki_graph_uri (None khi row legacy, value khi set).
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

import pytest

from src.web import db
from src.web.db import LATEST_SCHEMA_VERSION


@pytest.fixture
def tmp_db(monkeypatch, tmp_path: Path) -> Path:
    dbp = tmp_path / "test.db"
    monkeypatch.setattr(db, "DEFAULT_DB_PATH", dbp)
    return dbp


def test_fresh_db_applies_v3(tmp_db: Path) -> None:
    v = db.init_db(tmp_db)
    # The schema is versioned; the latest migration adds the KB sync
    # bookkeeping columns (v6).
    assert v == LATEST_SCHEMA_VERSION
    info = db.db_status(tmp_db)
    assert info["schema_version"] == LATEST_SCHEMA_VERSION


def test_v3_creates_fuseki_graph_uri_column(tmp_db: Path) -> None:
    db.init_db(tmp_db)
    with db.connect(tmp_db) as con:
        cols = {r["name"] for r in con.execute("PRAGMA table_info(ingest_job)")}
    assert "fuseki_graph_uri" in cols


def test_v3_creates_index_on_fuseki_graph_uri(tmp_db: Path) -> None:
    db.init_db(tmp_db)
    with db.connect(tmp_db) as con:
        idx = {
            r["name"]
            for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='index' "
                "AND tbl_name='ingest_job'"
            )
        }
    assert "idx_job_graph_uri" in idx


def test_legacy_v2_upgrades_to_v3_preserves_fuseki_null(tmp_db: Path) -> None:
    """Mô phỏng DB v2 (chỉ apply v1+v2), gọi init_db → schema v3, fuseki_graph_uri = NULL."""
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with sqlite3.connect(str(tmp_db)) as con:
        con.executescript(db.MIGRATIONS[0][2])
        con.executescript(db.MIGRATIONS[1][2])
        con.execute(
            "INSERT INTO schema_version (version, applied_at, description) "
            "VALUES (?, ?, ?), (?, ?, ?)",
            (1, now, db.MIGRATIONS[0][1], 2, now, db.MIGRATIONS[1][1]),
        )
        con.execute(
            "INSERT INTO upload (filename, sha256, size_bytes, status, stored_path, "
            "created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
            ("legacy2.pdf", "f" * 64, 999, "SUCCESS", "/tmp/legacy2.pdf", now, now),
        )
        con.execute(
            "INSERT INTO ingest_job (id, upload_id, status, progress_events, "
            "source_sha256, pages_from, pages_to, "
            "page_selection, page_selection_fingerprint, pipeline_fingerprint, "
            "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "legacyjob002", 1, "SUCCESS", "[]",
                "f" * 64, 1, 2, "[1,2]", "abc", "def",
                now, now,
            ),
        )
        con.commit()

    v = db.init_db(tmp_db)
    assert v == LATEST_SCHEMA_VERSION

    with sqlite3.connect(str(tmp_db)) as con:
        con.row_factory = sqlite3.Row
        row = con.execute(
            "SELECT id, fuseki_graph_uri FROM ingest_job WHERE id=?",
            ("legacyjob002",),
        ).fetchone()
    assert row["fuseki_graph_uri"] is None  # legacy row, NULL after upgrade


def test_update_job_sets_and_clears_fuseki_graph_uri(tmp_db: Path) -> None:
    db.init_db(tmp_db)
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with db.connect(tmp_db) as con:
        con.execute(
            "INSERT INTO upload (filename, sha256, size_bytes, status, stored_path, "
            "created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
            ("u.pdf", "a" * 64, 100, "RECEIVED", "/tmp/u.pdf", now, now),
        )
        con.execute(
            "INSERT INTO ingest_job (id, upload_id, status, progress_events, "
            "created_at, updated_at) VALUES (?,?,?,?,?,?)",
            ("jobxyz", 1, "QUEUED", "[]", now, now),
        )

    # set
    db.update_job("jobxyz", fuseki_graph_uri="urn:alphamini:web:abc12345")
    j = db.get_job("jobxyz")
    assert j.fuseki_graph_uri == "urn:alphamini:web:abc12345"

    # clear
    db.update_job("jobxyz", clear_fuseki_graph_uri=True)
    j = db.get_job("jobxyz")
    assert j.fuseki_graph_uri is None


def test_row_to_job_returns_fuseki_graph_uri(tmp_db: Path) -> None:
    db.init_db(tmp_db)
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with db.connect(tmp_db) as con:
        con.execute(
            "INSERT INTO upload (filename, sha256, size_bytes, status, stored_path, "
            "created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
            ("u2.pdf", "b" * 64, 100, "RECEIVED", "/tmp/u2.pdf", now, now),
        )
    job_id = db.insert_job(upload_id=1)
    db.update_job(job_id, fuseki_graph_uri="urn:alphamini:web:zzzz9999")
    j = db.get_job(job_id)
    assert j is not None
    assert j.fuseki_graph_uri == "urn:alphamini:web:zzzz9999"
