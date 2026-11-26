"""Regression: the ``upload`` row must never be self-contradictory.

Observed in the live ledger (``data/web/app.db``): upload id=10 carried
``status='SUCCESS'`` *and* ``error='kb pipeline failed at
SHACL_VALIDATED: ...'`` — the error of an earlier failed run was never
cleared, so the row claimed success while still showing a failure.

Contract pinned here:

* a run that ends in ``SUCCESS`` clears the stale ``error``;
* a run that ends in ``FAILED`` records the error;
* an update that does not mention ``error`` leaves it untouched.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from src.web import db as webdb


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    p = tmp_path / "app.db"
    webdb.init_db(p)
    return p


def _upload(db_path: Path) -> int:
    return webdb.insert_upload(
        filename="book.pdf",
        sha256="a" * 64,
        size_bytes=10,
        stored_path="/tmp/book.pdf",
        db_path=db_path,
    )


def _error_of(db_path: Path, upload_id: int) -> str | None:
    with webdb.connect(db_path) as con:
        row = con.execute(
            "SELECT error FROM upload WHERE id = ?", (upload_id,)
        ).fetchone()
    return row["error"] if row else None


def test_a_failed_run_records_the_error(db_path: Path) -> None:
    uid = _upload(db_path)
    webdb.update_upload_status(
        uid, status="FAILED", error="kb_shacl_validated: violations=3", db_path=db_path
    )
    assert _error_of(db_path, uid) == "kb_shacl_validated: violations=3"


def test_a_successful_run_clears_a_stale_error(db_path: Path) -> None:
    uid = _upload(db_path)
    webdb.update_upload_status(
        uid, status="FAILED", error="kb_shacl_validated: violations=3", db_path=db_path
    )
    # The retry succeeds.
    webdb.update_upload_status(uid, status="SUCCESS", db_path=db_path)
    assert _error_of(db_path, uid) is None


def test_an_update_without_error_keeps_the_current_one(db_path: Path) -> None:
    uid = _upload(db_path)
    webdb.update_upload_status(
        uid, status="FAILED", error="boom", db_path=db_path
    )
    # A status update that says nothing about the error must not wipe it.
    webdb.update_upload_status(uid, status="NEEDS_REVIEW", db_path=db_path)
    assert _error_of(db_path, uid) == "boom"


def test_page_count_is_still_updated(db_path: Path) -> None:
    uid = _upload(db_path)
    webdb.update_upload_status(uid, status="SUCCESS", page_count=9, db_path=db_path)
    with webdb.connect(db_path) as con:
        row = con.execute(
            "SELECT page_count, status FROM upload WHERE id = ?", (uid,)
        ).fetchone()
    assert row["page_count"] == 9
    assert row["status"] == "SUCCESS"


def test_get_upload_reads_the_requested_database(db_path: Path) -> None:
    """``get_upload`` must honour ``db_path``.

    This is the same defect that once affected ``get_job``: without the
    parameter the default database is read, so a test (or a second
    instance) sees the wrong rows.
    """
    uid = _upload(db_path)
    row = webdb.get_upload(uid, db_path=db_path)
    assert row is not None
    assert row.filename == "book.pdf"
