"""Point the job ledger at the graph that actually holds the published data.

The sync service drops a Dataset's previous named graph after the
replacement has been uploaded and read back.  The job rows that produced
that previous graph keep pointing at the dropped URI, so the multi-graph
chat unions graphs that no longer exist.

This tool re-points the *KB-published* rows of one Dataset at the graph
that currently holds its data.  It never deletes a job row and never
touches a row that already points at a live graph.  Run with ``--dry-run``
first to see exactly what would change.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.kb.fuseki_client import FusekiClient  # noqa: E402

DB_PATH = ROOT / "data" / "web" / "app.db"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset-id", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if not DB_PATH.exists():
        print(f"DB not found: {DB_PATH}")
        return 1

    client = FusekiClient()
    live = set(client.list_graphs())

    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    try:
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT id, status, kb_version, fuseki_graph_uri, kb_triple_count, "
                "kb_shacl_conforms FROM ingest_job "
                "WHERE dataset_id = ? AND fuseki_graph_uri IS NOT NULL",
                (args.dataset_id,),
            )
        ]
        if not rows:
            print(f"no job row carries a graph for {args.dataset_id}")
            return 0

        # The live graph of this Dataset is the one that exists and starts
        # with the Dataset's own graph prefix.
        prefix = f"urn:alphamini:kb:{args.dataset_id}:"
        candidates = [
            g for g in live
            if g.startswith(prefix)
        ]
        if len(candidates) != 1:
            print(f"expected exactly one live graph for {args.dataset_id}, found {candidates}")
            return 2
        target = candidates[0]

        changed = 0
        for row in rows:
            uri = row["fuseki_graph_uri"]
            if uri == target:
                print(f"  OK  {row['id']}  already points at the live graph")
                continue
            if uri in live:
                print(f"  OK  {row['id']}  points at a live graph ({uri}) — left alone")
                continue
            print(f"  FIX {row['id']}  {uri}")
            print(f"      -> {target}")
            if not args.dry_run:
                conn.execute(
                    "UPDATE ingest_job SET fuseki_graph_uri = ?, updated_at = ? "
                    "WHERE id = ?",
                    (target, _now_iso(), row["id"]),
                )
            changed += 1

        if changed and not args.dry_run:
            conn.commit()
        print(f"\n{changed} row(s) {'would be ' if args.dry_run else ''}re-pointed")
        return 0
    finally:
        conn.close()


def _now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


if __name__ == "__main__":
    sys.exit(main())
