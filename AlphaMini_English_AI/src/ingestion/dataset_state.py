"""Dataset State Manager — Phase 7 of the 20-stage pipeline.

Tracks processed pages, missing pages, and status for each dataset.

Responsibilities:
  - Load/save dataset state as JSON.
  - Merge new page processing runs into existing state (no duplication).
  - Determine COMPLETE vs PARTIAL status.
  - Provide missing_pages for retry/incremental runs.

ONE PDF = ONE DATASET.
Page range is a ProcessingRequest parameter; dataset identity is SHA-256.
"""
from __future__ import annotations

__version__ = "1.2.0"

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path

log = logging.getLogger(__name__)


# --------------------------------------------------------------------
# Enums
# --------------------------------------------------------------------


class DatasetStatus(str, Enum):
    PARTIAL = "PARTIAL"   # Some pages processed, not all
    COMPLETE = "COMPLETE" # All expected pages processed
    EMPTY = "EMPTY"       # No pages successfully processed yet
    FAILED = "FAILED"     # Processing failed

    def can_feed_nlp(self) -> bool:
        return self == DatasetStatus.COMPLETE


# --------------------------------------------------------------------
# Dataclasses
# --------------------------------------------------------------------


@dataclass
class DatasetState:
    """Runtime state for a dataset.

    Stored in data/datasets/<dataset_id>/.dataset_state.json
    Separate from dataset.json (content) and metadata.json (provenance).
    """

    dataset_id: str  # human-readable ID
    source_sha256: str  # stable source identity
    source_filename: str  # original PDF filename
    total_pages: int  # total pages in source PDF
    processed_pages: set[int] = field(default_factory=set)  # 1-based
    failed_pages: set[int] = field(default_factory=set)     # 1-based

    status: DatasetStatus = DatasetStatus.EMPTY
    pipeline_version: str = "1.0"

    created_at: str = field(default_factory=lambda: _now())
    updated_at: str = field(default_factory=lambda: _now())
    last_processed_at: str | None = None

    # Processing history (for audit/debugging)
    runs: list["ProcessingRun"] = field(default_factory=list)

    def missing_pages(self) -> list[int]:
        """Pages not yet in either processed or failed set.

        Returns pages in the source range that have not been materialised
        successfully (processed) and have not been confirmed as failed
        in canonical. Used by retry / incremental-merge code paths to
        decide which pages still need work.
        """
        all_pages = set(range(1, self.total_pages + 1))
        return sorted(all_pages - self.processed_pages - self.failed_pages)

    def mark_pages_processed(self, pages: list[int]) -> None:
        """Record that these 1-based pages were successfully processed.

        Pages that previously appeared in ``failed_pages`` are dropped
        from there — a successful re-process supersedes a prior failure.
        """
        page_set = set(pages)
        self.processed_pages.update(page_set)
        self.failed_pages -= page_set
        self._recalculate_status()
        self.last_processed_at = _now()
        self.updated_at = _now()

    def mark_pages_failed(self, pages: list[int]) -> None:
        """Record that these 1-based pages failed in this run.

        Note: a page that was previously in ``processed_pages`` is
        REMOVED from there. The latest observable outcome wins; a
        regression on a previously-good page is a real state change
        that downstream consumers must observe. Callers that want to
        preserve the old success should not call this method for that
        page.
        """
        page_set = set(pages)
        self.failed_pages.update(page_set)
        self.processed_pages -= page_set
        self.updated_at = _now()
        # Status may shift to FAILED; recalc only when failed is non-empty.
        if page_set:
            self._recalculate_status()

    def apply_classification(
        self,
        *,
        processed: set[int],
        failed: set[int],
    ) -> None:
        """Apply a complete classification snapshot to this state.

        This is the single entry point that downstream modules (writer,
        ingest runner, repair tools) MUST use to mutate the page
        accounting. It guarantees:

        * ``processed`` and ``failed`` are disjoint after the call
          (asserted; classify_pages is the only producer).
        * Old ``processed`` membership is preserved for pages that are
          still processed in the new snapshot.
        * Old ``failed`` membership is preserved for pages that are
          still failed in the new snapshot.
        * Cross-membership is reconciled: a page now processed drops
          from ``failed``, and a page now failed drops from
          ``processed``.

        This replaces ad-hoc ``state.processed_pages.update(...)`` /
        ``state.failed_pages -= ...`` pairs that previously drifted out
        of sync (Bug 73).
        """
        if processed & failed:
            raise ValueError(
                f"apply_classification: processed and failed must be "
                f"disjoint, got overlap {sorted(processed & failed)}"
            )
        self.processed_pages = (self.processed_pages - failed) | processed
        self.failed_pages = (self.failed_pages - processed) | failed
        self.last_processed_at = _now()
        self.updated_at = _now()
        self._recalculate_status()

    def add_run(self, run: "ProcessingRun") -> None:
        self.runs.append(run)
        self.updated_at = _now()

    def _recalculate_status(self) -> None:
        """Decide ``status`` from page accounting.

        Rules (single source of truth, see Bug 73 fix):

        * ``FAILED``  — at least one page is in ``failed_pages`` and
          no page is still pending. Use this for the actionable signal
          that an operator must re-run or accept partial data.
        * ``EMPTY``   — both ``processed_pages`` and ``failed_pages``
          are empty (nothing has been attempted yet, or the dataset
          was reset).
        * ``COMPLETE`` — every source page is in ``processed_pages``
          AND ``failed_pages`` is empty. The dataset is ready for NLP.
        * ``PARTIAL`` — at least one page is processed and at least one
          page is still missing (not processed, not failed).
        """
        all_pages = set(range(1, self.total_pages + 1))
        if not self.processed_pages and not self.failed_pages:
            self.status = DatasetStatus.EMPTY
        elif self.processed_pages == all_pages and not self.failed_pages:
            self.status = DatasetStatus.COMPLETE
        elif self.failed_pages and not (all_pages - self.processed_pages - self.failed_pages):
            # Every source page has been attempted and at least one
            # failed; no more pages to process.
            self.status = DatasetStatus.FAILED
        else:
            self.status = DatasetStatus.PARTIAL

    def to_dict(self) -> dict:
        return {
            "dataset_id": self.dataset_id,
            "source_sha256": self.source_sha256,
            "source_filename": self.source_filename,
            "total_pages": self.total_pages,
            "processed_pages": sorted(self.processed_pages),
            "failed_pages": sorted(self.failed_pages),
            "missing_pages": self.missing_pages(),
            "status": self.status.value,
            "pipeline_version": self.pipeline_version,
            "can_feed_nlp": self.status.can_feed_nlp(),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "last_processed_at": self.last_processed_at,
            "runs": [r.to_dict() for r in self.runs],
        }

    @classmethod
    def from_dict(cls, d: dict) -> DatasetState:
        runs = [ProcessingRun.from_dict(r) for r in d.get("runs", [])]
        state = cls(
            dataset_id=d["dataset_id"],
            source_sha256=d["source_sha256"],
            source_filename=d["source_filename"],
            total_pages=d["total_pages"],
            processed_pages=set(d.get("processed_pages", [])),
            failed_pages=set(d.get("failed_pages", [])),
            status=DatasetStatus(d.get("status", "PARTIAL")),
            pipeline_version=d.get("pipeline_version", "1.0"),
            created_at=d.get("created_at", _now()),
            updated_at=d.get("updated_at", _now()),
            last_processed_at=d.get("last_processed_at"),
            runs=runs,
        )
        return state


