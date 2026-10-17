"""Tests for src.ingestion.dataset_writer

API: write_dataset(), read_dataset(), get_dataset_by_sha(), list_datasets()
"""
import hashlib
import json
import tempfile
from pathlib import Path

import pytest

from src.ingestion.dataset_state import load_state
from src.ingestion.dataset_writer import (
    DATASET_VERSION,
    SCHEMA_VERSION,
    write_dataset,
    read_dataset,
    get_dataset_by_sha,
    list_datasets,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

MINIMAL_PDF = (
    b"%PDF-1.0\n%\xe2\xe3\xcf\xd3\n"
    b"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj "
    b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj "
    b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]>>endobj "
    b"xref\n0 4\n"
    b"0000000000 65535 f\n0000000009 00000 n\n"
    b"0000000058 00000 n\n0000000115 00000 n\n"
    b"trailer<</Size 4/Root 1 0 R>>\nstartxref\n193\n%%EOF"
)


@pytest.fixture
def temp_pdf(tmp_path):
    p = tmp_path / "book1.pdf"
    p.write_bytes(MINIMAL_PDF)
    return p


@pytest.fixture
def temp_pdf2(tmp_path):
    """A second distinct PDF file (different content → different SHA)."""
    p = tmp_path / "book2.pdf"
    # Different PDF content → different SHA on disk
    p.write_bytes(MINIMAL_PDF.replace(b"Type/Catalog", b"Type/CataloG"))
    return p


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _make_book_info(
    source_sha256: str | None = None,
    source_file: str = "source.pdf",
    page_count: int = 1,
    _pdf_data: bytes = MINIMAL_PDF,
) -> dict:
    if source_sha256 is None:
        source_sha256 = _sha(_pdf_data)
    return {
        "source_sha256": source_sha256,
        "source_filename": source_file,
        "page_count": page_count,
    }


def _make_pages(count: int, start: int = 1) -> list[dict]:
    return [
        {"page_number": i, "content": f"Page {i}", "blocks": []}
        for i in range(start, start + count)
    ]


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

class TestConstants:
    def test_schema_version_equals_dataset_version(self):
        assert SCHEMA_VERSION == DATASET_VERSION

    def test_version_in_output(self, temp_pdf, tmp_path):
        pages = _make_pages(1)
        datasets_root = tmp_path / "datasets"

        _, dataset_dir, _ = write_dataset(temp_pdf, pages, _make_book_info(), datasets_root)

        ds = json.loads((dataset_dir / "dataset.json").read_text())
        assert ds["version"] == DATASET_VERSION
        assert ds["source_sha256"] == _sha(MINIMAL_PDF)


# ---------------------------------------------------------------------------
# write_dataset
# ---------------------------------------------------------------------------

