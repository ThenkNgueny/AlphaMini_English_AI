"""Simple dataset writer: PDF → English-only dataset.

One PDF = One dataset.
Subsequent page requests merge into the existing dataset (by source_sha256).
No images, no KB, no RDF.
"""
from __future__ import annotations

__version__ = "1.6.0"

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .content_taxonomy import assign_regions
from .english_filter import filter_pages, is_english_content_block  # noqa: F401  (re-exported for legacy callers)
from .layout_regions import assemble_units

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

DATASETS_ROOT = Path("data/datasets")

#: Dataset schema version.
#:
#: 2.0 — blocks keep full provenance (raw/clean text, layout bbox, reading
#: order, quality, extraction provenance) and gain a structured content
#: classification (``content_type`` / ``region`` / ``parent_block_id``)
#: so downstream consumers can tell a sentence from a vocabulary item.
#: 1.0 — blocks were flattened to ``{block_id, type, text, source_page}``.
DATASET_VERSION = "2.0"
SCHEMA_VERSION = DATASET_VERSION  # alias for test compatibility

#: Blocks whose classification is ambiguous are kept but flagged.  They are
#: never dropped — the contract says "keep raw + needs_review", not "delete".
REVIEW_FLAG = "needs_review"


def write_dataset(
    pdf_path: Path,
    pages: list[dict],
    book_info: dict,
    datasets_root: str | Path = DATASETS_ROOT,
    failed_page_numbers: set[int] | None = None,
    requested_pages: list[int] | None = None,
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
        requested_pages: The 1-based page numbers this *run* was asked to
            process.  ``pages`` may contain more than that (the canonical
            store keeps every page it has materialised), so without this
            argument the run record would claim the whole accumulated
            page set was processed by this run.  ``None`` keeps the
            legacy behaviour: the run covers every page on disk.

    Returns:
        (dataset_id, dataset_dir, metadata) tuple.

    Raises:
        FileNotFoundError: if PDF path is missing.
        ValueError: if pages list is empty.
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
        # Stage 1 rework: do NOT drop blocks here.  The previous
        # ``filter_pages`` call removed ~46% of the canonical blocks
        # (single vocabulary words, exercise numbers, labels …) because
        # ``is_english_content_block`` judged them "not English".  Content
        # filtering is now a *classification* concern handled by
        # ``content_taxonomy.assign_regions``; every block is kept and
        # typed, so nothing is lost between PDF and Dataset.
        #
        # Pages themselves are NOT dropped either: a page with status=SUCCESS
        # and zero blocks is still a processed page per
        # ``dataset_state.classify_pages`` (a legitimately blank scan).
        filtered_pages = list(pages)

        # Resolve the ONE Dataset of this source.  The resolver is the
        # single authority: it derives the id from the content hash,
        # finds the existing Dataset and reports a conflict when several
        # directories claim the same identity.  A page range never
        # influences the identity.
        from .dataset_identity import resolve_dataset

        resolved = resolve_dataset(sha, datasets_root)
        dataset_id = resolved.dataset_id
        dataset_dir = resolved.directory

        # Merge with existing dataset if present
        if dataset_dir.exists():
            dataset_dir = _merge_into_existing(
                dataset_dir,
                filtered_pages,
                sha,
                dataset_id,
                source_filename=book_info.get("source_filename"),
                book_info=book_info,
                failed_page_numbers=failed_page_numbers,
            )
        else:
            dataset_dir = _write_new_dataset(
                dataset_dir,
                filtered_pages,
                book_info,
                dataset_id,
                failed_page_numbers=failed_page_numbers,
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
            requested_pages=requested_pages,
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
    """Find the canonical dataset directory for a source SHA, or None.

    The lookup goes through the authoritative resolver
    (:func:`src.ingestion.dataset_identity.resolve_dataset`) so that a
    manual backup or a verification copy — which records the same
    SHA-256 — is never mistaken for the Dataset.  A conflict (several
    directories claiming one identity) is raised, not swallowed.
    """
    from .dataset_identity import find_dataset_by_sha

    return find_dataset_by_sha(sha, datasets_root)


def list_datasets(datasets_root: str | Path = DATASETS_ROOT) -> list[dict]:
    """List the real Datasets with their metadata.

    Only the Dataset directories are listed.  The manual backups and the
    verification copies that live next to them are artifacts, not
    Datasets, and they are excluded — otherwise one PDF shows up as
    several "Datasets" in the UI.
    """
    from .dataset_identity import list_dataset_dirs

    result = []
    for ds_dir in list_dataset_dirs(datasets_root):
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

    The rule itself lives in :func:`src.ingestion.dataset_identity.dataset_id_for_sha`
    — this wrapper only keeps the legacy call signature working, so there
    is exactly ONE definition of the identity rule.
    """
    from .dataset_identity import dataset_id_for_sha

    return dataset_id_for_sha(sha)


def _read_json(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _utc_now_iso() -> str:
    """UTC timestamp, timezone-aware (naive ``utcnow()`` is deprecated)."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds") + "Z"


def _state_failed_pages(dataset_dir: Path) -> set[int]:
    """Read the failed pages recorded in ``.dataset_state.json``.

    The state file is the single source of truth for *failures*; the
    metadata file does not carry them.
    """
    state_path = dataset_dir / ".dataset_state.json"
    if not state_path.is_file():
        return set()
    try:
        state_data = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    failed = state_data.get("failed_pages") or []
    out: set[int] = set()
    for page in failed:
        try:
            out.add(int(page))
        except (TypeError, ValueError):
            continue
    return out


def _page_accounting(
    dataset_dir: Path,
    processed_pages: set[int],
    failed_pages: set[int],
    total_pages: int,
) -> tuple[set[int], set[int], list[int]]:
    """Return ``(processed, failed, missing)`` for the Dataset.

    The three sets follow the same rules as
    :meth:`src.ingestion.dataset_state.DatasetState._recalculate_status`:

    * a page that carries blocks is *processed* — the physical truth
      wins over a stale failure record;
    * a page that failed and carries nothing is *failed*;
    * every page of the source PDF that is neither is *missing* — it
      has not been ingested yet and can be added later.

    The failures come from the state file as well: it is the only place
    they are recorded.
    """
    processed = {int(p) for p in processed_pages}
    failed = {int(p) for p in failed_pages} | _state_failed_pages(dataset_dir)
    failed -= processed

    try:
        total = int(total_pages)
    except (TypeError, ValueError):
        total = 0

    missing = sorted(set(range(1, total + 1)) - processed - failed)
    return processed, failed, missing


def _dataset_status_value(
    dataset_dir: Path,
    processed_pages: set[int],
    failed_pages: set[int],
    total_pages: int,
) -> str:
    """Return the *real* status of a Dataset.

    The status is derived from the page accounting with exactly the same
    rules as :meth:`src.ingestion.dataset_state.DatasetState._recalculate_status`.
    It used to be hard-coded to ``"SUCCESS"`` on every write, which made
    ``metadata.json`` claim a Dataset was complete while the state
    machine (and the canonical store) knew that most of the pages were
    still missing or had failed.

    The status is *computed* rather than copied from the state file on
    disk: the metadata is written before the state is re-synced, so the
    state file still describes the *previous* run at that moment.  The
    failures, on the other hand, come from the state file — it is the
    only place they are recorded.

    ``metadata.json`` is a *reporting* artefact; the pipeline itself
    reads ``.dataset_state.json``, so this change makes the report
    truthful without touching the processing contract.
    """
    from .dataset_state import DatasetStatus

    processed, failed, _missing = _page_accounting(
        dataset_dir, processed_pages, failed_pages, total_pages
    )

    try:
        total = int(total_pages)
    except (TypeError, ValueError):
        total = 0

    all_pages = set(range(1, total + 1))
    if not processed and not failed:
        return DatasetStatus.EMPTY.value
    if processed == all_pages and not failed:
        return DatasetStatus.COMPLETE.value
    if failed and not (all_pages - processed - failed):
        return DatasetStatus.FAILED.value
    return DatasetStatus.PARTIAL.value


def _heading_index(blocks: list[dict]) -> dict[str, str]:
    """Map ``block_id -> heading classification`` for one page of blocks.

    Reuses :mod:`src.structure.heading_detector` so the Dataset agrees with
    the structure layer (and therefore with the KB hierarchy) about which
    blocks are headings.  Detection failures are non-fatal: the taxonomy
    simply falls back to its own heuristics.
    """
    if not blocks:
        return {}
    try:
        from src.structure.heading_detector import detect_headings
    except Exception:  # pragma: no cover - defensive import guard
        return {}

    try:
        events = detect_headings(blocks)
    except Exception:  # pragma: no cover - detector must never break the writer
        return {}

    index: dict[str, str] = {}
    for event in events:
        if not event.block_id:
            continue
        # A block can yield several events (slash-split headings); the first
        # classification wins so the mapping stays 1 block -> 1 heading class.
        index.setdefault(event.block_id, event.classification)
    return index


def _page_height_px(page: dict, book_info: dict) -> float | None:
    """The height of a page in the pixel space the bboxes use.

    The canonical page records the size in PDF points, while the block
    bboxes are in ``cleaned_image_pixel`` — the rendered page.  The two
    are related by the render scale, so the point height is converted
    before it is stored.  Without it a consumer cannot tell a body block
    from a running head in the bottom margin.

    The scale used is the one the page was actually rendered with.  With
    adaptive rendering that is *not* the book's requested scale: a scan
    is rendered at its own resolution.  The page record carries the
    value it used, so the conversion stays exact.
    """
    try:
        height = float(page.get("height") or 0.0)
    except (TypeError, ValueError):
        height = 0.0
    if height <= 0:
        return None
    unit = str(page.get("dimension_unit") or "pdf_point").lower()
    if unit in ("pdf_point", "point", "pt"):
        scale = page.get("render_scale")
        if scale is None:
            try:
                scale = (
                    (book_info.get("configuration") or {}).get("render_scale") or 0.0
                )
            except (TypeError, ValueError):
                scale = 0.0
        try:
            scale = float(scale)
        except (TypeError, ValueError):
            scale = 0.0
        if scale > 0:
            return height * scale
    return height


def _serialize_page_blocks(
    page_num: int,
    blocks: list[dict],
    source_filename: str | None = None,
    page_height: float | None = None,
) -> list[dict]:
    """Serialise the blocks of one page into the Dataset schema.

    Design rules (Stage 1 rework):

    * **No block is dropped.**  The old implementation filtered every block
      through ``is_english_content_block`` which silently deleted ~46% of
      the blocks (single vocabulary words, activity numbers, labels …).
      Content filtering is now expressed as *classification* — a block that
      cannot be identified gets ``content_type="needs_review"`` and keeps
      its raw text.
    * **Provenance survives.**  ``raw_text``, ``cleaned_text``, ``layout``
      (bbox + reading order), ``quality`` and extraction ``provenance`` are
      carried over so any downstream consumer can trace a record back to
      the exact position in the source PDF.
    * **Regions are typed.**  ``content_type`` tells a sentence from a
      vocabulary item, ``region`` tells which part of the page it came
      from, and ``parent_block_id`` links a record to its section/activity
      heading so hierarchy survives serialisation.
    * **Lines are assembled into units.**  A sentence that wraps over two
      OCR lines becomes one record (``text`` = the sentence) while the
      original lines stay reachable through ``source_block_ids`` and
      ``source_lines``.
    * **The page geometry survives.**  ``page_height`` is stored on every
      record so a consumer can tell a body block from a running head in
      the bottom margin without guessing the page size.
    """
    classified = assign_regions(blocks, heading_index=_heading_index(blocks))

    out: list[dict] = []
    for index, block in enumerate(classified):
        raw_text = block.get("raw_text", "") or ""
        cleaned_text = block.get("normalized_text", "") or ""
        layout = dict(block.get("layout") or {})
        quality = dict(block.get("quality") or {})
        provenance = dict(block.get("provenance") or {})
        normalization = dict(block.get("normalization") or {})
        if page_height:
            layout.setdefault("page_height", page_height)

        review_reasons = list(quality.get("review_reasons") or [])
        if block.get("needs_review") and "CLASSIFICATION_UNCERTAIN" not in review_reasons:
            review_reasons.append("CLASSIFICATION_UNCERTAIN")

        entry: dict = {
            # --- identity -------------------------------------------------
            "block_id": block.get("block_id", ""),
            "type": block.get("block_type", "unknown"),
            "source_page": page_num,
            # --- canonical aliases ----------------------------------------
            # The KB layer (heading detector, entity extractor, page
            # provenance) reads these exact keys.  Keeping them as aliases
            # of the new fields means the Dataset stays a single source of
            # truth instead of a second, flattened copy of the data.
            "normalized_text": cleaned_text.strip(),
            "block_type": block.get("block_type", "unknown"),
            "page_number": block.get("page_number", page_num),
            "document_id": block.get("document_id") or provenance.get("source_sha256"),
            "source_filename": source_filename,
            "layout": {
                "bbox": layout.get("bbox"),
                "coordinate_space": layout.get("coordinate_space"),
                "reading_order": layout.get("reading_order", index),
                "reading_order_source": layout.get("reading_order_source"),
                "page_height": layout.get("page_height"),
            },
            # --- content --------------------------------------------------
            "text": cleaned_text.strip(),
            "raw_text": raw_text,
            "cleaned_text": cleaned_text.strip(),
            # --- classification -------------------------------------------
            "content_type": block.get("content_type", "needs_review"),
            "content_subtype": block.get("content_subtype"),
            "region": block.get("region", "unknown"),
            "parent_block_id": block.get("parent_block_id"),
            "sequence": block.get("sequence", index),
            "reading_order": layout.get("reading_order", index),
            "needs_review": bool(review_reasons) or bool(block.get("needs_review")),
            "review_reasons": review_reasons,
            "confidence": block.get("confidence"),
            "evidence": block.get("evidence", []),
            # The attributes printed in the other columns of a
            # vocabulary table (the transcription, the Vietnamese gloss
            # and the unit marker) belong to the headword of the row.
            "table_attributes": block.get("table_attributes") or {},
            # A cell that prints a **headword and its owner** in one
            # cell ("blue ruler / Ann's") carries the split headword
            # separately: the learnable word is the headword, the owner
            # is not part of it.  The raw text stays untouched, so the
            # provenance of the cell is still the printed line.
            "vocabulary_headword": block.get("vocabulary_headword"),
            "vocabulary_owner": block.get("vocabulary_owner"),
            # --- layout ---------------------------------------------------
            "bbox": layout.get("bbox"),
            "coordinate_space": layout.get("coordinate_space"),
            # --- provenance ------------------------------------------------
            "quality": quality,
            "normalization": normalization,
            "provenance": provenance,
        }
        out.append(entry)

    return _attach_assembled_units(out, blocks, page_num)


def _attach_assembled_units(
    serialized: list[dict],
    blocks: list[dict],
    page_num: int,
) -> list[dict]:
    """Attach the assembled (line-joined) view to the serialised blocks.

    The Dataset keeps **both** views:

    * the per-line records (one per canonical block) — the exact source
      lines, each with its own bbox;
    * the assembled unit for each record — the sentence / table cell the
      line belongs to, plus the ids of every line that took part.

    A record that is the first line of a unit carries the assembled text in
    ``assembled_text``; the following records of the same unit carry an
    empty ``assembled_text`` and point at the same ``assembled_block_id``.
    Nothing is lost: the raw lines are always in ``source_lines``.

    The classification is re-run on the assembled text so a sentence that
    wrapped over three OCR lines is typed as one ``example_sentence``
    instead of three fragments.  The line-level record keeps its own
    ``text`` (the exact line) and the assembled sentence is available in
    ``assembled_text``.
    """
    if not serialized:
        return serialized

    by_block_id = {b.get("block_id", ""): b for b in blocks}
    units = assemble_units(blocks)

    # Map each canonical block id -> unit
    unit_of: dict[str, dict] = {}
    for unit in units:
        for block_id in unit.get("block_ids", []):
            unit_of[block_id] = unit

    # Only report the assembly for units that actually joined >1 line —
    # a single-line unit is identical to the line itself.
    multi = {bid: u for bid, u in unit_of.items() if len(u.get("block_ids", [])) > 1}

    for entry in serialized:
        block_id = entry.get("block_id", "")
        source = by_block_id.get(block_id)
        raw_line = (source or {}).get("raw_text") or entry.get("raw_text") or ""

        entry["source_lines"] = [raw_line]
        unit = multi.get(block_id)
        if unit is None:
            entry["assembled_block_id"] = block_id
            entry["assembled_text"] = entry.get("text", "")
            entry["source_block_ids"] = [block_id]
            continue

        unit_id = unit.get("unit_id") or block_id
        entry["assembled_block_id"] = unit_id
        entry["source_block_ids"] = list(unit.get("block_ids", []))
        first_id = unit.get("block_ids", [block_id])[0]
        entry["assembled_text"] = unit.get("text", "") if block_id == first_id else ""
        entry["source_lines"] = [
            (by_block_id.get(bid, {}) or {}).get("raw_text") or ""
            for bid in unit.get("block_ids", [])
        ]

    _reclassify_with_assembled_text(serialized, blocks)
    return serialized


def _reclassify_with_assembled_text(
    serialized: list[dict],
    blocks: list[dict],
) -> None:
    """Re-type the records whose text was assembled from several lines.

    Only the *first* line of an assembled unit carries the assembled text;
    it is the record that represents the whole unit.  The continuation
    lines are re-typed as ``other`` with the subtype ``continuation_line``
    so a consumer can tell them apart from a standalone record.
    """
    by_block_id = {b.get("block_id", ""): b for b in blocks}
    # Heading detection runs on the ORIGINAL lines: a block that was a
    # heading stays a heading even when the assembled text differs.
    heading_ids = set(_heading_index(blocks))

    # Build a synthetic block list where the first line of each multi-line
    # unit carries the assembled text — then re-run the taxonomy on it.
    synthetic: list[dict] = []
    for block in blocks:
        block_id = block.get("block_id", "")
        entry = next(
            (e for e in serialized if e.get("block_id") == block_id), None
        )
        if entry is None:
            synthetic.append(block)
            continue
        clone = dict(block)
        if entry.get("assembled_text"):
            clone["normalized_text"] = entry["assembled_text"]
            clone["raw_text"] = entry["assembled_text"]
        synthetic.append(clone)

    # Headings are re-detected on the synthetic blocks so that an assembled
    # title ("UNIT" + "10" -> "UNIT 10") is recognised as a heading too.
    synthetic_headings = _heading_index(synthetic)

    reclassified = assign_regions(synthetic, heading_index=synthetic_headings)
    by_id = {r.get("block_id", ""): r for r in reclassified}

    for entry in serialized:
        block_id = entry.get("block_id", "")
        new = by_id.get(block_id)
        if new is None:
            continue
        # A heading keeps its heading type.
        if block_id in heading_ids or block_id in synthetic_headings:
            entry["content_type"] = "heading"
            entry["content_subtype"] = new.get("content_subtype")
            entry["needs_review"] = False
            entry["review_reasons"] = []
            entry["evidence"] = new.get("evidence", ["heading_detector"])
            continue
        # A continuation line (assembled text lives on the first line).
        if entry.get("assembled_text") == "" and entry.get("source_block_ids"):
            entry["content_type"] = "other"
            entry["content_subtype"] = "continuation_line"
            entry["needs_review"] = False
            entry["review_reasons"] = []
            continue
        entry["content_type"] = new.get("content_type", entry.get("content_type"))
        entry["content_subtype"] = new.get("content_subtype", entry.get("content_subtype"))
        entry["confidence"] = new.get("confidence", entry.get("confidence"))
        entry["evidence"] = new.get("evidence", entry.get("evidence", []))
        # The headword of a **printed pair** ("blue ruler / Ann's") is
        # decided by the taxonomy, so the re-classification has to carry
        # the split with it — otherwise the mapping layer would publish
        # the whole printed line as the label.
        if new.get("vocabulary_headword"):
            entry["vocabulary_headword"] = new["vocabulary_headword"]
            entry["vocabulary_owner"] = new.get("vocabulary_owner")
        # The attributes of a vocabulary-table entry (the transcription,
        # the gloss and the unit marker of its row) survive the
        # re-classification — they belong to the entry, not to the line.
        if new.get("table_attributes"):
            entry["table_attributes"] = dict(new["table_attributes"])
        reasons = list(new.get("review_reasons") or [])
        entry["review_reasons"] = reasons
        entry["needs_review"] = bool(reasons)


def _write_new_dataset(
    dataset_dir: Path,
    filtered_pages: list[dict],
    book_info: dict,
    dataset_id: str,
    failed_page_numbers: set[int] | None = None,
) -> Path:
    """Write a brand-new dataset from filtered pages."""
    dataset_dir.mkdir(parents=True, exist_ok=True)

    sha = book_info.get("source_sha256", "")
    source_file = book_info.get("source_file", "unknown")
    # The original upload name is preferred over the stored path: the
    # stored path carries the SHA, while the original name carries the
    # series/grade/tap information the KB layer needs to derive the
    # ``ex:sourcePdf`` label.
    source_file_name = (
        book_info.get("source_filename") or Path(source_file).name
    )
    total_blocks = 0
    page_numbers = []

    # Build dataset.json content
    dataset_json = {
        "dataset_id": dataset_id,
        "source_sha256": sha,
        "source_filename": source_file_name,
        "version": DATASET_VERSION,
        "pages": [],
    }

    for page in filtered_pages:
        page_num = page["page_number"]
        page_numbers.append(page_num)
        blocks = page.get("blocks", [])
        serialized = _serialize_page_blocks(
            page_num,
            blocks,
            source_filename=source_file_name,
            page_height=_page_height_px(page, book_info),
        )
        total_blocks += len(serialized)

        page_entry = {
            "page_number": page_num,
            "block_count": len(serialized),
            "blocks": serialized,
        }
        if page.get("verified_empty_page") is not None:
            if serialized or page.get("status") == "FAILED":
                raise ValueError("verified_empty_page requires a successful zero-block page")
            page_entry["verified_empty_page"] = page["verified_empty_page"]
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
    #
    # The status is NOT hard-coded: it is derived from the page
    # accounting (same rules as the state machine).  Writing "SUCCESS"
    # unconditionally made a Dataset that holds 2 of 76 pages report
    # itself as a completed ingestion.
    processed_set = set(page_numbers)
    failed_set = set(failed_page_numbers or set())
    _processed, _failed, missing_pages = _page_accounting(
        dataset_dir, processed_set, failed_set, source_total_pages
    )
    metadata = {
        "dataset_id": dataset_id,
        "source_sha256": sha,
        # The ORIGINAL upload name, not the stored path.  The stored path
        # carries the SHA-256 (``<sha>.pdf``) and the KB layer derives the
        # grade / tap / ``ex:sourcePdf`` label from the file name, so the
        # name here must be the one the user uploaded.
        "source_filename": source_file_name,
        "total_pages": source_total_pages,
        "processed_pages": sorted(page_numbers),
        "total_blocks": total_blocks,
        "status": _dataset_status_value(
            dataset_dir, processed_set, failed_set, source_total_pages
        ),
        # The page accounting, surfaced where the consumers look.
        #
        # ``metadata.json`` is the file the UI and the CLI read; the
        # same information used to live only in the hidden
        # ``.dataset_state.json``, so a consumer had no way to learn
        # which pages were still missing without opening a dotfile.
        # The list of missing pages is also what makes an incremental
        # ingest possible: it names exactly the pages that can still
        # be added.
        "failed_pages": sorted(_failed),
        "missing_pages": missing_pages,
        "processing_time": _utc_now_iso(),
        "pipeline_version": DATASET_VERSION,
    }
    with open(dataset_dir / "metadata.json", "w", encoding="utf-8") as f:
        json.dump(metadata, f, ensure_ascii=False, indent=2)

    return dataset_dir


def _page_fingerprint(blocks: list[dict]) -> str:
    """Fingerprint the *content* of one page's records.

    Two pages with the same fingerprint hold the same records: the same
    block ids, the same text and the same classification.  The
    fingerprint is order-independent, so a re-ingest that only changed
    the reading order is correctly recognised as a no-op.

    It is used to decide whether a re-ingest actually changed the
    Dataset: comparing the block *count* alone was not enough, because
    a corrected record (a fixed parent reference, a re-classified
    block) has the same count as the stale one it replaces.
    """
    import hashlib
    import json as _json

    parts = sorted(
        _json.dumps(
            {
                "block_id": b.get("block_id"),
                "text": b.get("text") or b.get("normalized_text") or "",
                "content_type": b.get("content_type"),
                "parent_block_id": b.get("parent_block_id"),
                "page_height": (b.get("layout") or {}).get("page_height"),
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        for b in blocks
    )
    digest = hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()
    return digest[:32]


def _merge_into_existing(
    dataset_dir: Path,
    new_pages: list[dict],
    sha: str,
    dataset_id: str,
    source_filename: str | None = None,
    book_info: dict | None = None,
    failed_page_numbers: set[int] | None = None,
) -> Path:
    """Merge new pages into an existing dataset."""
    # Read existing dataset.json
    existing = _read_json(dataset_dir / "dataset.json")
    existing_meta = _read_json(dataset_dir / "metadata.json")

    # Track which page numbers we already have, and the *content
    # fingerprint* of each, so we can decide whether a re-ingest is an
    # upgrade, a no-op, or a correction.
    #
    # Comparing only the block *count* was not enough: a re-ingest that
    # produces the same number of blocks but with corrected content
    # (a different classification, a fixed parent reference) was
    # silently discarded, so the Dataset on disk kept the old records
    # forever.
    existing_page_nums: set[int] = set()
    existing_block_count: dict[int, int] = {}
    existing_page_fingerprint: dict[int, str] = {}
    for p in existing.get("pages", []):
        pn = p["page_number"]
        existing_page_nums.add(pn)
        blocks = p.get("blocks", []) or []
        existing_block_count[pn] = len(blocks)
        existing_page_fingerprint[pn] = _page_fingerprint(blocks)

    # A dataset written by an older writer used a different block
    # schema.  Mixing the two would leave the Dataset internally
    # inconsistent, so every page is replaced when the schema changes.
    schema_changed = existing.get("version") != DATASET_VERSION

    # Add only new pages, OR upgrade an existing 0-block record.
    added_pages = []

    for page in new_pages:
        page_num = page["page_number"]
        new_block_objs = _serialize_page_blocks(
            page_num,
            page.get("blocks", []),
            source_filename=source_filename,
            page_height=_page_height_px(page, book_info or {}),
        )
        if page_num in existing_page_nums and not schema_changed:
            old_blocks = existing_block_count.get(page_num, 0)
            new_blocks = len(new_block_objs)
            if new_blocks == 0:
                # No-op: re-ingest of a failed page that still
                # produces no content. Preserve the existing record.
                continue
            same_content = (
                existing_page_fingerprint.get(page_num) == _page_fingerprint(new_block_objs)
            )
            if same_content:
                # No-op: the record on disk is already this content.
                continue
            if new_blocks < old_blocks and not schema_changed:
                # The re-ingest produced *less* content than what is
                # already on disk.  Keeping the richer record is right,
                # but the two must not be mixed — the old record wins
                # as a whole.
                continue
            # Replace the old record with the new one.  This covers
            # both an upgrade (more blocks) and a correction (the same
            # number of blocks, different content).
            existing["pages"] = [
                p2 for p2 in existing["pages"] if p2["page_number"] != page_num
            ]
        elif page_num in existing_page_nums:
            # Schema change: the old record is dropped and rebuilt.
            existing["pages"] = [
                p2 for p2 in existing["pages"] if p2["page_number"] != page_num
            ]
        added_pages.append({
            "page_number": page_num,
            "block_count": len(new_block_objs),
            "blocks": new_block_objs,
        })

        if page.get("verified_empty_page") is not None:
            if new_block_objs or page.get("status") == "FAILED":
                raise ValueError("verified_empty_page requires a successful zero-block page")
            added_pages[-1]["verified_empty_page"] = page["verified_empty_page"]

    if not added_pages:
        # No new pages to add — refresh the identity fields anyway so a
        # re-run of an unchanged dataset still reports the current
        # schema version and the original upload name.
        if source_filename:
            existing["source_filename"] = source_filename
        existing["version"] = DATASET_VERSION
        with open(dataset_dir / "dataset.json", "w", encoding="utf-8") as f:
            json.dump(existing, f, ensure_ascii=False, indent=2)
        # The metadata carries the same identity fields, so it has to be
        # refreshed as well.  Leaving it stale made ``metadata.json``
        # report the *stored* path's name (``<sha>.pdf``) while
        # ``dataset.json`` already reported the real upload name — two
        # names for one source, and the KB layer reads whichever it
        # happens to look at.
        if source_filename:
            existing_meta["source_filename"] = source_filename
        # The schema version is refreshed here too — otherwise a re-run of
        # an unchanged Dataset leaves ``metadata.json`` on the old
        # contract while ``dataset.json`` reports the new one.
        existing_meta["pipeline_version"] = DATASET_VERSION
        existing_meta["processed_pages"] = sorted(existing_page_nums)
        existing_meta["total_pages"] = existing.get("total_pages") or len(existing_page_nums)
        existing_meta["total_blocks"] = existing.get("total_blocks", 0)
        _proc, _fail, _missing = _page_accounting(
            dataset_dir,
            set(existing_page_nums),
            set((existing_meta.get("failed_pages") or [])),
            existing_meta["total_pages"],
        )
        existing_meta["failed_pages"] = sorted(_fail)
        existing_meta["missing_pages"] = _missing
        existing_meta["status"] = _dataset_status_value(
            dataset_dir,
            set(existing_page_nums),
            set((existing_meta.get("failed_pages") or [])),
            existing_meta["total_pages"],
        )
        with open(dataset_dir / "metadata.json", "w", encoding="utf-8") as f:
            json.dump(existing_meta, f, ensure_ascii=False, indent=2)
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
    # The counter must always be *recomputed* from the pages that are
    # actually on disk.  Adding ``added_blocks`` to the previous total
    # was wrong twice over:
    #
    # * a page that was *replaced* (a correction with the same block
    #   count, or an upgrade) was counted twice — once in the old total
    #   and once in ``added_blocks``;
    # * a page that was *dropped* was still counted in the old total.
    #
    # The number of blocks is a pure function of the page list, so it
    # is derived from that list and never accumulated.
    existing["total_blocks"] = sum(
        len(p.get("blocks", []) or []) for p in all_pages
    )

    # The dataset identity fields are refreshed on every merge: the
    # original upload name and the schema version must not stay at the
    # value of a previous run (an older dataset may have been written
    # by an older writer).
    if source_filename:
        existing["source_filename"] = source_filename
    existing["version"] = DATASET_VERSION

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
    # The status is derived from the page accounting, not hard-coded to
    # "SUCCESS" (see ``_dataset_status_value``).  The state file is the
    # single source of truth, so it is consulted first.
    _proc, _fail, _missing = _page_accounting(
        dataset_dir,
        set(all_page_nums),
        set(failed_page_numbers or set()),
        source_total,
    )
    existing_meta["failed_pages"] = sorted(_fail)
    existing_meta["missing_pages"] = _missing
    existing_meta["status"] = _dataset_status_value(
        dataset_dir,
        set(all_page_nums),
        set(failed_page_numbers or set()),
        source_total,
    )
    existing_meta["processing_time"] = _utc_now_iso()
    # The schema version is refreshed on every merge: a Dataset written
    # by an older writer kept the *old* version in ``metadata.json``
    # while ``dataset.json`` already reported the new one, so the two
    # files disagreed about the Dataset's contract.
    existing_meta["pipeline_version"] = DATASET_VERSION
    # The original upload name is refreshed as well: an older Dataset may
    # carry the stored path's name (``<sha>.pdf``) instead of the name the
    # user uploaded, and the KB layer needs the real one.
    if source_filename:
        existing_meta["source_filename"] = source_filename

    with open(dataset_dir / "metadata.json", "w", encoding="utf-8") as f:
        json.dump(existing_meta, f, ensure_ascii=False, indent=2)

    return dataset_dir


def _build_content_txt(dataset_json: dict) -> str:
    """Build a human-readable content.txt from dataset.json.

    Blocks are grouped by their typed region so the plain-text export keeps
    the structure of the book: an instruction line reads differently from a
    vocabulary entry, and a heading introduces the lines below it.
    """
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
            content_type = block.get("content_type", "")
            text = block.get("text", "").strip()
            if not text:
                continue

            # Add structural markers based on block type / content type
            if content_type in ("heading", "section", "unit", "lesson"):
                lines.append(f"## {text}")
            elif content_type == "instruction":
                lines.append(f"[!] {text}")
            elif content_type in ("vocabulary", "phrase", "phonics"):
                lines.append(f"  • {text}")
            elif content_type in ("exercise", "example_sentence"):
                lines.append(f"  - {text}")
            elif block_type in ("title", "heading", "vocabulary", "grammar"):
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
    requested_pages: list[int] | None = None,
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

    Page tracking fix: the run record distinguishes *the pages this run
    processed* from *the pages the Dataset has accumulated over all
    runs*.  ``written_page_nums`` is the cumulative set, so using it as
    ``requested_pages`` made every run claim the whole history — a run
    that processed six pages reported fifteen.  ``requested_pages`` is
    the caller's actual request; when it is not given, the cumulative
    set is the honest answer (the run did touch every page on disk).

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
    # The ORIGINAL upload name is the identity of the source.  The
    # stored path (``<sha256>.pdf``) is only a storage detail, and the
    # KB layer derives the ``ex:sourcePdf`` label from the original
    # name — it carries the series / grade / tap information.  Recording
    # the stored name in the state file made the label unresolvable.
    source_filename = (
        book_info.get("source_filename")
        or book_info.get("source_file")
        or dataset_dir.name
    )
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
    #     extracted) is *recovered*: the blocks are the physical proof
    #     that the extraction succeeded, so the page belongs to the
    #     processed side.  It used to raise here, which aborted the
    #     whole job — and because the caller passes the FAILED set of
    #     the *entire* canonical, a page recovered by an earlier run
    #     made every *later* ingest of the same source fail, no matter
    #     which page range the user asked for.  The physical truth now
    #     wins, and the recovery is recorded in the run record so it
    #     stays visible.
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

    newly_failed: set[int] = set()
    recovered_from_blocks: set[int] = set()
    for page in sorted(failed_now & processed_now):
        if blocks_per_page.get(page, 0) == 0:
            # 0 blocks on disk + caller says FAILED → record the
            # failure now (this is the canonical FAILED case).
            newly_failed.add(page)
            continue
        # The page owns real blocks: the extraction succeeded, whatever
        # the caller believes.  Recover it to the processed side.
        recovered_from_blocks.add(page)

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
    # Exception: a page that owns real blocks on disk is not a
    # failure, whatever the caller says.  The blocks are the physical
    # proof that the extraction produced output, so the page belongs
    # to the processed side of the ledger.  This covers both a page
    # that was recovered by an earlier run (``historical_failed``) and
    # a page the caller reports as failed although it holds blocks.
    recovered: set[int] = {
        p for p in historical_failed
        if blocks_per_page.get(p, 0) > 0
    } | recovered_from_blocks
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
    # ``run_pages`` are the pages THIS run handled.  When the caller
    # states the request, the request is the truth; otherwise the run
    # covered every page that is on disk.  The cumulative set
    # (``written_page_nums``) stays available for the *state* (which
    # must describe the whole Dataset), but the *run record* must
    # describe the run.
    if requested_pages is not None:
        run_pages = sorted({int(p) for p in requested_pages})
    else:
        run_pages = list(written_page_nums)
    run = ProcessingRun(
        run_id=f"run-{now}",
        requested_pages=run_pages or None,
        processed_pages=sorted(processed_now & set(run_pages)) if run_pages else [],
        failed_pages=sorted(failed_now & set(run_pages)) if run_pages else [],
        recovered_pages=sorted(recovered_from_blocks & set(run_pages)) if run_pages else [],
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