@dataclass
class ProcessingRun:
    """A single processing run (one CLI invocation or one batch)."""

    run_id: str  # unique per run (timestamp-based)
    requested_pages: list[int] | None = None  # None = all pages
    processed_pages: list[int] = field(default_factory=list)
    failed_pages: list[int] = field(default_factory=list)
    # Pages that the caller reported as FAILED although the Dataset
    # already held real blocks for them.  The physical truth wins, so
    # they are counted as processed — and listed here so the recovery
    # stays auditable instead of being invisible.
    recovered_pages: list[int] = field(default_factory=list)
    started_at: str = field(default_factory=lambda: _now())
    completed_at: str | None = None
    status: str = "RUNNING"  # RUNNING | SUCCESS | FAILED

    def to_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "requested_pages": self.requested_pages,
            "processed_pages": self.processed_pages,
            "failed_pages": self.failed_pages,
            "recovered_pages": self.recovered_pages,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "status": self.status,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "ProcessingRun":
        return cls(
            run_id=d["run_id"],
            requested_pages=d.get("requested_pages"),
            processed_pages=d.get("processed_pages", []),
            failed_pages=d.get("failed_pages", []),
            recovered_pages=d.get("recovered_pages", []),
            started_at=d.get("started_at", _now()),
            completed_at=d.get("completed_at"),
            status=d.get("status", "SUCCESS"),
        )


# --------------------------------------------------------------------
# Single source of truth: page classification
# --------------------------------------------------------------------

# Recognised canonical page statuses. Only SUCCESS / FAILED are
# observable outcomes for the dataset state machine; anything else
# (e.g. partial, skipped) is treated as "not yet classified" and
# therefore falls into missing_pages.
PAGE_STATUS_SUCCESS = "SUCCESS"
PAGE_STATUS_FAILED = "FAILED"