class TestWriteDataset:
    def test_creates_three_files(self, temp_pdf, tmp_path):
        pages = _make_pages(1)
        book = _make_book_info()
        datasets_root = tmp_path / "datasets"

        dataset_id, dataset_dir, meta = write_dataset(
            temp_pdf, pages, book, datasets_root
        )

        assert dataset_dir.exists()
        assert (dataset_dir / "dataset.json").exists()
        assert (dataset_dir / "content.txt").exists()
        assert (dataset_dir / "metadata.json").exists()
        assert meta["dataset_id"] == dataset_id

    def test_dataset_id_is_string(self, temp_pdf, tmp_path):
        pages = _make_pages(1)
        datasets_root = tmp_path / "datasets"

        dataset_id, _, _ = write_dataset(temp_pdf, pages, _make_book_info(), datasets_root)

        assert isinstance(dataset_id, str)
        assert len(dataset_id) > 0

    def test_same_pdf_no_duplicate_directories(self, temp_pdf, tmp_path):
        """Same PDF file → same dataset directory (incremental pages merged)."""
        pages1 = _make_pages(1)
        pages2 = _make_pages(2)
        datasets_root = tmp_path / "datasets"

        _, dir1, _ = write_dataset(temp_pdf, pages1, _make_book_info(), datasets_root)
        _, dir2, _ = write_dataset(temp_pdf, pages2, _make_book_info(), datasets_root)

        assert dir1 == dir2  # same PDF → same directory

    def test_different_pdf_different_directories(self, temp_pdf, temp_pdf2, tmp_path):
        """Different PDF files → different dataset directories."""
        pages = _make_pages(1)
        datasets_root = tmp_path / "datasets"
        sha1 = _sha(temp_pdf.read_bytes())
        sha2 = _sha(temp_pdf2.read_bytes())

        _, dir1, _ = write_dataset(temp_pdf, pages, _make_book_info(source_sha256=sha1), datasets_root)
        _, dir2, _ = write_dataset(temp_pdf2, pages, _make_book_info(source_sha256=sha2), datasets_root)

        assert dir1 != dir2  # different files → different directories

    def test_content_txt_contains_page_text(self, temp_pdf, tmp_path):
        pages = _make_pages(2)
        datasets_root = tmp_path / "datasets"

        _, dataset_dir, _ = write_dataset(temp_pdf, pages, _make_book_info(), datasets_root)
        content = (dataset_dir / "content.txt").read_text()
        assert "PAGE 1" in content.upper()
        assert "PAGE 2" in content.upper()

    def test_metadata_has_processing_time(self, temp_pdf, tmp_path):
        pages = _make_pages(1)
        datasets_root = tmp_path / "datasets"

        _, dataset_dir, _ = write_dataset(temp_pdf, pages, _make_book_info(), datasets_root)

        meta = json.loads((dataset_dir / "metadata.json").read_text())
        assert "processing_time" in meta
        assert meta["total_pages"] == 1
        assert meta["processed_pages"] == [1]


# ---------------------------------------------------------------------------
# read_dataset
# ---------------------------------------------------------------------------

