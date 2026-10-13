"""Tests for Bug 73 — processed_pages / failed_pages classification.

These tests exercise the single source of truth for page accounting:
``src.ingestion.dataset_state.classify_pages`` +
``DatasetState.apply_classification``. Each case uses generic fixtures
(no hard-coded page 73) to prove the rule works for any PDF / page
range.

Case mapping (user spec):
  A. SUCCESS page with content        → only in processed_pages
  B. FAILED page (blocks=0)            → in failed_pages, NOT in processed
  C. Page with no canonical record    → in missing_pages
  D. Mixed statuses                   → disjoint sets, correct union
  E. Re-process a FAILED page         → moves to processed, drops from failed
  F. Re-process a SUCCESS page that
     now fails                        → policy applies: failed wins
  G. Incremental merge of two ranges  → no duplicates, preserves history
  H. Quality gate counts              → totals match per-page records
  I. Page number convention           → 1-based throughout
"""
from __future__ import annotations

from dataclasses import dataclass

import pytest

from src.ingestion.dataset_state import (
    DatasetState,
    DatasetStatus,
    classify_pages,
)


# --------------------------------------------------------------------
# Fixtures
# --------------------------------------------------------------------


def _page(num: int, status: str = "SUCCESS", n_blocks: int = 1) -> dict:
    """Build a canonical-style page record.

    Use ``n_blocks=0`` to model a successful scan with no English
    content (e.g. an image-only page) — the spec explicitly says
    processed must NOT be defined as ``blocks > 0``.
    """
    return {
        "page_id": f"p-{num}",
        "page_number": num,
        "status": status,
        "blocks": [{"id": f"b-{num}-{i}", "text": f"text {i}"} for i in range(n_blocks)],
    }


def _state(total: int) -> DatasetState:
    """Build a fresh DatasetState with no runs."""
    return DatasetState(
        dataset_id="ds-test",
        source_sha256="sha-test",
        source_filename="test.pdf",
        total_pages=total,
        processed_pages=set(),
        failed_pages=set(),
        status=DatasetStatus.EMPTY,
    )


# --------------------------------------------------------------------
# A. SUCCESS page with content → only in processed_pages
# --------------------------------------------------------------------


class TestCaseASuccessGoesToProcessed:
    def test_single_success_page(self) -> None:
        pages = [_page(1, "SUCCESS", n_blocks=5)]
        processed, failed, missing = classify_pages(pages, total_pages=3)
        assert processed == {1}
        assert failed == set()
        assert missing == {2, 3}

    def test_success_with_zero_blocks_still_processed(self) -> None:
        # Spec rule: a successful scan with 0 blocks (e.g. image-only
        # page) is still classified as processed.
        pages = [_page(2, "SUCCESS", n_blocks=0)]
        processed, failed, _ = classify_pages(pages, total_pages=2)
        assert processed == {2}, "n_blocks=0 must NOT exclude a SUCCESS page"
        assert failed == set()


# --------------------------------------------------------------------
# B. FAILED page (blocks=0) → in failed_pages, NOT in processed
# --------------------------------------------------------------------


class TestCaseBFailedGoesToFailed:
    def test_failed_page_classified(self) -> None:
        pages = [_page(7, "FAILED", n_blocks=0)]
        processed, failed, missing = classify_pages(pages, total_pages=10)
        assert failed == {7}
        assert processed == set()
        assert 7 not in missing, "FAILED page must not be in missing"

    def test_failed_page_not_silently_processed(self) -> None:
        # This is the Bug 73 invariant: a FAILED page in canonical
        # must NEVER end up in processed_pages, regardless of what
        # the calling code did before the fix.
        state = _state(total=5)
        state.apply_classification(
            processed=set(),
            failed={3},
        )
        assert 3 not in state.processed_pages
        assert 3 in state.failed_pages


# --------------------------------------------------------------------
# C. Page with no canonical record → in missing_pages
# --------------------------------------------------------------------


class TestCaseCMissingGoesToMissing:
    def test_page_not_in_canonical_is_missing(self) -> None:
        # Only page 4 is canonical; pages 1, 2, 3, 5 are missing.
        pages = [_page(4, "SUCCESS")]
        processed, failed, missing = classify_pages(pages, total_pages=5)
        assert processed == {4}
        assert failed == set()
        assert missing == {1, 2, 3, 5}

    def test_empty_canonical_all_missing(self) -> None:
        processed, failed, missing = classify_pages([], total_pages=10)
        assert processed == set()
        assert failed == set()
        assert missing == set(range(1, 11))


# --------------------------------------------------------------------
# D. Mixed statuses → disjoint sets, correct union
# --------------------------------------------------------------------


