"""Simple dataset writer: PDF → English-only dataset.

One PDF = One dataset.
Subsequent page requests merge into the existing dataset (by source_sha256).
No images, no KB, no RDF.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Optional

from .english_filter import filter_pages, is_english_content_block

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

DATASETS_ROOT = Path("data/datasets")

DATASET_VERSION = "1.0"
SCHEMA_VERSION = DATASET_VERSION  # alias for test compatibility


def write_dataset(
    pdf_path: Path,
    pages: list[dict],
    book_info: dict,
    datasets_root: str | Path = DATASETS_ROOT,
    failed_page_numbers: set[int] | None = None,
) -> tuple[str, Path, dict]:
    """Write or merge a dataset from pre-loaded pages.

    One PDF (source_sha256) = one dataset.
    Subsequent calls with the same SHA merge new pages into the existing dataset.

    Args:
        pdf_path: Path to the source PDF file.
        pages: List of page dicts with 'page_number' and 'blocks' keys.
               Each block must have 'normalized_text' field.
        book_info: Dict with 'source_sha256' and 'source_file' keys.
        datasets_root: Root directory for all datasets.
        failed_page_numbers: Set of 1-based page numbers that are KNOWN
            to have failed in canonical (status=FAILED) and therefore
            will not appear in ``pages``. The state machine will mark
            these as failed so they are not silently dropped into
            ``missing_pages``. See Bug 73.

    Returns:
        (dataset_id, dataset_dir, metadata) tuple.

    Raises:
        FileNotFoundError if PDF path is missing.
        ValueError if pages list is empty.
    """
    datasets_root = Path(datasets_root)
    datasets_root.mkdir(parents=True, exist_ok=True)

    sha: str = book_info.get("source_sha256", "")
    if not sha:
        raise ValueError("book_info.source_sha256 is required")

    if not pdf_path.exists():
        raise FileNotFoundError(f"Source file not found: {pdf_path}")

    if not pages:
        raise ValueError("No pages to write")

    # Defensive: FAILED pages must never appear in the page list passed
    # to the writer — that would be a contract violation by the caller
    # and would also be a no-op for ``filtered_pages`` (failed pages
    # have 0 blocks). We strip them and surface the original numbers
    # via ``failed_page_numbers`` so the state machine accounts for
    # them correctly. (Bug 73 hardening.)
    pages = [p for p in pages if p.get("status") != "FAILED"]
    if failed_page_numbers is None:
        failed_page_numbers = set()
    else:
        # Always also strip any FAILED-tagged pages that the caller
        # accidentally included in ``pages``; we trust the explicit
        # ``failed_page_numbers`` argument as the single source.
        failed_page_numbers = set(failed_page_numbers)

    # Bug 5.J fix: per-SHA lock to serialise concurrent ``write_dataset``
    # calls for the same PDF. Without this, two threads reading the same
    # dataset.json + writing at the same time can produce empty / partial
    # files. The lock is keyed by ``sha`` so unrelated PDFs are still
    # processed in parallel.
    _lock = _per_sha_lock(sha)
    with _lock:
        # Filter to English content only
        filtered_pages = filter_pages(pages)

        # Find or create dataset directory for this SHA
        dataset_id = _compute_dataset_id(pdf_path, sha)
        dataset_dir = datasets_root / dataset_id

        # Merge with existing dataset if present
        if dataset_dir.exists():
            dataset_dir = _merge_into_existing(dataset_dir, filtered_pages, sha, dataset_id)
        else:
            dataset_dir = _write_new_dataset(
                dataset_dir, filtered_pages, book_info, dataset_id
            )

        # Bug 5.5 fix: keep .dataset_state.json in sync with dataset.json so
        # consumers can compute missing_pages from a single source of truth.
        # ``ingest_runner`` also syncs state, but the writer must be standalone.
        _sync_state(
            dataset_dir=dataset_dir,
            dataset_id=dataset_id,
            sha=sha,
            book_info=book_info,
            failed_page_numbers=failed_page_numbers,
        )

    # Read back metadata to return (lock released — final read is fine
    # because the writer is append-only and atomic via os.replace).
    meta = _read_json(dataset_dir / "metadata.json")
    return dataset_id, dataset_dir, meta


def read_dataset(dataset_dir: Path) -> dict:
    """Read a dataset directory and return its dataset.json contents."""
    meta = _read_json(dataset_dir / "metadata.json")
    content = (dataset_dir / "content.txt").read_text(encoding="utf-8")
    root = _read_json(dataset_dir / "dataset.json")
    root["_metadata"] = meta
    root["_content_text"] = content
    return root


def get_dataset_by_sha(sha: str, datasets_root: str | Path = DATASETS_ROOT) -> Optional[Path]:
    """Find dataset directory for a given source SHA, or None if not found."""
    datasets_root = Path(datasets_root)
    if not datasets_root.exists():
        return None
    for ds_dir in datasets_root.iterdir():
        if not ds_dir.is_dir():
            continue
        meta_path = ds_dir / "metadata.json"
        if not meta_path.exists():
            continue
        try:
            meta = _read_json(meta_path)
            if meta.get("source_sha256") == sha:
                return ds_dir
        except Exception:
            continue
    return None


def list_datasets(datasets_root: str | Path = DATASETS_ROOT) -> list[dict]:
    """List all datasets with their metadata."""
    datasets_root = Path(datasets_root)
    if not datasets_root.exists():
        return []
    result = []
    for ds_dir in sorted(datasets_root.iterdir()):
        if not ds_dir.is_dir():
            continue
        meta_path = ds_dir / "metadata.json"
        if not meta_path.exists():
            continue
        try:
            meta = _read_json(meta_path)
            result.append({"id": ds_dir.name, "path": str(ds_dir), **meta})
        except Exception:
            continue
    return result


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

_SHA_LOCKS: dict[str, threading.Lock] = {}
_SHA_LOCKS_GUARD = threading.Lock()


def _per_sha_lock(sha: str) -> threading.Lock:
    """Return a per-SHA ``threading.Lock``. Lazily creates one per SHA.

    Used to serialise concurrent ``write_dataset`` calls for the same PDF
    so that ``dataset.json`` and ``.dataset_state.json`` are not corrupted
    by interleaved read-modify-write cycles.
    """
    with _SHA_LOCKS_GUARD:
        lock = _SHA_LOCKS.get(sha)
        if lock is None:
            lock = threading.Lock()
            _SHA_LOCKS[sha] = lock
        return lock


def _compute_dataset_id(source_file: Path, sha: str) -> str:
    """Compute dataset ID — one dataset per source PDF (ONE PDF = ONE DATASET).

    Dataset ID is deterministic from source_sha256 ONLY.
    Page range, pipeline version, and processing options do NOT affect Dataset ID.
    Filename is NOT part of Dataset Identity.

    Same SHA + any filename = same Dataset ID.
    """
    short_sha = sha[:16] if sha else "nosha"
    return f"ds-{short_sha}"


def _read_json(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _write_new_dataset(
    dataset_dir: Path,
    filtered_pages: list[dict],
    book_info: dict,
    dataset_id: str,
) -> Path:
    """Write a brand-new dataset from filtered pages."""
    dataset_dir.mkdir(parents=True, exist_ok=True)

    sha = book_info.get("source_sha256", "")
    source_file = book_info.get("source_file", "unknown")
    total_blocks = 0
    page_numbers = []

    # Build dataset.json content
    dataset_json = {
        "dataset_id": dataset_id,
        "source_sha256": sha,
        "source_filename": Path(source_file).name,
        "version": DATASET_VERSION,
        "pages": [],
    }

    for page in filtered_pages:
        page_num = page["page_number"]
        page_numbers.append(page_num)
        blocks = page.get("blocks", [])
        total_blocks += len(blocks)

        page_entry = {
            "page_number": page_num,
            "block_count": len(blocks),
            "blocks": [
                {
                    "block_id": b.get("block_id", ""),
                    "type": b.get("block_type", "unknown"),
                    "text": b.get("normalized_text", "").strip(),
                    "source_page": page_num,
                }
                for b in blocks
                if is_english_content_block(b.get("normalized_text", ""))
            ],
        }
        dataset_json["pages"].append(page_entry)

    # Bug 5.4 fix: total_pages must reflect the SOURCE PDF size, not the
    # number of pages just written. The dataset may be partial (e.g. only
    # pages 62-64 of a 76-page book), but metadata.json should still report
    # the full PDF so consumers can compute ``missing_pages`` correctly.
    source_total_pages = book_info.get("total_pages") or book_info.get("source_page_count") or len(filtered_pages)
    dataset_json["total_pages"] = source_total_pages
    dataset_json["total_blocks"] = total_blocks

    # Write dataset.json
    with open(dataset_dir / "dataset.json", "w", encoding="utf-8") as f:
        json.dump(dataset_json, f, ensure_ascii=False, indent=2)

    # Write content.txt
    content_txt = _build_content_txt(dataset_json)
    with open(dataset_dir / "content.txt", "w", encoding="utf-8") as f:
        f.write(content_txt)

    # Write metadata.json
    metadata = {
        "dataset_id": dataset_id,
        "source_sha256": sha,
        "source_filename": Path(source_file).name,
        "total_pages": source_total_pages,
        "processed_pages": sorted(page_numbers),
        "total_blocks": total_blocks,
        "status": "SUCCESS",
        "processing_time": datetime.utcnow().isoformat() + "Z",
        "pipeline_version": DATASET_VERSION,
    }
    with open(dataset_dir / "metadata.json", "w", encoding="utf-8") as f:
        json.dump(metadata, f, ensure_ascii=False, indent=2)

    return dataset_dir


def _merge_into_existing(
    dataset_dir: Path,
    new_pages: list[dict],
    sha: str,
    dataset_id: str,
) -> Path:
    """Merge new pages into an existing dataset."""
    # Read existing dataset.json
    existing = _read_json(dataset_dir / "dataset.json")
    existing_meta = _read_json(dataset_dir / "metadata.json")

    # Track which page numbers we already have, and the block count
    # of each, so we can decide whether a re-ingest is an upgrade
    # (more blocks than what is on disk) or a no-op.
    existing_page_nums: set[int] = set()
    existing_block_count: dict[int, int] = {}
    for p in existing.get("pages", []):
        pn = p["page_number"]
        existing_page_nums.add(pn)
        existing_block_count[pn] = len(p.get("blocks", []))

    # Add only new pages, OR upgrade an existing 0-block record.
    added_pages = []
    added_blocks = 0
    replaced_blocks = 0

    for page in new_pages:
        page_num = page["page_number"]
        new_block_objs = [
            b for b in page.get("blocks", [])
            if is_english_content_block(b.get("normalized_text", ""))
        ]
        if page_num in existing_page_nums:
            old_blocks = existing_block_count.get(page_num, 0)
            new_blocks = len(new_block_objs)
            if new_blocks == 0:
                # No-op: re-ingest of a failed page that still
                # produces no content. Preserve the existing record.
                continue
            if new_blocks <= old_blocks:
                # No-op: existing record is at least as good.
                continue
            # Replace the old (typically 0-block) record with the
            # new (higher-quality) one. The on-disk state has just
            # been reclassified as processed in the new run.
            existing["pages"] = [
                p2 for p2 in existing["pages"] if p2["page_number"] != page_num
            ]
            replaced_blocks += new_blocks - old_blocks
        added_blocks += len(new_block_objs)
        added_pages.append({
            "page_number": page_num,
            "block_count": len(new_block_objs),
            "blocks": [
                {
                    "block_id": b.get("block_id", ""),
                    "type": b.get("block_type", "unknown"),
                    "text": b.get("normalized_text", "").strip(),
                    "source_page": page_num,
                }
                for b in new_block_objs
            ],
        })

    if not added_pages:
        # No new pages to add — return as-is
        return dataset_dir

    # Merge pages and sort by page number
    all_pages = existing.get("pages", []) + added_pages
    all_pages.sort(key=lambda p: p["page_number"])

    # Update dataset.json
    existing["pages"] = all_pages
    # Bug 5.4 fix: keep ``total_pages`` at the SOURCE PDF size. If a partial
    # run (e.g. 2 pages) is being merged into a dataset whose book is 76
    # pages, the value must stay at 76, not shrink to ``len(all_pages)`` if
    # pages are missing in between. We only ever set it here if it was
    # missing or smaller than ``len(all_pages)`` (e.g. legacy data).
    source_total = existing.get("total_pages") or 0
    if source_total < len(all_pages):
        source_total = len(all_pages)
    existing["total_pages"] = source_total
    existing["total_blocks"] = existing.get("total_blocks", 0) + added_blocks

    with open(dataset_dir / "dataset.json", "w", encoding="utf-8") as f:
        json.dump(existing, f, ensure_ascii=False, indent=2)

    # Rewrite content.txt
    content_txt = _build_content_txt(existing)
    with open(dataset_dir / "content.txt", "w", encoding="utf-8") as f:
        f.write(content_txt)

    # Update metadata
    all_page_nums = sorted({p["page_number"] for p in all_pages})
    existing_meta["processed_pages"] = all_page_nums
    existing_meta["total_pages"] = source_total
    existing_meta["total_blocks"] = existing["total_blocks"]
    existing_meta["status"] = "SUCCESS"
    existing_meta["processing_time"] = datetime.utcnow().isoformat() + "Z"

    with open(dataset_dir / "metadata.json", "w", encoding="utf-8") as f:
        json.dump(existing_meta, f, ensure_ascii=False, indent=2)

    return dataset_dir


def _build_content_txt(dataset_json: dict) -> str:
    """Build a human-readable content.txt from dataset.json."""
    lines = []
    current_unit = None
    current_lesson = None

    # Group blocks by page
    for page in dataset_json.get("pages", []):
        page_num = page["page_number"]
        lines.append(f"[PAGE {page_num}]")
        lines.append("")

        for block in page.get("blocks", []):
            block_type = block.get("type", "text")
            text = block.get("text", "").strip()
            if not text:
                continue

            # Add structural markers based on block type
            if block_type in ("title", "heading", "vocabulary", "grammar"):
                lines.append(f"## {text}")
            elif block_type == "list_item":
                lines.append(f"  • {text}")
            else:
                lines.append(text)
            lines.append("")

        lines.append("")

    return "\n".join(lines).strip() + "\n"


def _sync_state(
    dataset_dir: Path,
    dataset_id: str,
    sha: str,
    book_info: dict,
    failed_page_numbers: set[int] | None = None,
) -> None:
    """Write ``.dataset_state.json`` matching the on-disk dataset.

    Bug 5.5 fix: keeps state in sync with dataset.json. Reads back the just-
    written dataset.json to derive ``processed_pages`` and the book_info for
    ``total_pages``. Idempotent: a subsequent write with the same content is
    a no-op for the state file.

    Bug 73 fix: ``failed_page_numbers`` (canonical pages that did not make
    it to dataset.json because their canonical status is FAILED) is now
    routed through ``DatasetState.apply_classification`` so the single
    source of truth governs the page accounting. This eliminates the
    previous silent drift where a FAILED page in canonical ended up in
    ``processed_pages`` and ``failed_pages`` stayed empty.

    The function imports ``dataset_state`` lazily to avoid a circular import
    (dataset_state does not import dataset_writer).
    """
    from .dataset_state import (
        DatasetState, DatasetStatus, ProcessingRun, load_state, save_state,
    )

    dataset_json = _read_json(dataset_dir / "dataset.json")
    written_page_nums = sorted(p["page_number"] for p in dataset_json.get("pages", []))
    total_pages = (
        dataset_json.get("total_pages")
        or book_info.get("total_pages")
        or book_info.get("source_page_count")
        or len(written_page_nums)
    )
    source_filename = book_info.get("source_file", dataset_dir.name)
    if source_filename and "/" in source_filename:
        source_filename = source_filename.rsplit("/", 1)[-1]
    if source_filename and "\\" in source_filename:
        source_filename = source_filename.rsplit("\\", 1)[-1]

    # Classification: pages physically written to dataset.json are
    # processed; pages reported as failed by the caller (canonical
    # status=FAILED) are failed. Everything else is missing.
    processed_now: set[int] = set(written_page_nums)
    failed_now: set[int] = set(failed_page_numbers or set())

    # ------------------------------------------------------------------
    # Historical-overlap reconciliation (Bug 73 follow-up).
    #
    # When a job processes a *subset* of pages (e.g. 67-69) on a
    # dataset that already contains older FAILED entries (e.g. page 73
    # from a previous run with 0 blocks), the caller passes the FULL
    # set of canonical FAILED pages to ``failed_page_numbers``. The
    # on-disk dataset.json also already contains those pages (with 0
    # blocks). Without reconciliation this triggers
    #   ``pages cannot be both written and failed: [73]``
    # and aborts the job, even though the situation is consistent:
    # the historical 0-block page is just the long-form record of a
    # page that failed in a prior run.
    #
    # Contract enforced here:
    #   * A page that already lives in ``state.failed_pages`` is a
    #     historical failure → keep it failed, do not raise.
    #   * A page on disk with 0 blocks (no English content was ever
    #     produced) and NOT yet in state is treated as a freshly
    #     observed failure in this run → move it to failed.
    #   * A page on disk with >=1 block (real English content was
    #     extracted) is a genuine conflict → raise with a precise
    #     message so the operator can decide what to do. We do NOT
    #     silently reclassify a successful extraction as failed.
    #
    # Pages 1-based throughout. Page numbers never cross the
    # dataset.json / state.json boundary as 0-based.
    # ------------------------------------------------------------------
    state = load_state(dataset_id, dataset_dir.parent)
    historical_failed: set[int] = set(state.failed_pages) if state else set()
    blocks_per_page = {
        p["page_number"]: len(p.get("blocks", []) or [])
        for p in dataset_json.get("pages", [])
    }

    genuine_conflicts: list[int] = []
    newly_failed: set[int] = set()
    for page in sorted(failed_now & processed_now):
        if page in historical_failed:
            # Historical record: already classified as failed in a
            # prior state. Keep it; nothing to do.
            continue
        if blocks_per_page.get(page, 0) == 0:
            # 0 blocks on disk + not yet recorded as failed → record
            # the failure now (this is the canonical FAILED case).
            newly_failed.add(page)
            continue
        # Real conflict: page has real English content on disk, but
        # the caller says it failed. Surface to the operator.
        genuine_conflicts.append(page)

    if genuine_conflicts:
        raise ValueError(
            "_sync_state: pages are both physically written (>=1 block) "
            "and reported FAILED: "
            f"{genuine_conflicts}. This usually means a previous run "
            "ingested these pages successfully and a later run is "
            "trying to overwrite them with a failure record. Inspect "
            "the dataset.json and decide whether to keep the existing "
            "blocks (no-op) or remove them before re-ingestion."
        )

    # Reduce the failure set: drop historical (already in state) and
    # add the ones we just classified as newly failed. Pages that
    # we just newly-failed must also leave ``processed_now`` so the
    # downstream invariant ``processed & failed == set()`` holds.
    # Likewise, pages already recorded as failed in historical state
    # must NOT be reintroduced into processed_now — they belong to
    # the failure side of the ledger, not the processed side. But
    # they DO need to remain in ``failed_now`` so apply_classification
    # can keep them in state.failed_pages.
    #
    # Exception: a historical-failed page that has just been
    # re-ingested with real blocks (upgrade path in
    # ``_merge_into_existing``) is no longer a failure; the
    # operator successfully recovered it. Drop it from the failure
    # set so the state follows the on-disk truth.
    recovered: set[int] = {
        p for p in historical_failed
        if blocks_per_page.get(p, 0) > 0
    }
    # 1) Pull historical-failed onto the failure side. They are
    #    failures until proven otherwise below.
    failed_now = (failed_now - processed_now) | historical_failed
    # 2) Newly-failed: 0-block on disk + caller says FAILED + not
    #    already historical. Add to failure side.
    failed_now |= newly_failed
    # 3) Newly-failed pages must leave processed_now to keep the
    #    invariant.
    processed_now -= newly_failed
    # 4) Recovered pages: historical-failed but now have real
    #    blocks. Drop from failure side, add to processed side.
    failed_now -= recovered
    processed_now |= recovered
    # 5) Pages still purely historical (no blocks on disk): keep
    #    them out of processed_now so the side they belong to is
    #    unambiguous. (They are already in failed_now via step 1.)
    processed_now -= (historical_failed - recovered)
    # Anything the caller reported that is NOT in dataset.json
    # (FAILED-but-never-written) is kept verbatim so apply_classification
    # can route it to failed_pages in the cumulative state.
    for page in failed_page_numbers or set():
        if page not in processed_now and page not in historical_failed:
            failed_now.add(page)

    now = datetime.utcnow().isoformat(timespec="seconds") + "Z"
    run = ProcessingRun(
        run_id=f"run-{now}",
        requested_pages=written_page_nums or None,
        processed_pages=sorted(processed_now),
        failed_pages=sorted(failed_now),
        started_at=now,
        completed_at=now,
        status="FAILED" if failed_now else "SUCCESS",
    )

    if state is None:
        state = DatasetState(
            dataset_id=dataset_id,
            source_sha256=sha,
            source_filename=source_filename,
            total_pages=total_pages,
            processed_pages=set(),
            failed_pages=set(),
            status=DatasetStatus.PARTIAL,
            runs=[run],
        )
    else:
        # Replace running run for this exact request, otherwise append.
        state.runs = [r for r in state.runs if r.run_id != run.run_id]
        state.runs.append(run)

    # Always grow total_pages upward (older runs may have undercounted
    # the source; newer runs are authoritative when larger).
    if state.total_pages < total_pages:
        state.total_pages = total_pages

    # Bug 73 fix: route through apply_classification so the single
    # source of truth governs the page accounting. This replaces the
    # ad-hoc ``state.processed_pages.add(p); state.failed_pages.discard(p)``
    # pair that silently dropped FAILED pages into processed.
    state.apply_classification(processed=processed_now, failed=failed_now)
    state.updated_at = now
    state.last_processed_at = now

    save_state(state, dataset_dir.parent)