class TestReadDataset:
    def test_read_back_dataset_json(self, temp_pdf, tmp_path):
        pages = _make_pages(2)
        book = _make_book_info(page_count=2)
        datasets_root = tmp_path / "datasets"

        _, dataset_dir, _ = write_dataset(temp_pdf, pages, book, datasets_root)
        ds = read_dataset(dataset_dir)

        assert ds["version"] == DATASET_VERSION
        assert ds["source_sha256"] == _sha(MINIMAL_PDF)
        assert len(ds["pages"]) == 2

    def test_read_nonexistent_raises(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            read_dataset(tmp_path / "nonexistent")


# ---------------------------------------------------------------------------
# get_dataset_by_sha
# ---------------------------------------------------------------------------

class TestGetDatasetBySha:
    def test_finds_existing_sha(self, temp_pdf, tmp_path):
        pages = _make_pages(1)
        datasets_root = tmp_path / "datasets"

        write_dataset(temp_pdf, pages, _make_book_info(), datasets_root)
        found = get_dataset_by_sha(_sha(MINIMAL_PDF), datasets_root)

        assert found is not None
        assert found.exists()

    def test_missing_sha_returns_none(self, tmp_path):
        result = get_dataset_by_sha("0" * 64, tmp_path / "datasets")
        assert result is None


# ---------------------------------------------------------------------------
# list_datasets
# ---------------------------------------------------------------------------

class TestListDatasets:
    def test_lists_all_datasets(self, temp_pdf, temp_pdf2, tmp_path):
        pages = _make_pages(1)
        datasets_root = tmp_path / "datasets"
        sha1 = _sha(temp_pdf.read_bytes())
        sha2 = _sha(temp_pdf2.read_bytes())

        write_dataset(temp_pdf, pages, _make_book_info(source_sha256=sha1), datasets_root)
        write_dataset(temp_pdf2, pages, _make_book_info(source_sha256=sha2), datasets_root)

        all_ds = list_datasets(datasets_root)
        assert len(all_ds) == 2
        for ds in all_ds:
            assert "dataset_id" in ds
            assert "source_sha256" in ds
            assert "status" in ds

    def test_empty_root_returns_empty_list(self, tmp_path):
        assert list_datasets(tmp_path / "nonexistent") == []


# ---------------------------------------------------------------------------
# Bug 73: failed_page_numbers parameter must surface in .dataset_state.json
# ---------------------------------------------------------------------------


class TestBug73FailedPageNumbers:
    def test_failed_page_marked_in_state(self, temp_pdf, tmp_path):
        # Realistic flow: ingest_runner classifies pages by canonical
        # status and passes only SUCCESS pages to ``pages``; FAILED
        # page numbers go in ``failed_page_numbers``.
        pages = _make_pages(3)  # pages 1, 2, 3 — all with empty blocks
        # Mark page 2 as FAILED in the page dict so the writer
        # strips it from the page list (defensive contract check).
        pages[1]["status"] = "FAILED"
        datasets_root = tmp_path / "datasets"

        write_dataset(
            temp_pdf, pages, _make_book_info(page_count=3),
            datasets_root, failed_page_numbers={2},
        )

        from src.ingestion.dataset_writer import _compute_dataset_id
        ds_id = _compute_dataset_id(temp_pdf, _sha(MINIMAL_PDF))
        ds_dir = datasets_root / ds_id
        state = load_state(ds_id, datasets_root)

        assert state is not None, "state file must be written"
        assert state.processed_pages == {1, 3}, (
            f"FAILED page 2 must NOT be in processed, got {sorted(state.processed_pages)}"
        )
        assert state.failed_pages == {2}, (
            f"FAILED page 2 must be in failed, got {sorted(state.failed_pages)}"
        )
        # Page 2 must not show up as missing.
        assert 2 not in state.missing_pages()

    def test_failed_page_stripped_from_pages_list(self, temp_pdf, tmp_path):
        # If a caller accidentally includes a FAILED page in the
        # pages list, the writer must strip it (it has 0 blocks
        # anyway) and trust failed_page_numbers as authoritative.
        pages = [
            {"page_number": 1, "content": "Page 1", "blocks": [], "status": "SUCCESS"},
            {"page_number": 2, "content": "", "blocks": [], "status": "FAILED"},
            {"page_number": 3, "content": "Page 3", "blocks": [], "status": "SUCCESS"},
        ]
        datasets_root = tmp_path / "datasets"

        write_dataset(
            temp_pdf, pages, _make_book_info(page_count=3),
            datasets_root, failed_page_numbers={2},
        )

        from src.ingestion.dataset_writer import _compute_dataset_id
        ds_id = _compute_dataset_id(temp_pdf, _sha(MINIMAL_PDF))
        ds_dir = datasets_root / ds_id
        state = load_state(ds_id, datasets_root)

        # FAILED page must not be in dataset.json either.
        ds = read_dataset(ds_dir)
        written = {p["page_number"] for p in ds.get("pages", [])}
        assert 2 not in written, "FAILED page must not be written to dataset.json"
        assert written == {1, 3}
        # And the state must reflect it as failed.
        assert state.failed_pages == {2}

    def test_overlap_raises_value_error(self, temp_pdf, tmp_path):
        # Build pages that have real English blocks so the writer
        # will physically persist them to dataset.json. The
        # contract we want to exercise is: a page on disk with
        # >=1 block that the caller also reports as FAILED must
        # raise, because we never silently reclassify a successful
        # extraction as failed.
        pages = [
            {
                "page_number": 1,
                "content": "Hello world",
                "blocks": [
                    {
                        "block_id": "b1",
                        "block_type": "paragraph",
                        "normalized_text": "Hello world",
                    }
                ],
            },
            {
                "page_number": 2,
                "content": "Page 2",
                "blocks": [
                    {
                        "block_id": "b2",
                        "block_type": "paragraph",
                        "normalized_text": "Page 2",
                    }
                ],
            },
        ]
        datasets_root = tmp_path / "datasets"

        with pytest.raises(
            ValueError, match="physically written .* and reported FAILED"
        ):
            write_dataset(
                temp_pdf, pages, _make_book_info(page_count=2),
                datasets_root, failed_page_numbers={1},
            )