class TestCaseDMixedStatuses:
    def test_disjoint_sets_and_complete_union(self) -> None:
        pages = [
            _page(1, "SUCCESS"),
            _page(2, "FAILED", n_blocks=0),
            _page(3, "SUCCESS"),
            _page(5, "FAILED", n_blocks=0),
            # page 4 deliberately absent → missing
        ]
        processed, failed, missing = classify_pages(pages, total_pages=5)
        # Disjoint
        assert processed & failed == set()
        assert processed & missing == set()
        assert failed & missing == set()
        # Complete union
        assert processed | failed | missing == set(range(1, 6))
        # Specific membership
        assert processed == {1, 3}
        assert failed == {2, 5}
        assert missing == {4}

    def test_unrecognised_status_treated_as_missing(self) -> None:
        # Defensive: a page with an unknown status (e.g. PENDING,
        # SKIPPED) is not classified and falls into missing so the
        # operator sees it.
        pages = [
            _page(1, "PENDING"),
            _page(2, "SUCCESS"),
            _page(3, "UNKNOWN"),
        ]
        processed, failed, missing = classify_pages(pages, total_pages=3)
        assert processed == {2}
        assert failed == set()
        assert missing == {1, 3}


# --------------------------------------------------------------------
# E. Re-process a FAILED page → moves to processed, drops from failed
# --------------------------------------------------------------------


class TestCaseEReprocessFailedPage:
    def test_reprocess_failed_to_success(self) -> None:
        state = _state(total=5)
        # First run: page 3 fails (4 pages still missing → PARTIAL)
        state.apply_classification(processed=set(), failed={3})
        assert state.failed_pages == {3}
        assert state.status == DatasetStatus.PARTIAL
        # Re-run: page 3 succeeds
        state.apply_classification(processed={3}, failed=set())
        assert 3 in state.processed_pages
        assert 3 not in state.failed_pages
        # Now FAILED should be empty.
        assert state.failed_pages == set()

    def test_partial_reprocess_preserves_other_state(self) -> None:
        state = _state(total=10)
        # Initial: pages 1, 2 success; page 3 failed
        state.apply_classification(processed={1, 2}, failed={3})
        # Re-run only page 3 successfully
        state.apply_classification(processed={3}, failed=set())
        assert state.processed_pages == {1, 2, 3}
        assert state.failed_pages == set()
        # Status should be PARTIAL (pages 4-10 still missing)
        assert state.status == DatasetStatus.PARTIAL


# --------------------------------------------------------------------
# F. Re-process a SUCCESS page that now fails
# --------------------------------------------------------------------


class TestCaseFReprocessSuccessToFail:
    def test_failed_wins_in_same_run(self) -> None:
        # Spec rule: the latest observable outcome wins. A regression
        # on a previously-good page is a real state change. Callers
        # that want to preserve the old success must NOT call
        # apply_classification with the page in failed.
        state = _state(total=5)
        state.apply_classification(processed={1, 2, 3}, failed=set())
        assert state.status == DatasetStatus.PARTIAL  # 4, 5 still missing
        # Re-run: page 2 now fails (e.g. PDF got corrupted)
        state.apply_classification(processed={1, 3}, failed={2})
        assert 2 not in state.processed_pages
        assert 2 in state.failed_pages
        # Old successes preserved
        assert 1 in state.processed_pages
        assert 3 in state.processed_pages

    def test_apply_classification_rejects_overlap(self) -> None:
        state = _state(total=5)
        with pytest.raises(ValueError, match="must be disjoint"):
            state.apply_classification(processed={1}, failed={1})

    def test_overlap_preserved_by_user_choice(self) -> None:
        # The spec says: "không ghi đè trạng thái thành công cũ bằng
        # một kết quả thất bại nếu chính sách reprocessing không yêu
        # cầu". The caller controls this by NOT passing the page in
        # failed. Verify that if the caller keeps the old success in
        # the classification snapshot, it is preserved.
        state = _state(total=5)
        state.apply_classification(processed={1, 2}, failed=set())
        # Policy: keep page 2 as processed even though the latest
        # run produced a different outcome. Caller passes page 2 as
        # processed (not failed) → preserved.
        state.apply_classification(processed={1, 2, 3}, failed=set())
        assert 2 in state.processed_pages
        assert state.failed_pages == set()


# --------------------------------------------------------------------
# G. Incremental merge of two page ranges
# --------------------------------------------------------------------


