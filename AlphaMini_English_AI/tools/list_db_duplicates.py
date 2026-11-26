"""List duplicate jobs in data/web/app.db for cleanup review.

Read-only: no DELETE/UPDATE. Output is just a report the user can review
before authorising the actual cleanup script.

Output:
  - Count of rows in jobs
  - All duplicate groups keyed by (source_sha256, page_selection_fingerprint)
  - Within each duplicate group, the most-recently-created job_id and how
    many older duplicates exist
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "web" / "app.db"


def main() -> None:
    if not DB_PATH.exists():
        print(f"DB not found: {DB_PATH}")
        return

    conn = sqlite3.connect(str(DB_PATH))
    try:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM ingest_job")
        (total,) = cur.fetchone()
        print(f"Total ingest jobs: {total}\n")

        # 1. Duplicate groups by (sha, fingerprint)
        cur.execute(
            """
            SELECT source_sha256,
                   page_selection_fingerprint,
                   COUNT(*) AS n,
                   MIN(created_at) AS first,
                   MAX(created_at) AS last
            FROM ingest_job
            WHERE source_sha256 IS NOT NULL
              AND page_selection_fingerprint IS NOT NULL
            GROUP BY source_sha256, page_selection_fingerprint
            HAVING n > 1
            ORDER BY n DESC
            """
        )
        groups = cur.fetchall()
        print(f"Duplicate (sha, fingerprint) groups: {len(groups)}\n")

        for sha, fp, n, first, last in groups[:15]:
            print(f"  count={n}  sha={(sha or '')[:16]}...  fp={(fp or '')[:24]}...")
            cur.execute(
                """
                SELECT id, status, created_at
                FROM ingest_job
                WHERE source_sha256 = ? AND page_selection_fingerprint = ?
                ORDER BY created_at ASC
                """,
                (sha, fp),
            )
            for job_id, status, created_at in cur.fetchall():
                marker = " <- KEEP (newest)" if created_at == last else ""
                print(f"    id={job_id}  status={status}  created={created_at}{marker}")
            print()

        # 2. Standalone summary by status
        cur.execute(
            "SELECT status, COUNT(*) FROM ingest_job GROUP BY status ORDER BY 2 DESC"
        )
        print("By status:")
        for status, n in cur.fetchall():
            print(f"  {status}: {n}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
