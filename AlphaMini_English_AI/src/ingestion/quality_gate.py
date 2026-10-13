"""Quality Gate — Phase 8 of the 20-stage pipeline.

Enforces that only COMPLETE datasets may proceed to NLP.
PARTIAL datasets are blocked; they must be retried until all pages
are processed and status becomes COMPLETE.

Responsibilities:
  - Check DatasetState status before NLP.
  - Raise QualityGateBlocked if PARTIAL.
  - Return QualityGatePass if COMPLETE.
  - Provide missing_pages list for retry.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from .dataset_state import DatasetStatus, load_state

log = logging.getLogger(__name__)


# --------------------------------------------------------------------
# Exceptions
# --------------------------------------------------------------------


class QualityGateError(Exception):
    """Base exception for quality gate failures."""

    pass


class QualityGateBlocked(QualityGateError):
    """Raised when a PARTIAL dataset is blocked from NLP.

    Attributes:
        dataset_id: The blocked dataset ID.
        missing_pages: Pages that still need processing.
        processed_pages: Pages already processed.
        failed_pages: Pages that failed in canonical (status=FAILED).
        total_pages: Total pages in the source PDF.
    """

    def __init__(
        self,
        dataset_id: str,
        missing_pages: list[int],
        processed_pages: list[int],
        total_pages: int,
        failed_pages: list[int] | None = None,
    ):
        self.dataset_id = dataset_id
        self.missing_pages = missing_pages
        self.processed_pages = processed_pages
        self.failed_pages = list(failed_pages or [])
        self.total_pages = total_pages
        pct = (
            f"{len(processed_pages) / total_pages * 100:.1f}%"
            if total_pages > 0
            else "0%"
        )
        failed_part = (
            f" Failed: {self.failed_pages}." if self.failed_pages else ""
        )
        msg = (
            f"QualityGate BLOCKED: dataset '{dataset_id}' is PARTIAL. "
            f"Processed {len(processed_pages)}/{total_pages} pages ({pct})."
            f"{failed_part} "
            f"Missing: {missing_pages}"
        )
        super().__init__(msg)


class QualityGateNoState(QualityGateError):
    """Raised when no DatasetState is found for the dataset."""

    def __init__(self, dataset_id: str):
        self.dataset_id = dataset_id
        super().__init__(f"QualityGate: no DatasetState found for '{dataset_id}'")


# --------------------------------------------------------------------
# Result dataclass
# --------------------------------------------------------------------


@dataclass
class QualityGateResult:
    """Result of a quality gate check."""

    dataset_id: str
    status: DatasetStatus
    can_proceed: bool
    processed_pages: list[int]
    missing_pages: list[int]
    total_pages: int
    message: str


# --------------------------------------------------------------------
# Quality Gate check
# --------------------------------------------------------------------


def check_quality_gate(
    dataset_id: str,
    datasets_root: Path,
) -> QualityGateResult:
    """Check if a dataset can proceed to NLP.

    Only COMPLETE datasets pass. PARTIAL datasets are blocked.

    Returns:
        QualityGateResult with can_proceed=True if allowed.

    Raises:
        QualityGateBlocked: if dataset is PARTIAL (blocked, not an error).
        QualityGateNoState: if no state file found.

    Usage:
        result = check_quality_gate("Tieng-anh-1-...", Path("data/datasets"))
        if result.can_proceed:
            nlp_service.process(result.dataset_id)
    """
    state = load_state(dataset_id, datasets_root)
    if state is None:
        raise QualityGateNoState(dataset_id)

    missing = state.missing_pages()
    processed = sorted(state.processed_pages)

    result = QualityGateResult(
        dataset_id=dataset_id,
        status=state.status,
        can_proceed=state.status.can_feed_nlp(),
        processed_pages=processed,
        missing_pages=missing,
        total_pages=state.total_pages,
        message="",
    )

    if state.status == DatasetStatus.COMPLETE:
        result.message = (
            f"QualityGate PASS: dataset '{dataset_id}' is COMPLETE. "
            f"All {state.total_pages} pages processed."
        )
        log.info(result.message)
        return result

    elif state.status == DatasetStatus.EMPTY:
        result.message = (
            f"QualityGate BLOCKED: dataset '{dataset_id}' has no processed pages."
        )
        log.warning(result.message)
        raise QualityGateBlocked(
            dataset_id=dataset_id,
            missing_pages=list(range(1, state.total_pages + 1)),
            processed_pages=[],
            failed_pages=sorted(state.failed_pages),
            total_pages=state.total_pages,
        )

    else:  # PARTIAL or FAILED
        result.message = (
            f"QualityGate BLOCKED: dataset '{dataset_id}' is {state.status.value}. "
            f"Failed pages: {sorted(state.failed_pages)}. "
            f"Missing pages: {missing}"
        )
        log.warning(result.message)
        raise QualityGateBlocked(
            dataset_id=dataset_id,
            missing_pages=missing,
            processed_pages=processed,
            failed_pages=sorted(state.failed_pages),
            total_pages=state.total_pages,
        )


def get_missing_pages(dataset_id: str, datasets_root: Path) -> list[int]:
    """Return missing pages for a dataset (convenience)."""
    state = load_state(dataset_id, datasets_root)
    if state is None:
        return []
    return state.missing_pages()


def can_feed_nlp(dataset_id: str, datasets_root: Path) -> bool:
    """Return True if the dataset status is COMPLETE."""
    state = load_state(dataset_id, datasets_root)
    if state is None:
        return False
    return state.status.can_feed_nlp()


__all__ = [
    "QualityGateError",
    "QualityGateBlocked",
    "QualityGateNoState",
    "QualityGateResult",
    "check_quality_gate",
    "get_missing_pages",
    "can_feed_nlp",
]
