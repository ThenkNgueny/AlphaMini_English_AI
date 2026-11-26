"""Rebuild ``dataset.json`` from the canonical store of one Dataset.

The Dataset writer and the canonical store are two views of the same
content.  When they drift apart — a Dataset written by an older writer
(schema 1.0) while the canonical store already holds schema 2.0 records —
the KB reads the *Dataset* and loses everything the canonical knows:
``content_type``, ``parent_block_id``, ``region`` and the layout.

This tool re-materialises the Dataset from the canonical store using the
same writer the ingest path uses, so the two views agree again.  It is
idempotent: running it twice changes nothing the second time.

Usage::

    .venv/Scripts/python.exe tools/rebuild_dataset_from_canonical.py <dataset_id>
    .venv/Scripts/python.exe tools/rebuild_dataset_from_canonical.py <dataset_id> --dry-run
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ingestion.dataset_identity import dataset_id_for_sha  # noqa: E402
from src.ingestion.dataset_state import (  # noqa: E402
    DatasetState,
    DatasetStatus,
    classify_pages,
    load_state_sha,
    save_state_sha,
)
from src.ingestion.dataset_writer import write_dataset  # noqa: E402
from src.ingestion.storage import CanonicalStore  # noqa: E402


def _original_upload_name(sha: str) -> str | None:
    """Original upload file name for a source SHA (from the job ledger).

    The canonical payload only carries the *stored* path — which contains
    the SHA — so the original name (which carries the series / grade / tap
    information the KB layer needs for ``ex:sourcePdf``) lives in the
    upload table.  Returns ``None`` when the ledger has no row for it, so
    the caller keeps the canonical's own value.
    """
    db_path = ROOT / "data" / "web" / "app.db"
    if not db_path.is_file():
        return None
    try:
        conn = sqlite3.connect(str(db_path))
        try:
            row = conn.execute(
                "SELECT filename FROM upload WHERE sha256 = ? LIMIT 1", (sha,)
            ).fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return None
    return str(row[0]) if row and row[0] else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset_id")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    datasets_root = ROOT / "data" / "datasets"
    canonical_root = ROOT / "data" / "canonical"

    dataset_dir = datasets_root / args.dataset_id
    if not dataset_dir.is_dir():
        print(f"unknown dataset: {dataset_dir}", file=sys.stderr)
        return 2

    ds_json = dataset_dir / "dataset.json"
    if not ds_json.is_file():
        print(f"no dataset.json in {dataset_dir}", file=sys.stderr)
        return 2
    current = json.loads(ds_json.read_text(encoding="utf-8"))
    sha = str(current.get("source_sha256") or "")
    if not sha:
        print("dataset.json has no source_sha256", file=sys.stderr)
        return 2

    expected_id = dataset_id_for_sha(sha)
    if expected_id != args.dataset_id:
        print(f"dataset id mismatch: {args.dataset_id} != {expected_id} for sha {sha[:16]}",
              file=sys.stderr)
        return 2

    canonical_dir = canonical_root / f"s-{sha[:32]}"
    canonical_json = canonical_dir / "canonical.json"
    if not canonical_json.is_file():
        print(f"no canonical.json for sha {sha[:16]}", file=sys.stderr)
        return 2

    payload = json.loads(canonical_json.read_text(encoding="utf-8"))
    book = dict(payload.get("book") or {})
    pages = payload.get("pages") or []
    blocks = payload.get("blocks") or []
    print(f"dataset      : {args.dataset_id}")
    print(f"canonical    : {canonical_json}")
    print(f"canonical has: {len(pages)} pages / {len(blocks)} blocks")
    print(f"dataset has  : {len(current.get('pages') or [])} pages "
          f"(schema {current.get('version')})")

    # The canonical holds the *page* records; the writer needs the blocks
    # that belong to each page.
    blocks_by_page: dict[int, list[dict]] = {}
    for b in blocks:
        pn = b.get("page_number")
        if pn is None:
            continue
        blocks_by_page.setdefault(int(pn), []).append(b)

    write_pages: list[dict] = []
    for page in pages:
        pn = int(page.get("page_number"))
        page = dict(page)
        page["blocks"] = blocks_by_page.get(pn, [])
        write_pages.append(page)

    total_pages = int(book.get("source_page_count") or book.get("total_pages") or 0)
    processed_pages, failed_pages, _missing = classify_pages(write_pages, total_pages)
    print(f"classified   : processed={sorted(processed_pages)} failed={sorted(failed_pages)}")

    source_pdf = None
    source_copy = canonical_dir / "sources" / "original.pdf"
    if source_copy.is_file():
        source_pdf = source_copy
    else:
        for candidate in (ROOT / "TaiLieu").glob("*.pdf"):
            if candidate.name == book.get("source_filename"):
                source_pdf = candidate
                break
    if source_pdf is None or not source_pdf.is_file():
        print("no source PDF found for the canonical", file=sys.stderr)
        return 2

    # The canonical stores the *stored* path (which contains the SHA), not
    # the original upload name.  The KB layer derives ``ex:sourcePdf`` from
    # that name, so the original is taken from the upload table — the same
    # lookup the web ingest runner does.
    source_filename = book.get("source_filename")
    upload_name = _original_upload_name(sha)
    if upload_name:
        source_filename = upload_name
        book = {**book, "source_filename": upload_name}
    print(f"source name  : {source_filename}")

    if args.dry_run:
        print("\n--dry-run: nothing written")
        return 0

    dataset_id_str, dataset_path, meta = write_dataset(
        pdf_path=source_pdf,
        pages=write_pages,
        book_info={**book, "total_pages": total_pages, "source_page_count": total_pages},
        datasets_root=datasets_root,
        failed_page_numbers=failed_pages,
        requested_pages=sorted(processed_pages),
    )
    print(f"\nwritten      : {dataset_path}")
    print(f"dataset_id   : {dataset_id_str}")
    print(f"meta         : {json.dumps(meta, ensure_ascii=False)[:300]}")

    state = load_state_sha(datasets_root, sha)
    if state is None:
        state = DatasetState(
            dataset_id=dataset_id_str,
            source_sha256=sha,
            source_filename=book.get("source_filename") or source_pdf.name,
            total_pages=total_pages,
            processed_pages=set(),
            failed_pages=set(),
            status=DatasetStatus.PARTIAL,
        )
    state.total_pages = total_pages or state.total_pages
    state.apply_classification(processed=set(processed_pages), failed=set(failed_pages))
    save_state_sha(datasets_root, sha, state)
    print(f"state        : status={state.status.value} "
          f"processed={sorted(state.processed_pages)} failed={sorted(state.failed_pages)}")

    # Read back and report what the writer produced.
    from src.ingestion.dataset_writer import read_dataset

    written = read_dataset(dataset_path) or {}
    wpages = written.get("pages") or []
    print(f"\nverify       : {len(wpages)} pages, "
          f"{sum(len(p.get('blocks') or []) for p in wpages)} blocks, "
          f"schema {written.get('version')}")
    types: dict[str, int] = {}
    parents = 0
    for p in wpages:
        for b in p.get("blocks") or []:
            ct = str(b.get("content_type") or "?")
            types[ct] = types.get(ct, 0) + 1
            if b.get("parent_block_id"):
                parents += 1
    print(f"              content types: {types}")
    print(f"              blocks with parent_block_id: {parents}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
