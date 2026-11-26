"""Regression: ``metadata.json`` must report the truth about the pages.

The defect this locks down: the page accounting lived only in the
hidden ``.dataset_state.json``, so a consumer that reads
``metadata.json`` (the UI, the CLI, the dataset list) could not learn
which pages were still missing or which had failed.  The status field
alone did not help: it said ``PARTIAL`` but not *what* was missing, and
an incremental ingest could not be planned from it.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.ingestion.dataset_writer import (  # noqa: E402
    _dataset_status_value,
    _page_accounting,
    write_dataset,
)


class TestPageAccounting:
    def test_missing_pages_are_the_unprocessed_ones(self, tmp_path):
        processed, failed, missing = _page_accounting(
            tmp_path, {1, 2, 3}, set(), 10
        )
        assert processed == {1, 2, 3}
        assert failed == set()
        assert missing == [4, 5, 6, 7, 8, 9, 10]

    def test_failed_pages_are_not_missing(self, tmp_path):
        _processed, failed, missing = _page_accounting(
            tmp_path, {1, 2}, {3}, 5
        )
        assert failed == {3}
        assert missing == [4, 5]

    def test_a_page_with_blocks_is_processed_even_if_marked_failed(self, tmp_path):
        """The physical truth wins over a stale failure record."""
        processed, failed, missing = _page_accounting(
            tmp_path, {1, 2}, {2}, 4
        )
        assert processed == {1, 2}
        assert failed == set()
        assert missing == [3, 4]

    def test_state_file_failures_are_consulted(self, tmp_path):
        """The state file is the only place the failures are recorded."""
        state = {
            "status": "PARTIAL",
            "processed_pages": [1, 2],
            "failed_pages": [3],
            "missing_pages": [4, 5],
        }
        (tmp_path / ".dataset_state.json").write_text(
            json.dumps(state), encoding="utf-8"
        )
        _processed, failed, missing = _page_accounting(
            tmp_path, {1, 2}, set(), 5
        )
        assert failed == {3}
        assert missing == [4, 5]


class TestDatasetStatusValue:
    def test_partial_when_pages_are_missing(self, tmp_path):
        assert _dataset_status_value(tmp_path, {1, 2}, set(), 10) == "PARTIAL"

    def test_complete_when_every_page_is_present(self, tmp_path):
        assert (
            _dataset_status_value(tmp_path, set(range(1, 11)), set(), 10)
            == "COMPLETE"
        )

    def test_failed_when_a_page_failed_and_nothing_is_missing(self, tmp_path):
        assert _dataset_status_value(tmp_path, {1, 2}, {3}, 3) == "FAILED"

    def test_empty_when_nothing_was_processed(self, tmp_path):
        assert _dataset_status_value(tmp_path, set(), set(), 10) == "EMPTY"


def _page(number: int, text: str = "Unit 1") -> dict:
    return {
        "page_number": number,
        "blocks": [
            {
                "block_id": f"p{number}-b1",
                "text": text,
                "normalized_text": text,
                "block_type": "heading",
                "bbox": [10, 10, 200, 40],
                "confidence": 0.95,
            }
        ],
    }


class TestMetadataCarriesTheAccounting:
    """``metadata.json`` must expose the page accounting on disk."""

    def _write(self, tmp_path, pages, book_info, failed=None):
        pdf = tmp_path / "book.pdf"
        pdf.write_bytes(b"%PDF-1.4 fake")
        datasets_root = tmp_path / "datasets"
        _id, dataset_dir, metadata = write_dataset(
            pdf,
            pages,
            book_info,
            datasets_root=datasets_root,
            failed_page_numbers=failed,
        )
        on_disk = json.loads(
            (dataset_dir / "metadata.json").read_text(encoding="utf-8")
        )
        return on_disk, metadata

    def test_metadata_reports_missing_pages(self, tmp_path):
        meta, returned = self._write(
            tmp_path,
            [_page(1), _page(2)],
            {"source_sha256": "a" * 64, "source_file": "book.pdf", "total_pages": 10},
        )
        assert meta["status"] == "PARTIAL"
        assert meta["processed_pages"] == [1, 2]
        assert meta["missing_pages"] == [3, 4, 5, 6, 7, 8, 9, 10]
        assert meta["failed_pages"] == []
        # The returned metadata and the file on disk must agree.
        assert returned["missing_pages"] == meta["missing_pages"]

    def test_metadata_reports_failed_pages_separately(self, tmp_path):
        meta, _returned = self._write(
            tmp_path,
            [_page(1), _page(2)],
            {"source_sha256": "b" * 64, "source_file": "book.pdf", "total_pages": 5},
            failed={3},
        )
        assert meta["failed_pages"] == [3]
        assert meta["missing_pages"] == [4, 5]
        assert meta["status"] == "PARTIAL"

    def test_complete_dataset_has_no_missing_pages(self, tmp_path):
        meta, _returned = self._write(
            tmp_path,
            [_page(1), _page(2)],
            {"source_sha256": "c" * 64, "source_file": "book.pdf", "total_pages": 2},
        )
        assert meta["status"] == "COMPLETE"
        assert meta["missing_pages"] == []
        assert meta["failed_pages"] == []