_CLASSIFIED_STATUSES = frozenset({PAGE_STATUS_SUCCESS, PAGE_STATUS_FAILED})


def classify_pages(
    canonical_pages: list[dict],
    total_pages: int,
) -> tuple[set[int], set[int], set[int]]:
    """Classify canonical pages into (processed, failed, missing).

    This is the SINGLE SOURCE OF TRUTH for which pages are accounted
    for in a dataset. Every module that mutates ``DatasetState`` page
    accounting (dataset_writer._sync_state, ingest_runner, repair
    tools) MUST route through this function. Ad-hoc classification
    duplicated across modules is what caused Bug 73 (page 73 status=
    FAILED being silently added to processed_pages).

    Rules:

    * A page is **processed** iff its canonical record has
      ``status == "SUCCESS"`` (regardless of block count — a page can
      legitimately have zero English blocks but still be a successful
      scan with no English content).
    * A page is **failed** iff its canonical record has
      ``status == "FAILED"``.
    * A page is **missing** iff it is in the source range
      ``[1..total_pages]`` but appears in neither set.

    Invariants enforced / relied upon:

    * ``processed | failed | missing == {1..total_pages}``
    * ``processed & failed == set()``
    * ``processed & missing == set()``
    * ``failed & missing == set()``

    Pages in ``canonical_pages`` whose ``status`` is not in
    ``_CLASSIFIED_STATUSES`` are ignored (treated as not-yet-
    classified, which puts them in missing). This is defensive
    against new statuses that may be added upstream; the operator
    sees a missing page and can investigate, rather than silent
    corruption.
    """
    if total_pages < 0:
        raise ValueError(f"total_pages must be >= 0, got {total_pages}")
    processed: set[int] = set()
    failed: set[int] = set()
    for p in canonical_pages:
        page_num = p.get("page_number")
        if not isinstance(page_num, int):
            # Skip malformed records — they should never happen but
            # we never want to crash the state machine.
            continue
        if page_num < 1 or page_num > total_pages:
            # Out-of-range page numbers are a contract violation by
            # the canonical store; ignore rather than corrupt state.
            continue
        status = p.get("status")
        if status == PAGE_STATUS_SUCCESS:
            processed.add(page_num)
        elif status == PAGE_STATUS_FAILED:
            failed.add(page_num)
        # Any other status → not classified, ends up in missing
    all_pages = set(range(1, total_pages + 1))
    missing = all_pages - processed - failed
    # Defensive assertion — the loops above guarantee this, but make
    # the contract explicit so callers/tests can rely on it.
    assert processed.isdisjoint(failed), "classify_pages invariant violated"
    assert processed.isdisjoint(missing), "classify_pages invariant violated"
    assert failed.isdisjoint(missing), "classify_pages invariant violated"
    return processed, failed, missing


# --------------------------------------------------------------------
# Helper
# --------------------------------------------------------------------

def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --------------------------------------------------------------------
# State file I/O
# --------------------------------------------------------------------

def get_state_path(dataset_id: str, datasets_root: Path) -> Path:
    return datasets_root / dataset_id / ".dataset_state.json"


def load_state(dataset_id: str, datasets_root: Path) -> DatasetState | None:
    """Load existing state, or None if not found."""
    p = get_state_path(dataset_id, datasets_root)
    if not p.exists():
        return None
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return DatasetState.from_dict(d)
    except (json.JSONDecodeError, KeyError, ValueError) as exc:
        log.warning("Corrupt state file %s: %s — ignoring", p, exc)
        return None


