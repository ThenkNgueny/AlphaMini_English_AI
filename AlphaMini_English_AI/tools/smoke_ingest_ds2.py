"""Smoke-test the OCR + ingest path for Dataset 2 in an isolated staging tree.

Re-ingesting Dataset 2 is expensive (OCR), so the path is verified first in
a throw-away root: a separate canonical store, a separate working root and
a separate datasets root.  Nothing in the production tree is touched.

Usage:
    .venv/Scripts/python.exe tools/smoke_ingest_ds2.py [page_number]
"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ingestion.service import IngestOptions, run_ingest  # noqa: E402

SOURCE = ROOT / "TaiLieu" / "Tieng-Anh-1-Global-Success-fix.pdf"


def main() -> int:
    page = int(sys.argv[1]) if len(sys.argv) > 1 else 26
    tmp = Path(tempfile.mkdtemp(prefix="alphamini-smoke-"))
    print(f"isolated root: {tmp}")
    try:
        opts = IngestOptions(
            canonical_root=tmp / "canonical",
            pages=[page],
            force=True,
        )
        result = run_ingest(
            SOURCE,
            opts,
            working_root=tmp / "working",
            progress=lambda ev: print(f"  [progress] {ev.get('event')}: {ev.get('page_number', '')}"
                                     f" {ev.get('status', '')} blocks={ev.get('blocks', '')}"),
        )
        print(f"\nstatus          = {result.status}")
        print(f"cache_hit       = {result.cache_hit}")
        print(f"fingerprint     = {result.fingerprint}")
        print(f"selected_pages  = {result.selected_pages}")
        print(f"block_count     = {result.block_count}")
        print(f"canonical_path  = {result.canonical_path}")
        print(f"review_items    = {len(result.review_items)}")

        # Show a couple of extracted texts so the diacritics can be judged.
        payload = result.raw.to_payload()
        for b in (payload.get("blocks") or [])[:6]:
            print(f"   {b.get('block_id')}: {str(b.get('normalized_text'))[:80]!r}")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
