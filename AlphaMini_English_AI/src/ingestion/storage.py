"""Strict immutable canonical storage and reusable-cache lookup."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
from uuid import uuid4

__version__ = "1.1.0"


class CanonicalIntegrityError(RuntimeError):
    """Canonical content is unsafe, corrupt, incomplete, or violates the contract."""


_PAYLOAD_FILES = {
    "book": "book.json",
    "pages": "pages.jsonl",
    "blocks": "blocks.jsonl",
    "validation_report": "validation_report.json",
    "review_queue": "review_queue.jsonl",
}
_RESERVED_OUTPUT_NAMES = {name.casefold() for name in _PAYLOAD_FILES.values()} | {"manifest.json"}
_WINDOWS_RESERVED = {"con", "prn", "aux", "nul"} | {
    f"com{i}" for i in range(1, 10)
} | {f"lpt{i}" for i in range(1, 10)}
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_SAFE_FINGERPRINT = re.compile(r"^[A-Za-z0-9._-]+$")
_RUN_ID = re.compile(r"^(?:pages-\d+-(?:\d+|all)__)?\d{8}T\d{12}Z-[0-9a-f]{32}$")


def _build_run_id(ts_run: str, pages_from: int | None, pages_to: int | None) -> str:
    """Build canonical run_dir name (Phase 11.8).

    Format:
        - With pages:    ``pages-<from>-<to>__<ts_run>``
        - ALL (to<=0):   ``pages-<from>-all__<ts_run>``
        - Legacy (None): ``<ts_run>``

    Public để test có thể verify logic mà không cần setup full payload.
    """
    if pages_from is not None and pages_to is not None:
        to_label = pages_to if pages_to > 0 else "all"
        return f"pages-{pages_from}-{to_label}__{ts_run}"
    return ts_run


def _strict_object_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise CanonicalIntegrityError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value: str):
    raise CanonicalIntegrityError(f"Non-finite JSON number: {value}")


def _strict_json_loads(text: str, *, require_object: bool = True):
    try:
        value = json.loads(
            text,
            object_pairs_hook=_strict_object_pairs,
            parse_constant=_reject_constant,
        )
    except (json.JSONDecodeError, UnicodeError, ValueError, TypeError) as exc:
        if isinstance(exc, CanonicalIntegrityError):
            raise
        raise CanonicalIntegrityError(f"Invalid canonical JSON: {exc}") from exc
    if require_object and not isinstance(value, dict):
        raise CanonicalIntegrityError("Canonical JSON record must be an object")
    return value


def _json_bytes(value: object) -> bytes:
    try:
        return (
            json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n"
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise CanonicalIntegrityError(f"Unsupported canonical value: {exc}") from exc


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_plain_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_source_hash(value: str) -> None:
    if not isinstance(value, str) or not _HEX64.fullmatch(value):
        raise CanonicalIntegrityError("source_hash must be a lowercase SHA-256 hex digest")


def _validate_fingerprint(value: str) -> None:
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 200
        or not _SAFE_FINGERPRINT.fullmatch(value)
        or value in {".", ".."}
        or value.casefold() in _WINDOWS_RESERVED
    ):
        raise CanonicalIntegrityError("Unsafe pipeline fingerprint")


def _source_dir_name(source_hash: str) -> str:
    """Compact deterministic directory key; full identity stays in manifest."""
    _validate_source_hash(source_hash)
    return f"s-{source_hash[:32]}"


def _fingerprint_dir_name(fingerprint: str) -> str:
    """Compact deterministic directory key to avoid Windows MAX_PATH issues."""
    _validate_fingerprint(fingerprint)
    digest = hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()
    return f"f-{digest[:32]}"


def _validate_relative_path(value: str, *, allow_source: bool = False) -> str:
    if not isinstance(value, str) or not value or "\x00" in value or "\\" in value:
        raise CanonicalIntegrityError(f"Unsafe canonical path: {value!r}")
    if (
        value.startswith("/")
        or "//" in value
        or "/./" in f"/{value}/"
        or "/../" in f"/{value}/"
        or ":" in value
    ):
        raise CanonicalIntegrityError(f"Unsafe canonical path: {value!r}")
    path = PurePosixPath(value)
    parts = path.parts
    if not parts or any(part in {"", ".", ".."} for part in parts):
        raise CanonicalIntegrityError(f"Unsafe canonical path: {value!r}")
    for part in parts:
        if part.endswith((".", " ")):
            raise CanonicalIntegrityError(f"Unsafe Windows path component: {part!r}")
        stem = part.split(".", 1)[0].casefold()
        if stem in _WINDOWS_RESERVED:
            raise CanonicalIntegrityError(f"Reserved Windows path component: {part!r}")
    folded = value.casefold()
    if not allow_source:
        if folded in _RESERVED_OUTPUT_NAMES or folded.startswith("sources/"):
            raise CanonicalIntegrityError(f"Asset collides with reserved canonical path: {value!r}")
    return path.as_posix()


def _validate_payload(payload: dict, source_hash: str, asset_paths: set[str]) -> None:
    if not isinstance(payload, dict):
        raise CanonicalIntegrityError("Canonical payload must be an object")
    missing = [key for key in _PAYLOAD_FILES if key not in payload]
    if missing:
        raise CanonicalIntegrityError(f"Missing canonical payload keys: {missing}")

    # Ensure every value is strict JSON before any directory is created.
    for key in _PAYLOAD_FILES:
        value = payload[key]
        if isinstance(value, list):
            for row in value:
                if not isinstance(row, dict):
                    raise CanonicalIntegrityError(f"{key} rows must be objects")
                _json_bytes(row)
        else:
            if not isinstance(value, dict):
                raise CanonicalIntegrityError(f"{key} must be an object")
            _json_bytes(value)

    book = payload["book"]
    pages = payload["pages"]
    blocks = payload["blocks"]
    report = payload["validation_report"]
    review = payload["review_queue"]

    if book.get("document_id") != source_hash or book.get("source_sha256") != source_hash:
        raise CanonicalIntegrityError("Book identity does not match source SHA-256")
    page_count = book.get("page_count")
    selected_count = book.get("selected_page_count")
    if not _is_plain_int(page_count) or page_count < 1:
        raise CanonicalIntegrityError("book.page_count must be a positive integer")
    if not _is_plain_int(selected_count) or selected_count != len(pages) or not pages:
        raise CanonicalIntegrityError("book.selected_page_count does not match selected pages")
    if "block_count" in book and book["block_count"] != len(blocks):
        raise CanonicalIntegrityError("book.block_count mismatch")

    page_ids: set[str] = set()
    page_numbers: set[int] = set()
    block_refs: list[str] = []
    page_by_block: dict[str, int] = {}
    failed_page_numbers: set[int] = set()
    for page in pages:
        page_id = page.get("page_id")
        number = page.get("page_number")
        if not isinstance(page_id, str) or not page_id or page_id in page_ids:
            raise CanonicalIntegrityError("Duplicate or invalid page_id")
        if not _is_plain_int(number) or number < 1 or number > page_count or number in page_numbers:
            raise CanonicalIntegrityError("Duplicate or invalid page_number")
        if page.get("document_id") != source_hash:
            raise CanonicalIntegrityError("Page document identity mismatch")
        refs_b = page.get("block_ids")
        if not isinstance(refs_b, list) or not all(isinstance(item, str) for item in refs_b):
            raise CanonicalIntegrityError("page.block_ids must be a string list")
        if len(refs_b) != len(set(refs_b)):
            raise CanonicalIntegrityError("Duplicate page record reference")
        for item in refs_b:
            if item in page_by_block:
                raise CanonicalIntegrityError("Block referenced by multiple pages")
            page_by_block[item] = number
        block_refs.extend(refs_b)
        if page.get("status") == "FAILED":
            failed_page_numbers.add(number)
        page_ids.add(page_id)
        page_numbers.add(number)

    block_ids: set[str] = set()
    for block in blocks:
        block_id = block.get("block_id")
        number = block.get("page_number")
        if not isinstance(block_id, str) or not block_id or block_id in block_ids:
            raise CanonicalIntegrityError("Duplicate or invalid block_id")
        if block.get("document_id") != source_hash or number not in page_numbers:
            raise CanonicalIntegrityError("Orphan or wrong-document block")
        if block_id not in page_by_block or page_by_block[block_id] != number:
            raise CanonicalIntegrityError("Block/page reference mismatch")
        if not isinstance(block.get("raw_text"), str):
            raise CanonicalIntegrityError("Block raw_text is required")
        provenance = block.get("provenance")
        if not isinstance(provenance, dict):
            raise CanonicalIntegrityError("Block provenance is required")
        if provenance.get("source_sha256") != source_hash:
            raise CanonicalIntegrityError("Block provenance source hash mismatch")
        if provenance.get("page_number") != number:
            raise CanonicalIntegrityError("Block provenance page mismatch")
        block_ids.add(block_id)
    if set(block_refs) != block_ids or len(block_refs) != len(blocks):
        raise CanonicalIntegrityError("Canonical block references are incomplete")

    status = report.get("status")
    failed_pages = report.get("failed_pages", [])
    if status not in {"COMPLETE", "PARTIAL", "FAILED"}:
        raise CanonicalIntegrityError("Invalid validation status")
    if not isinstance(failed_pages, list) or not all(_is_plain_int(item) for item in failed_pages):
        raise CanonicalIntegrityError("validation_report.failed_pages must be an integer list")
    if len(failed_pages) != len(set(failed_pages)) or not set(failed_pages).issubset(page_numbers):
        raise CanonicalIntegrityError("Invalid failed_pages reference")
    if status == "COMPLETE":
        if failed_pages or failed_page_numbers:
            raise CanonicalIntegrityError("COMPLETE canonical cannot contain failed pages")
    elif failed_page_numbers and set(failed_pages) != failed_page_numbers:
        raise CanonicalIntegrityError("Failed page list does not match page statuses")
    if not isinstance(review, list) or not all(isinstance(row, dict) for row in review):
        raise CanonicalIntegrityError("review_queue rows must be objects")


def _validate_file_manifest_entry(name: str, info: object) -> None:
    _validate_relative_path(name, allow_source=True)
    if not isinstance(info, dict) or set(info) != {"sha256", "size"}:
        raise CanonicalIntegrityError(f"Invalid manifest file metadata: {name}")
    if not isinstance(info["sha256"], str) or not _HEX64.fullmatch(info["sha256"]):
        raise CanonicalIntegrityError(f"Invalid manifest SHA-256: {name}")
    if not _is_plain_int(info["size"]) or info["size"] < 0:
        raise CanonicalIntegrityError(f"Invalid manifest size: {name}")


def _validate_merged_payload(merged: dict, source_hash: str) -> None:
    """Validate the *merged* canonical payload before it reaches the disk.

    The regular :func:`_validate_payload` describes a **single run**:
    ``book.selected_page_count`` is the number of pages that run
    processed.  A merged canonical is different — it accumulates the
    pages of every run — so the single-run rule does not apply to it.

    What must hold for a merged canonical is the *internal consistency*
    of the page records and the block array:

    * every block belongs to a page that exists;
    * every page's ``block_ids`` matches the blocks that actually
      belong to it (no missing reference, no dangling reference);
    * a page is not both ``FAILED`` and the owner of real blocks.

    The last rule is the one that used to be violated: a page recovered
    by a later run kept ``status=FAILED`` while the block array held
    its real content.  The merged payload is validated so the
    contradiction is caught at the place where it is created.
    """
    pages = merged.get("pages") or []
    blocks = merged.get("blocks") or []

    page_by_number: dict[int, dict] = {}
    for page in pages:
        pn = page.get("page_number")
        if not _is_plain_int(pn):
            raise CanonicalIntegrityError("Merged canonical has an invalid page_number")
        if pn in page_by_number:
            raise CanonicalIntegrityError(
                f"Merged canonical has a duplicate page_number: {pn}"
            )
        page_by_number[pn] = page

    block_owner: dict[str, int] = {}
    for block in blocks:
        bid = block.get("block_id")
        pn = block.get("page_number")
        if not isinstance(bid, str) or not bid:
            raise CanonicalIntegrityError("Merged canonical has a block without an id")
        if not _is_plain_int(pn):
            raise CanonicalIntegrityError(
                f"Merged canonical block {bid} has an invalid page_number"
            )
        if pn not in page_by_number:
            raise CanonicalIntegrityError(
                f"Merged canonical block {bid} points at a missing page {pn}"
            )
        if bid in block_owner:
            raise CanonicalIntegrityError(
                f"Merged canonical has a duplicate block_id: {bid}"
            )
        block_owner[bid] = pn

    for pn, page in page_by_number.items():
        refs = page.get("block_ids")
        if not isinstance(refs, list) or not all(isinstance(r, str) for r in refs):
            raise CanonicalIntegrityError(
                f"Merged canonical page {pn} has an invalid block_ids list"
            )
        expected = {bid for bid, owner in block_owner.items() if owner == pn}
        if set(refs) != expected:
            raise CanonicalIntegrityError(
                f"Merged canonical page {pn} block_ids do not match the block "
                f"array: declared={len(refs)} actual={len(expected)}"
            )
        if page.get("status") == "FAILED" and expected:
            raise CanonicalIntegrityError(
                f"Merged canonical page {pn} is FAILED but owns "
                f"{len(expected)} block(s) — the page record contradicts the "
                f"block array"
            )


def _reconcile_page_records(
    pages: list[dict],
    blocks_by_page: dict[int, list[str]],
) -> list[dict]:
    """Make every page record agree with the blocks that exist for it.

    The canonical payload stores the page records and the block array
    separately.  After an incremental re-ingest the two can drift apart:

    * the page record says ``status="FAILED"`` while the block array
      already holds real blocks for that page (the page was recovered
      by a later run, but its *record* was never rewritten);
    * the page record lists ``block_ids`` that the block array does not
      contain (the page was partially rewritten).

    A canonical that contradicts itself is unusable: the state machine
    reads ``status`` to decide whether the page is processed or failed,
    the validator reads ``block_ids`` to decide whether the payload is
    complete, and the two answers contradict each other.

    The reconciliation is driven purely by the *physical* content:

    * a page that owns at least one block cannot be ``FAILED`` — the
      blocks are the proof that the extraction produced output — so it
      is recovered to ``SUCCESS``;
    * a page that owns no block and is not ``FAILED`` is a legitimately
      blank page (a scanned page with no text): it stays ``SUCCESS``;
    * ``block_ids`` is rewritten from the block array so the record
      always points at blocks that really exist.

    Nothing here is specific to a document, a page number or a file
    name: the same rule heals every book.
    """
    out: list[dict] = []
    for page in pages:
        pn = page.get("page_number")
        if not _is_plain_int(pn):
            out.append(page)
            continue
        owned = blocks_by_page.get(pn, [])
        record = dict(page)
        if owned:
            # The page produced output — it cannot be a failure.
            if record.get("status") == "FAILED":
                record["status"] = "SUCCESS"
                warnings = list(record.get("warnings") or [])
                if not any(
                    str(w).startswith("PAGE_RECOVERED_FROM_BLOCKS")
                    for w in warnings
                ):
                    warnings.append("PAGE_RECOVERED_FROM_BLOCKS")
                record["warnings"] = warnings
        record["block_ids"] = list(owned)
        out.append(record)
    return out


def _recompute_merged_summary(merged: dict, incoming: dict) -> None:
    """Bring the merged canonical's *summary* back in line with its content.

    :func:`_reconcile_page_records` fixes the page records, but the
    summary that describes them — ``book.block_count`` and
    ``validation_report`` — is copied verbatim from the run that
    happened to write the canonical **first**.  After an incremental
    re-ingest the merged canonical therefore describes a run that no
    longer exists:

    * ``book.block_count`` counts only the blocks of that first run
      while the canonical holds the blocks of every run;
    * ``validation_report.page_count`` / ``block_count`` are stale;
    * ``validation_report.failed_pages`` misses the pages that failed
      in a *later* run, and ``validation_report.status`` still says
      ``COMPLETE`` — a canonical that claims to be complete while two
      of its pages are marked ``FAILED``.

    The stale verdict is not cosmetic: :func:`src.canonical.service.
    load_payload` refuses a canonical whose ``validation_report`` is
    not ``COMPLETE``, and ``reusable`` is what tells the loader the
    payload may be reused.  A merged canonical that accumulated a
    failure must not advertise itself as ``COMPLETE``.

    The summary is recomputed from the *merged* content with
    :func:`src.ingestion.models.build_validation` — the same rule the
    single-run path uses — so there is exactly one definition of the
    verdict and no second copy of the rules to drift.  Nothing here
    looks at a page number, a file name or a document: the same rule
    holds for every book.

    Scope of the two fields:

    * ``validation_report`` describes the **merged content** — it is
      recomputed from the merged pages and blocks;
    * ``book`` describes the **run** — its ``status`` and page
      selection stay the last run's (the job verdict is derived from
      them), only the block counter is corrected because after the
      merge it is a fact about the content, not about the run.

    ``reusable`` is decided by the *merged* content, not by the last
    run: a canonical that accumulated a failed page is not reusable
    as a whole, whatever the last run's verdict was.
    """
    from .models import build_validation

    pages = merged.get("pages") or []
    blocks = merged.get("blocks") or []
    # The book is copied so the caller's payload is not mutated.
    book = dict(merged.get("book") or {})
    merged["book"] = book

    report, _review = build_validation(book, pages, blocks)

    # The review queue of a merged canonical is the union of the review
    # queues of every run, so its length — not the length of the
    # freshly rebuilt review list — is what the report must advertise.
    report["review_count"] = len(merged.get("review_queue") or [])

    # A run that was interrupted leaves a PARTIAL verdict.  The merged
    # canonical is then incomplete as well (the pages of that run were
    # never materialised), so the merged verdict stays PARTIAL.
    previous = incoming.get("validation_report")
    if isinstance(previous, dict) and previous.get("status") == "PARTIAL":
        report["status"] = "PARTIAL"
        report["valid"] = False

    # ``reusable`` follows the merged content: a canonical that holds
    # a failed page must not be advertised as reusable, even when the
    # last run was clean.
    report["reusable"] = bool(report["status"] == "COMPLETE" and report["valid"])

    merged["validation_report"] = report

    # The book block counter is a fact about the canonical, not about
    # the run that wrote it last.
    book["block_count"] = len(blocks)


class CanonicalStore:
    """ONE source = ONE directory. Page upsert (merge + deduplicate) on each save.

    New structure: data/canonical/<source_dir>/
      canonical.json   — merged pages + blocks + book + review
      manifest.json     — source identity + format metadata
      sources/original.<ext> — single source copy

    Backward-compat: load() also reads legacy <source>/<fingerprint>/<run_id>/
    """

    _ONE_FILE = "canonical.json"

    def __init__(self, root: Path):
        self.root = Path(root)
        if os.name == "nt":
            absolute = str(self.root.absolute())
            if not absolute.startswith("\\\\?\\"):
                absolute = (
                    "\\\\?\\UNC\\" + absolute[2:]
                    if absolute.startswith("\\\\")
                    else "\\\\?\\" + absolute
                )
            self.root = Path(absolute)

    # ------------------------------------------------------------------
    # New ONE-source helpers
    # ------------------------------------------------------------------

    def _one_dir(self, source_hash: str) -> Path:
        return self.root / _source_dir_name(source_hash)

    def _one_path(self, source_hash: str) -> Path:
        return self._one_dir(source_hash) / self._ONE_FILE

    def _manifest_path(self, source_hash: str) -> Path:
        return self._one_dir(source_hash) / "manifest.json"

    def _source_copy_path(self, source_hash: str, ext: str) -> Path:
        return self._one_dir(source_hash) / "sources" / f"original{ext.lower()}"

    def find_one(self, source_hash: str) -> Path | None:
        """Return canonical directory path if one exists for this source."""
        _validate_source_hash(source_hash)
        d = self._one_dir(source_hash)
        if not d.is_dir():
            return None
        if not self._one_path(source_hash).is_file():
            return None
        return d

    # ------------------------------------------------------------------
    # lookup / find_reusable — for backward compatibility with existing callers
    # ------------------------------------------------------------------

    def lookup(self, source_hash: str, fingerprint: str) -> tuple[Path, dict] | None:
        """Return (run_path, payload) of the newest COMPLETE run matching source+fingerprint.

        Checks new ONE structure first, then falls back to legacy lookup.

        ONE structure: ONE directory per source stores merged pages from many
        ingest jobs. The merged `book` only reflects the latest job's
        `selected_pages` even though the file may contain pages from earlier
        runs. We MUST check that the request fingerprint matches the latest
        `processing_history` entry — otherwise the caller would receive a
        payload whose `selected_pages` does not reflect their request, leading
        to silent dataset corruption (Bug 5).
        """
        _validate_source_hash(source_hash)
        _validate_fingerprint(fingerprint)
        # NEW: check ONE structure
        one_json = self._one_path(source_hash)
        if one_json.is_file():
            try:
                payload = _strict_json_loads(
                    one_json.read_text(encoding="utf-8", errors="strict")
                )
                # Bug 5.1 fix: verify fingerprint match before returning the
                # merged canonical. If the latest run's fingerprint does not
                # match the caller's request, treat as cache miss so the
                # pipeline re-runs and merges the new pages in.
                history = payload.get("processing_history") or []
                latest_fp = history[-1].get("fingerprint") if history else None
                if latest_fp is not None and latest_fp != fingerprint:
                    # Fingerprint mismatch — fall through to legacy lookup
                    # (which will also miss) so caller treats this as no cache.
                    pass
                else:
                    return (self._one_dir(source_hash), payload)
            except CanonicalIntegrityError:
                pass
        # LEGACY: search runs
        parent = self.root / _source_dir_name(source_hash) / _fingerprint_dir_name(fingerprint)
        if not parent.is_dir():
            return None
        runs = sorted(
            (d for d in parent.iterdir() if d.is_dir() and _RUN_ID.fullmatch(d.name)),
            key=lambda d: d.name,
        )
        if not runs:
            return None
        try:
            payload = self._load_legacy(runs[-1])
            return (runs[-1], payload)
        except CanonicalIntegrityError:
            return None

    def find_reusable(self, source_hash: str, fingerprint: str) -> Path | None:
        """Return the newest COMPLETE run directory for this source+fingerprint, or None."""
        result = self.lookup(source_hash, fingerprint)
        return result[0] if result else None

    # ------------------------------------------------------------------
    # Page/block/review upsert
    # ------------------------------------------------------------------

    def _upsert_pages(self, existing: dict, incoming: dict) -> dict:
        """Merge incoming pages into existing, deduplicating by page_number.

        Page-status reconciliation (Phase 14)
        -------------------------------------
        A page record carries two independent facts: its *status*
        (``SUCCESS`` / ``FAILED``) and the *blocks* it owns.  The two
        can disagree after an incremental re-ingest, and the
        disagreement used to be persisted verbatim:

        * run 1 — page 73 fails (OCR error) → record ``status=FAILED``,
          ``block_ids=[]``;
        * run 2 — the same page is processed successfully → the *blocks*
          are merged into the top-level ``blocks`` array, but the page
          *record* was never rewritten, so it kept ``status=FAILED``.

        The result is a canonical that contradicts itself: the page has
        36 real blocks yet is declared FAILED.  Downstream this surfaces
        as "page is both physically written and reported FAILED" and
        aborts the ingest job — a *new* file would fail for a reason
        that has nothing to do with the new file.

        The page record is therefore reconciled against the physical
        truth of the merged blocks: a page that owns at least one block
        cannot be FAILED, because the blocks are the evidence that the
        extraction succeeded.  The reconciliation is generic — it is
        driven by the block count, never by a page number, a file name
        or a document.
        """
        pages_map: dict[int, dict] = {}
        for page in existing.get("pages", []):
            pn = page.get("page_number")
            if _is_plain_int(pn):
                pages_map[pn] = page
        for page in incoming.get("pages", []):
            pn = page.get("page_number")
            if _is_plain_int(pn):
                pages_map[pn] = page
        merged = sorted(pages_map.values(), key=lambda p: p.get("page_number", 0))
        result = dict(existing)
        result["pages"] = merged
        return result

    @staticmethod
    def _blocks_by_page(payload: dict) -> dict[int, list[str]]:
        """Map ``page_number -> block_ids`` from the payload's block array.

        The block array is the physical truth: a block that exists on
        disk belongs to exactly one page, and its own ``page_number``
        says which.
        """
        out: dict[int, list[str]] = {}
        for block in payload.get("blocks", []) or []:
            bid = block.get("block_id")
            pn = block.get("page_number")
            if isinstance(bid, str) and _is_plain_int(pn):
                out.setdefault(pn, []).append(bid)
        return out

    def _upsert_blocks(self, existing: dict, incoming: dict) -> dict:
        """Merge incoming blocks into existing, deduplicating by block_id."""
        block_map: dict[str, dict] = {}
        for block in existing.get("blocks", []):
            bid = block.get("block_id")
            if isinstance(bid, str):
                block_map[bid] = block
        for block in incoming.get("blocks", []):
            bid = block.get("block_id")
            if isinstance(bid, str):
                block_map[bid] = block
        merged = sorted(
            block_map.values(),
            key=lambda b: (b.get("page_number", 0), b.get("block_id", "")),
        )
        result = dict(existing)
        result["blocks"] = merged
        return result

    def _upsert_review_queue(self, existing: list, incoming: list) -> list:
        """Merge review_queue entries, keeping all unique entries."""
        seen = set()
        merged = list(existing)
        for entry in incoming:
            key = entry.get("block_id") or entry.get("page_id") or str(entry)
            if key not in seen:
                seen.add(key)
                merged.append(entry)
        return merged

    def _atomic_write(self, path: Path, data: bytes) -> None:
        """Write via staging + replace for atomicity (cross-platform)."""
        staging = path.parent / (".staging-" + path.name + "-" + uuid4().hex)
        staging.write_bytes(data)
        staging.replace(path)

    # ------------------------------------------------------------------
    # save() — ONE source = ONE directory, page upsert
    # ------------------------------------------------------------------

    def save(
        self,
        payload: dict,
        source: Path,
        source_hash: str,
        fingerprint: str,
        pages_from: int | None = None,
        pages_to: int | None = None,
    ) -> Path:
        _validate_source_hash(source_hash)
        _validate_fingerprint(fingerprint)
        source = Path(source)
        if not source.is_file():
            raise CanonicalIntegrityError("Source file is missing")
        if _sha256_file(source) != source_hash:
            raise CanonicalIntegrityError(
                "Source file SHA-256 changed before canonical save"
            )
        _validate_payload(payload, source_hash, set())

        one_dir = self._one_dir(source_hash)
        one_dir.mkdir(parents=True, exist_ok=True)

        # Atomic upsert of canonical.json
        one_json = self._one_path(source_hash)
        if one_json.is_file():
            try:
                existing = _strict_json_loads(
                    one_json.read_text(encoding="utf-8", errors="strict")
                )
                merged = dict(existing)
                merged["book"] = payload["book"]
                merged = self._upsert_pages(merged, payload)
                merged = self._upsert_blocks(merged, payload)
                # The page records are reconciled with the merged block
                # array *after* the blocks are in place, because the
                # blocks are the physical truth a page record has to
                # agree with.  Reconciling earlier would compare the
                # page records against the *old* block array and miss
                # the blocks the new run just contributed.
                merged["pages"] = _reconcile_page_records(
                    merged.get("pages", []),
                    self._blocks_by_page(merged),
                )
                merged["review_queue"] = self._upsert_review_queue(
                    merged.get("review_queue", []), payload.get("review_queue", [])
                )
                merged["updated_at"] = datetime.now(timezone.utc).isoformat()
                merged["processing_history"] = existing.get("processing_history", []) + [
                    {
                        "fingerprint": fingerprint,
                        "pages_from": pages_from,
                        "pages_to": pages_to,
                        "processed_at": datetime.now(timezone.utc).isoformat(),
                    }
                ]
            except Exception as exc:
                raise CanonicalIntegrityError(
                    f"Failed to merge existing canonical.json: {exc}"
                ) from exc
        else:
            merged = dict(payload)
            merged["updated_at"] = datetime.now(timezone.utc).isoformat()
            merged["processing_history"] = [
                {
                    "fingerprint": fingerprint,
                    "pages_from": pages_from,
                    "pages_to": pages_to,
                    "processed_at": datetime.now(timezone.utc).isoformat(),
                }
            ]

        # The *merged* payload is validated, not only the incoming one.
        # A merge can produce a payload that the incoming payload never
        # was: the page records come from one run, the block array from
        # several.  Validating only the incoming payload let a
        # self-contradicting canonical reach the disk, and the
        # contradiction then surfaced much later — as a failed ingest
        # of a *different* file that happened to share the source.
        _validate_merged_payload(merged, source_hash)

        # The summary of the merged payload describes the run that
        # wrote the canonical first, not the content that is on disk
        # now.  Recompute it from the merged content, so the counters
        # and the verdict cannot contradict the page records.
        _recompute_merged_summary(merged, payload)

        self._atomic_write(one_json, _json_bytes(merged))

        # Synchronize sources/original.pdf with current source content.
        # - NEVER rely on file existence alone — existence does not prove identity.
        # - If the copy is missing → initial copy.
        # - If present and SHA-256 matches source → skip (idempotent).
        # - If present and SHA-256 differs → atomic replace and verify hash
        #   after write; raise CanonicalIntegrityError on any failure so the
        #   job cannot silently report SUCCESS with a corrupted source copy.
        src_copy = self._source_copy_path(source_hash, source.suffix)
        src_copy.parent.mkdir(parents=True, exist_ok=True)
        needs_write = True
        if src_copy.is_file():
            try:
                existing_sha = _sha256_file(src_copy)
            except OSError as exc:
                raise CanonicalIntegrityError(
                    f"Cannot read existing source copy for hash check: {exc}"
                ) from exc
            if existing_sha == source_hash:
                needs_write = False
        if needs_write:
            source_bytes = source.read_bytes()
            try:
                self._atomic_write(src_copy, source_bytes)
            except OSError as exc:
                # The staging path may exist; clean it up so we never leak a torn file.
                try:
                    src_copy.unlink()
                except OSError:
                    pass
                raise CanonicalIntegrityError(
                    f"Atomic write of source copy failed: {exc}"
                ) from exc
            try:
                verify_sha = _sha256_file(src_copy)
            except OSError as exc:
                # Remove the partially-written file so we never leave a torn copy.
                try:
                    src_copy.unlink()
                except OSError:
                    pass
                raise CanonicalIntegrityError(
                    f"Cannot verify source copy after write: {exc}"
                ) from exc
            if verify_sha != source_hash:
                try:
                    src_copy.unlink()
                except OSError:
                    pass
                raise CanonicalIntegrityError(
                    f"Source copy SHA-256 mismatch after write: "
                    f"expected {source_hash}, got {verify_sha}"
                )

        # Write/update manifest.json (summary metadata)
        manifest = {
            "version": 1,
            "canonical_format": "one-per-source",
            "source_sha256": source_hash,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "canonical_json": self._ONE_FILE,
            "source_copy": src_copy.relative_to(one_dir).as_posix(),
        }
        self._atomic_write(self._manifest_path(source_hash), _json_bytes(manifest))

        return one_dir

    # ------------------------------------------------------------------
    # load() — supports BOTH new ONE directory AND legacy run directory
    # ------------------------------------------------------------------

    def load(self, directory: Path) -> dict:
        directory = Path(directory)
        # New ONE canonical: canonical.json is directly in the source directory
        one_json = directory / self._ONE_FILE
        if one_json.is_file():
            return _strict_json_loads(
                one_json.read_text(encoding="utf-8", errors="strict")
            )
        # Legacy run directory: <source>/<fingerprint>/<run>/
        return self._load_legacy(directory)

    def _load_legacy(self, directory: Path) -> dict:
        """Load from legacy <run> directory structure."""
        manifest = self._read_manifest(directory)
        self._validate_manifest(directory, manifest)

        payload: dict[str, object] = {}
        for key, name in _PAYLOAD_FILES.items():
            path = directory / name
            try:
                text = path.read_text(encoding="utf-8", errors="strict")
            except (OSError, UnicodeError) as exc:
                raise CanonicalIntegrityError(
                    f"Cannot read canonical file: {name}"
                ) from exc
            if name.endswith(".jsonl"):
                rows = []
                for line in text.splitlines():
                    if line.strip():
                        rows.append(_strict_json_loads(line))
                payload[key] = rows
            else:
                payload[key] = _strict_json_loads(text)

        asset_paths = {
            name
            for name in manifest["files"]
            if name not in _PAYLOAD_FILES.values() and not name.startswith("sources/")
        }
        _validate_payload(payload, manifest["source_sha256"], asset_paths)
        return payload

    # ------------------------------------------------------------------
    # Manifest helpers (shared legacy + new)
    # ------------------------------------------------------------------

    def _read_manifest(self, directory: Path) -> dict:
        path = Path(directory) / "manifest.json"
        try:
            text = path.read_text(encoding="utf-8", errors="strict")
        except (OSError, UnicodeError) as exc:
            raise CanonicalIntegrityError(
                "Missing or unreadable manifest.json"
            ) from exc
        return _strict_json_loads(text)

    def _validate_manifest(self, directory: Path, manifest: dict) -> None:
        if manifest.get("version") != 1:
            raise CanonicalIntegrityError("Unsupported canonical manifest version")
        source_hash = manifest.get("source_sha256")
        fingerprint = manifest.get("fingerprint")
        _validate_source_hash(source_hash)
        _validate_fingerprint(fingerprint)
        if (
            directory.parent.name != _fingerprint_dir_name(fingerprint)
            or directory.parent.parent.name != _source_dir_name(source_hash)
        ):
            raise CanonicalIntegrityError(
                "Manifest identity does not match canonical path"
            )
        if not _RUN_ID.fullmatch(directory.name):
            raise CanonicalIntegrityError("Invalid canonical run directory")
        if manifest.get("payload") != _PAYLOAD_FILES:
            raise CanonicalIntegrityError("Canonical payload map was altered")

        source = manifest.get("source")
        if not isinstance(source, dict) or set(source) != {"path", "sha256"}:
            raise CanonicalIntegrityError("Invalid source manifest entry")
        source_path = _validate_relative_path(source["path"], allow_source=True)
        if (
            not source_path.startswith("sources/original")
            or source.get("sha256") != source_hash
        ):
            raise CanonicalIntegrityError("Invalid source identity in manifest")

        files = manifest.get("files")
        if not isinstance(files, dict) or not files:
            raise CanonicalIntegrityError("Manifest files map is missing")
        folded = set()
        for name, info in files.items():
            _validate_file_manifest_entry(name, info)
            folded_name = name.casefold()
            if folded_name in folded:
                raise CanonicalIntegrityError(
                    "Manifest contains a case-insensitive path collision"
                )
            folded.add(folded_name)
        required = set(_PAYLOAD_FILES.values()) | {source_path}
        if not required.issubset(files):
            raise CanonicalIntegrityError("Manifest is missing required canonical files")

        actual = {
            file.relative_to(directory).as_posix()
            for file in directory.rglob("*")
            if file.is_file() and file.name != "manifest.json"
        }
        if actual != set(files):
            raise CanonicalIntegrityError(
                "Canonical directory contains missing or undeclared files"
            )
        for name, info in files.items():
            data = (directory / name).read_bytes()
            if len(data) != info["size"] or _sha256_bytes(data) != info["sha256"]:
                raise CanonicalIntegrityError(f"Canonical checksum mismatch: {name}")
        if files[source_path]["sha256"] != source_hash:
            raise CanonicalIntegrityError("Archived source checksum mismatch")