def save_state(state: DatasetState, datasets_root: Path) -> None:
    """Save state to .dataset_state.json inside the dataset folder."""
    p = get_state_path(state.dataset_id, datasets_root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        json.dumps(state.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def init_state(
    source_identity,  # SourceIdentity
    datasets_root: Path,
    requested_pages: list[int] | None = None,
) -> DatasetState:
    """Create a new DatasetState for a source.

    If a state file already exists, load and return it (idempotent).
    """
    dataset_id = source_identity.dataset_id
    existing = load_state(dataset_id, datasets_root)
    if existing is not None:
        return existing

    total = source_identity.total_pages
    if requested_pages is not None:
        pages_to_process = requested_pages
    else:
        pages_to_process = list(range(1, total + 1))

    run = ProcessingRun(
        run_id=f"run-{_now()}",
        requested_pages=requested_pages,
        processed_pages=[],
        failed_pages=[],
        started_at=_now(),
        completed_at=None,
        status="RUNNING",
    )

    state = DatasetState(
        dataset_id=dataset_id,
        source_sha256=source_identity.source_sha256,
        source_filename=source_identity.source_filename,
        total_pages=total,
        processed_pages=set(),
        failed_pages=set(),
        status=DatasetStatus.EMPTY,
        runs=[run],
    )

    save_state(state, datasets_root)
    log.info(
        "Initialized DatasetState: %s (total_pages=%d, requested=%s)",
        dataset_id,
        total,
        "all" if requested_pages is None else str(len(pages_to_process)),
    )
    return state


def merge_run(
    state: DatasetState,
    run: ProcessingRun,
    datasets_root: Path,
) -> DatasetState:
    """Merge a completed processing run into the dataset state.

    - Accumulate processed_pages (set union, no duplicates).
    - Recalculate status.
    - Update run with completed timestamp.
    """
    run.completed_at = _now()
    run.status = "SUCCESS" if not run.failed_pages else "FAILED"

    # Merge page results
    if run.processed_pages:
        state.mark_pages_processed(run.processed_pages)
    if run.failed_pages:
        state.mark_pages_failed(run.failed_pages)

    # Finalize run in history
    # Find the running run and replace, or append
    state.runs = [r for r in state.runs if r.run_id != run.run_id]
    state.add_run(run)

    save_state(state, datasets_root)
    log.info(
        "Merged run into %s: processed=%d, failed=%d, status=%s",
        state.dataset_id,
        len(run.processed_pages),
        len(run.failed_pages),
        state.status.value,
    )
    return state


def is_dataset_complete(dataset_id: str, datasets_root: Path) -> bool:
    """Return True if dataset status is COMPLETE."""
    state = load_state(dataset_id, datasets_root)
    return state is not None and state.status == DatasetStatus.COMPLETE


def update_state(
    state: DatasetState,
    processed_pages: list[int],
    total_pages: int,
    run_timestamp: float | None,
    pipeline_version: str,
) -> DatasetState:
    """Update a loaded state with results from a completed run.

    Args:
        state: existing DatasetState (may be None for first run).
        processed_pages: pages successfully processed this run.
        total_pages: total pages in source (used if state was None).
        run_timestamp: mtime of canonical file, or None.
        pipeline_version: pipeline version string.

    Returns:
        Updated DatasetState with a new ProcessingRun appended.
    """
    from datetime import datetime, timezone
    ts = datetime.fromtimestamp(run_timestamp, tz=timezone.utc).isoformat(
        timespec="seconds"
    ) if run_timestamp else _now()

    run = ProcessingRun(
        run_id=f"run-{_now()}",
        requested_pages=processed_pages,
        processed_pages=processed_pages,
        failed_pages=[],
        started_at=ts,
        completed_at=_now(),
        status="SUCCESS",
    )

    if state is None:
        # First ever run — create fresh state
        state = DatasetState(
            dataset_id="<unknown>",  # caller should set from source_identity
            source_sha256="<unknown>",
            source_filename="<unknown>",
            total_pages=total_pages,
            processed_pages=set(),
            failed_pages=set(),
            status=DatasetStatus.EMPTY,
            runs=[],
        )

    state.mark_pages_processed(processed_pages)
    state.add_run(run)
    return state


# Ingest-cmd compatible: load by SHA, save with SHA-based path
def load_state_sha(datasets_root: Path, source_sha256: str) -> DatasetState | None:
    """Load existing state, by source_sha256.

    The lookup goes through the authoritative Dataset resolver, so it
    only ever returns the state of the *canonical* Dataset directory.
    The previous implementation scanned every subdirectory and
    returned whichever one the filesystem listed first — the order of
    ``Path.iterdir()`` is undefined, and a manual backup that records
    the same SHA-256 was therefore picked up at random.

    Returns None if not found.
    """
    from .dataset_identity import resolve_dataset

    resolved = resolve_dataset(source_sha256, datasets_root)
    if not resolved.exists:
        return None
    state_path = resolved.directory / ".dataset_state.json"
    if not state_path.is_file():
        return None
    try:
        d = json.loads(state_path.read_text(encoding="utf-8"))
        return DatasetState.from_dict(d)
    except (json.JSONDecodeError, KeyError, ValueError):
        return None


def save_state_sha(
    datasets_root: Path,
    source_sha256: str,
    state: DatasetState,
) -> None:
    """Save state — ingest-cmd variant (datasets_root, source_sha256, state)."""
    p = datasets_root / state.dataset_id / ".dataset_state.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        json.dumps(state.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


__all__ = [
    "DatasetStatus",
    "DatasetState",
    "ProcessingRun",
    "get_state_path",
    "load_state",
    "save_state",
    "load_state_sha",
    "save_state_sha",
    "update_state",
    "init_state",
    "merge_run",
    "is_dataset_complete",
]