class TestCaseGIncrementalMerge:
    def test_merge_two_disjoint_ranges(self) -> None:
        state = _state(total=10)
        # First run: pages 1-3
        state.apply_classification(processed={1, 2, 3}, failed=set())
        # Second run: pages 7-9
        state.apply_classification(processed={7, 8, 9}, failed=set())
        assert state.processed_pages == {1, 2, 3, 7, 8, 9}
        # No duplicates, no spurious additions
        assert len(state.processed_pages) == 6
        assert state.missing_pages() == [4, 5, 6, 10]

    def test_merge_with_overlap_no_duplicates(self) -> None:
        state = _state(total=10)
        state.apply_classification(processed={1, 2, 3}, failed=set())
        # Overlap: 2 already in, 4 new
        state.apply_classification(processed={2, 3, 4}, failed=set())
        assert state.processed_pages == {1, 2, 3, 4}
        assert len(state.processed_pages) == 4

    def test_incremental_merge_with_failure_in_second_run(self) -> None:
        # First run: pages 1, 2 success.
        # Second run: page 3 success, page 4 fails.
        state = _state(total=6)
        state.apply_classification(processed={1, 2}, failed=set())
        state.apply_classification(processed={3}, failed={4})
        assert state.processed_pages == {1, 2, 3}
        assert state.failed_pages == {4}
        # Status: page 4 failed, page 5, 6 missing → PARTIAL
        # (PARTIAL because at least one missing page exists; FAILED
        # status only kicks in when no missing pages remain.)
        assert state.status == DatasetStatus.PARTIAL

    def test_all_attempted_with_failure_is_FAILED(self) -> None:
        # When every page has been attempted and at least one
        # failed, status is FAILED (not PARTIAL).
        state = _state(total=3)
        state.apply_classification(processed={1, 3}, failed={2})
        assert state.status == DatasetStatus.FAILED
        assert state.missing_pages() == []


# --------------------------------------------------------------------
# H. Quality gate counts
# --------------------------------------------------------------------


class TestCaseHQualityGateCounts:
    def test_processed_plus_failed_plus_missing_equals_total(self) -> None:
        pages = [
            _page(1, "SUCCESS"),
            _page(2, "SUCCESS"),
            _page(3, "FAILED", n_blocks=0),
            _page(4, "SUCCESS"),
        ]
        processed, failed, missing = classify_pages(pages, total_pages=5)
        total_counted = len(processed) + len(failed) + len(missing)
        assert total_counted == 5, "every source page must be in exactly one set"
        # Specific membership
        assert 1 in processed and 2 in processed and 4 in processed
        assert 3 in failed
        assert 5 in missing

    def test_no_page_in_two_sets(self) -> None:
        # Adversarial: make sure no page is double-counted.
        pages = (
            [_page(i, "SUCCESS") for i in range(1, 6)]
            + [_page(i, "FAILED", n_blocks=0) for i in range(6, 9)]
        )
        processed, failed, missing = classify_pages(pages, total_pages=10)
        all_three = processed | failed | missing
        # No duplicates within any set
        assert len(processed) == len(set(processed))
        assert len(failed) == len(set(failed))
        assert len(missing) == len(set(missing))
        # No overlap between sets
        assert processed.isdisjoint(failed)
        assert processed.isdisjoint(missing)
        assert failed.isdisjoint(missing)
        # Complete coverage
        assert all_three == set(range(1, 11))


# --------------------------------------------------------------------
# I. Page number convention
# --------------------------------------------------------------------


class TestCaseIPageNumberConvention:
    def test_pages_are_1_based(self) -> None:
        # Source has total_pages=5. Page 0 must not be valid; page 6
        # must be out of range. classify_pages silently drops
        # out-of-range records so the state machine never sees
        # nonsense numbers.
        pages = [
            {"page_number": 0, "status": "SUCCESS"},  # out of range (low)
            {"page_number": 6, "status": "SUCCESS"},  # out of range (high)
        ]
        processed, failed, missing = classify_pages(pages, total_pages=5)
        # Both are out of range → both ignored
        assert processed == set()
        assert failed == set()
        # All 5 source pages are missing (0 and 6 are NOT part of
        # the source range so they don't show up here).
        assert missing == {1, 2, 3, 4, 5}

    def test_malformed_page_numbers_skipped(self) -> None:
        # A non-int page_number must not crash the state machine.
        pages = [
            {"page_number": "1", "status": "SUCCESS"},  # str, not int
            {"page_number": None, "status": "FAILED"},
            {"page_number": 2, "status": "SUCCESS"},
        ]
        processed, failed, missing = classify_pages(pages, total_pages=3)
        # Only page 2 is well-formed + in-range.
        assert processed == {2}
        assert failed == set()
        assert missing == {1, 3}

    def test_state_missing_pages_is_1_based_sorted(self) -> None:
        state = _state(total=10)
        state.apply_classification(processed={1, 3, 5}, failed={2, 4})
        # Missing should be [6, 7, 8, 9, 10] — 1-based, sorted, no
        # collision with processed or failed.
        missing = state.missing_pages()
        assert missing == [6, 7, 8, 9, 10]
        # And it must be a list[int], not a set.
        assert isinstance(missing, list)
        assert all(isinstance(x, int) for x in missing)

    def test_classify_pages_rejects_negative_total(self) -> None:
        with pytest.raises(ValueError, match="total_pages"):
            classify_pages([], total_pages=-1)
