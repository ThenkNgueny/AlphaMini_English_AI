"""Delete duplicate ingest_job rows, keeping the newest job per
(source_sha256, page_selection_fingerprint) group.

Safety: makes a timestamped .bak copy of the DB before any writes.
        Runs inside a single transaction (rollback on any error).

Run:
    .venv/Scripts/python.exe tools/cleanup_db_duplicates.py
    .venv/Scripts/python.exe tools/cleanup_db_duplicates.py --dry-run   # report only
"""
from __future__ import annotations

import argparse
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "web" / "app.db"


def select_ids_to_delete(conn: sqlite3.Connection) -> list[tuple[str, str, int]]:
    """Return list of (sha, fingerprint, job_id) tuples to delete.

    Keeps the row with the latest ``created_at`` in each
    (source_sha256, page_selection_fingerprint) group; the rest go.
    """
    cur = conn.cursor()
    cur.execute(
        """
        WITH ranked AS (
            SELECT
                id,
                source_sha256,
                page_selection_fingerprint,
                ROW_NUMBER() OVER (
                    PARTITION BY source_sha256, page_selection_fingerprint
                    ORDER BY created_at DESC, id DESC
                ) AS rn
            FROM ingest_job
            WHERE source_sha256 IS NOT NULL
              AND page_selection_fingerprint IS NOT NULL
        )
        SELECT source_sha256, page_selection_fingerprint, id
        FROM ranked
        WHERE rn > 1
        ORDER BY source_sha256, page_selection_fingerprint, id
        """
    )
    return cur.fetchall()


def report(rows: list[tuple[str, str, int]]) -> dict[str, int]:
    """Return {status -> count} for the would-be-deleted rows."""
    if not rows:
        return {}
    conn = sqlite3.connect(str(DB_PATH))
    try:
        ids = tuple(r[2] for r in rows)
        placeholders = ",".join("?" * len(ids))
        cur = conn.cursor()
        cur.execute(
            f"SELECT status, COUNT(*) FROM ingest_job "
            f"WHERE id IN ({placeholders}) GROUP BY status",
            ids,
        )
        return {status: n for status, n in cur.fetchall()}
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="only report")
    args = parser.parse_args()

    if not DB_PATH.exists():
        print(f"DB not found: {DB_PATH}")
        return 1

    conn = sqlite3.connect(str(DB_PATH))
    try:
        rows = select_ids_to_delete(conn)
    finally:
        conn.close()

    if not rows:
        print("No duplicates found.")
        return 0

    by_status = report(rows)
    print(f"Will delete {len(rows)} jobs (of total in dup groups):")
    for status, n in sorted(by_status.items(), key=lambda x: -x[1]):
        print(f"  {status}: {n}")

    if args.dry_run:
        print("\nDRY RUN — no changes made.")
        return 0

    # Backup DB first
    backup_path = DB_PATH.with_suffix(
        f".bak.{datetime.utcnow().strftime('%Y%m%dT%H%M%SZ')}"
    )
    shutil.copy2(DB_PATH, backup_path)
    print(f"Backup: {backup_path}")

    # Delete in a single transaction
    conn = sqlite3.connect(str(DB_PATH))
    try:
        cur = conn.cursor()
        ids = [r[2] for r in rows]
        placeholders = ",".join("?" * len(ids))
        cur.execute(
            f"DELETE FROM ingest_job WHERE id IN ({placeholders})", ids
        )
        conn.commit()
        deleted = cur.rowcount
        print(f"Deleted {deleted} rows.")

        cur.execute("SELECT COUNT(*) FROM ingest_job")
        (remaining,) = cur.fetchone()
        print(f"Remaining ingest_job rows: {remaining}")
    except Exception as exc:
        conn.rollback()
        print(f"ERROR: {exc} — rolled back. Restore from {backup_path} if needed.")
        return 2
    finally:
        conn.close()

    return 0


if __name__ == "__main__":
    sys.exit(main())
