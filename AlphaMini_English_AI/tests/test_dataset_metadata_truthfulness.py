"""Regression tests — Dataset metadata must reflect the real processing state.

Root cause (Master Task, Group 4)
----------------------------------
``src/ingestion/dataset_writer.py`` wrote ``metadata.json`` with a
hard-coded ``"status": "SUCCESS"`` in *both* write paths:

* ``_write_new_dataset`` (line ~648)
* ``_merge_into_existing`` (line ~848)

The authoritative page accounting already exists and is correct:
``DatasetState._recalculate_status()`` derives ``COMPLETE`` / ``PARTIAL``
/ ``FAILED`` / ``EMPTY`` from the processed and failed page sets, and
``.dataset_state.json`` stores it.  The writer simply ignored it, so a
Dataset that holds 2 of 76 pages — or one whose pages 79/80 failed OCR —
reported ``SUCCESS`` in ``metadata.json`` while the state file said
``PARTIAL``.

This violates the Dataset contract: *"Dataset JSON phải phản ánh đúng
dữ liệu đã xử lý. Không được báo SUCCESS khi Dataset JSON chưa được
cập nhật đúng."*

A second, smaller defect lives in the same file: ``metadata.json`` also
carries ``pipeline_version`` (the Dataset schema version).  The merge path
refreshed ``dataset.json["version"]`` but never ``metadata.json``, so the
metadata kept the version of the *first* write forever.

The tests below are page-number agnostic: no book name, unit number or
page number is hard-coded.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from src.ingestion.dataset_state import DatasetStatus, load_state
from src.ingestion.dataset_writer import DATASET_VERSION, write_dataset


# A minimal valid PDF.  ``write_dataset`` only hashes the bytes and
# checks that the path exists, so the content is irrelevant.
MINIMAL_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
    b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]>>endobj\n"
    b"xref\n0 4\n0000000000 65535 f \n0000000009 00000 n \n0000000052 00000 n \n"
    b"0000000101 00000 n \n"
    b"trailer<</Size 4/Root 1 0 R>>\nstartxref\n149\n%%EOF"
)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def temp_pdf(tmp_path: Path) -> Path:
    p = tmp_path / "source.pdf"
    p.write_bytes(MINIMAL_PDF)
    return p


def _book_info(page_count: int) -> dict:
    return {
        "source_sha256": _sha(MINIMAL_PDF),
        "source_filename": "source.pdf",
        "total_pages": page_count,
        "source_page_count": page_count,
    }


def _page(num: int, with_blocks: bool = True) -> dict:
    blocks = (
        [
            {
                "block_id": f"b{num}",
                "block_type": "paragraph",
                "normalized_text": f"English paragraph on page {num}",
            }
        ]
        if with_blocks
        else []
    )
    return {"page_number": num, "content": f"page {num}", "blocks": blocks}


def _meta(dataset_dir: Path) -> dict:
    return json.loads((dataset_dir / "metadata.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# 1. A partial Dataset must not claim SUCCESS
# ---------------------------------------------------------------------------


class TestMetadataStatusReflectsReality:
    def test_partial_dataset_metadata_is_not_success(
        self, temp_pdf: Path, tmp_path: Path
    ) -> None:
        """Only 2 of 10 pages were processed → metadata must not say SUCCESS."""
        root = tmp_path / "datasets"
        _, ds_dir, meta = write_dataset(
            temp_pdf,
            [_page(1), _page(2)],
            _book_info(page_count=10),
            datasets_root=root,
        )

        state = load_state(ds_dir.name, root)
        assert state is not None
        assert state.status is DatasetStatus.PARTIAL

        assert meta["status"] != "SUCCESS"
        assert meta["status"] == state.status.value

    def test_failed_pages_make_the_dataset_not_success(
        self, temp_pdf: Path, tmp_path: Path
    ) -> None:
        """A page the caller reports as FAILED must not be reported SUCCESS.

        The failed page is *not* written to the dataset (it produced no
        content), so the state machine records it as failed and the
        metadata must reflect that.
        """
        root = tmp_path / "datasets"
        _, ds_dir, meta = write_dataset(
            temp_pdf,
            [_page(1)],
            _book_info(page_count=2),
            datasets_root=root,
            failed_page_numbers={2},
        )

        state = load_state(ds_dir.name, root)
        assert state is not None
        assert 2 in state.failed_pages
        assert meta["status"] == state.status.value
        assert meta["status"] != "SUCCESS"

    def test_complete_dataset_reports_complete(
        self, temp_pdf: Path, tmp_path: Path
    ) -> None:
        """Every page processed → the status is COMPLETE (not the legacy SUCCESS)."""
        root = tmp_path / "datasets"
        _, ds_dir, meta = write_dataset(
            temp_pdf,
            [_page(1), _page(2), _page(3)],
            _book_info(page_count=3),
            datasets_root=root,
        )

        state = load_state(ds_dir.name, root)
        assert state is not None
        assert state.status is DatasetStatus.COMPLETE
        assert meta["status"] == DatasetStatus.COMPLETE.value

    def test_metadata_status_tracks_the_merge_path(
        self, temp_pdf: Path, tmp_path: Path
    ) -> None:
        """The merge path must refresh the status too, not only the new-write path."""
        root = tmp_path / "datasets"
        _, ds_dir, _ = write_dataset(
            temp_pdf, [_page(1)], _book_info(page_count=4), datasets_root=root
        )
        # Second run adds the remaining pages → the Dataset becomes COMPLETE.
        _, ds_dir, meta = write_dataset(
            temp_pdf,
            [_page(2), _page(3), _page(4)],
            _book_info(page_count=4),
            datasets_root=root,
        )

        state = load_state(ds_dir.name, root)
        assert state is not None
        assert meta["status"] == state.status.value
        assert meta["status"] == DatasetStatus.COMPLETE.value


# ---------------------------------------------------------------------------
# 2. metadata.json must carry the current schema version
# ---------------------------------------------------------------------------


class TestMetadataVersionIsFresh:
    def test_new_dataset_metadata_carries_current_version(
        self, temp_pdf: Path, tmp_path: Path
    ) -> None:
        root = tmp_path / "datasets"
        _, ds_dir, _ = write_dataset(
            temp_pdf, [_page(1)], _book_info(page_count=1), datasets_root=root
        )
        assert _meta(ds_dir)["pipeline_version"] == DATASET_VERSION

    def test_merge_path_refreshes_the_metadata_version(
        self, temp_pdf: Path, tmp_path: Path
    ) -> None:
        """A Dataset written by an older writer keeps a stale metadata version
        until the next merge — the merge must refresh it."""
        root = tmp_path / "datasets"
        _, ds_dir, _ = write_dataset(
            temp_pdf, [_page(1)], _book_info(page_count=2), datasets_root=root
        )

        # Simulate an old Dataset: the metadata carries a stale version.
        meta_path = ds_dir / "metadata.json"
        stale = json.loads(meta_path.read_text(encoding="utf-8"))
        stale["pipeline_version"] = "0.9"
        meta_path.write_text(json.dumps(stale), encoding="utf-8")

        # A merge (new page) must refresh the version.
        _, ds_dir, _ = write_dataset(
            temp_pdf, [_page(2)], _book_info(page_count=2), datasets_root=root
        )
        assert _meta(ds_dir)["pipeline_version"] == DATASET_VERSION

    def test_metadata_and_dataset_report_the_same_version(
        self, temp_pdf: Path, tmp_path: Path
    ) -> None:
        root = tmp_path / "datasets"
        _, ds_dir, _ = write_dataset(
            temp_pdf, [_page(1)], _book_info(page_count=1), datasets_root=root
        )
        dataset_json = json.loads(
            (ds_dir / "dataset.json").read_text(encoding="utf-8")
        )
        assert dataset_json["version"] == _meta(ds_dir)["pipeline_version"]


# ----------------------------------------------------------------------...
# 3. The state file must record the ORIGINAL upload name
# ----------------------------------------------------------------------...


class TestStateRecordsTheOriginalUploadName:
    """``.dataset_state.json`` must not carry the stored path's name.

    The stored upload path is ``<sha256>.pdf``.  The KB layer derives the
    ``ex:sourcePdf`` label from the *original* file name (it carries the
    series / grade / tap information), so a state file that records the
    stored name makes the label unresolvable.  The original name is
    available in ``book_info["source_filename"]``.
    """

    def test_state_uses_the_original_upload_name(
        self, temp_pdf: Path, tmp_path: Path
    ) -> None:
        root = tmp_path / "datasets"
        book = _book_info(page_count=1)
        # The canonical store hands over the *stored* path …
        book["source_file"] = str(
            tmp_path / "uploads" / f"{_sha(MINIMAL_PDF)}.pdf"
        )
        # … together with the original upload name.
        book["source_filename"] = "Global-Success-Grade-5.pdf"

        _, ds_dir, _ = write_dataset(
            temp_pdf, [_page(1)], book, datasets_root=root
        )

        state = load_state(ds_dir.name, root)
        assert state is not None
        assert state.source_filename == "Global-Success-Grade-5.pdf"

    def test_state_falls_back_to_the_stored_name_when_nothing_else_is_known(
        self, temp_pdf: Path, tmp_path: Path
    ) -> None:
        """Without an original name the stored name is the best we have."""
        root = tmp_path / "datasets"
        book = _book_info(page_count=1)
        book.pop("source_filename")
        book["source_file"] = str(tmp_path / "uploads" / "stored.pdf")

        _, ds_dir, _ = write_dataset(
            temp_pdf, [_page(1)], book, datasets_root=root
        )

        state = load_state(ds_dir.name, root)
        assert state is not None
        assert state.source_filename == "stored.pdf"
