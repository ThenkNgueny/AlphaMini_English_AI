"""Bug 5 regression tests (A-E).

Bug 5: user upload pages X nhưng dataset KHÔNG chứa X dù web báo SUCCESS.
Root cause: cache contamination trong ``CanonicalStore.lookup()`` trả về
canonical cũ với fingerprint khác + filter logic dùng ``result.selected_pages``
sai thay vì user request.

Tests verify ``write_dataset`` contract:
  - requested pages MUST be in dataset.json after write
  - merge across disjoint/overlapping ranges keeps all pages
  - re-upload same range is idempotent
  - total_pages reflects source PDF, not partial run

Pattern: mô phỏng ingest flow bằng cách gọi trực tiếp ``write_dataset`` —
``ingest_runner`` integration đã được cover bởi test_ingest_runner_contract.py.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.ingestion.dataset_writer import write_dataset, read_dataset, list_datasets
from src.ingestion.dataset_state import (
    DatasetState, DatasetStatus, load_state_sha, save_state_sha,
)


def _english_block(text: str) -> dict:
    return {
        "block_id": f"b-{abs(hash(text)) & 0xFFFFFFFF:08x}",
        "block_type": "text",
        "normalized_text": text,
        "raw_text": text,
    }


def _page(page_number: int, n_blocks: int = 1) -> dict:
    blocks = [
        _english_block(
            f"Hello world this is English vocabulary grammar lesson text "
            f"for page {page_number} block {b}."
        )
        for b in range(n_blocks)
    ]
    return {"page_number": page_number, "blocks": blocks}


def _book(source_sha: str, total_pages: int) -> dict:
    return {
        "source_sha256": source_sha,
        "source_file": "lesson.pdf",
        "total_pages": total_pages,
        "source_page_count": total_pages,
    }


def _pdf(tmp: Path, name: str = "lesson.pdf") -> Path:
    p = tmp / name
    p.write_bytes(b"%PDF-1.4\nfake\n%%EOF\n")
    return p


class _Bug5Fixture(unittest.TestCase):
    """Shared fixture: tmp dir + 76-page PDF (matches real TaiLieu PDF)."""

    PDF_TOTAL_PAGES = 76

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.datasets_root = self.root / "datasets"
        self.pdf = _pdf(self.root)
        self.sha = "a" * 64

    def _ingest(self, page_numbers: list[int], total_pages: int | None = None):
        pages = [_page(n) for n in page_numbers]
        book = _book(
            self.sha,
            total_pages=total_pages if total_pages is not None else self.PDF_TOTAL_PAGES,
        )
        return write_dataset(
            pdf_path=self.pdf,
            pages=pages,
            book_info=book,
            datasets_root=self.datasets_root,
        )

    def _written_page_numbers(self, dataset_path: Path) -> list[int]:
        ds = read_dataset(dataset_path)
        assert ds is not None
        return sorted(p["page_number"] for p in ds["pages"])

    def _state(self) -> DatasetState | None:
        return load_state_sha(self.datasets_root, self.sha)


# ---------------------------------------------------------------------------
# Test A: 1 page upload (regression simplest case)
# ---------------------------------------------------------------------------
class Bug5TestASinglePage(_Bug5Fixture):
    def test_single_page_lands_in_dataset(self):
        """1 page upload → dataset chứa đúng 1 page đó."""
        ds_id, ds_path, _ = self._ingest([42])

        written = self._written_page_numbers(ds_path)
        self.assertEqual([42], written)
        self.assertEqual(1, len(list_datasets(self.datasets_root)))

    def test_single_page_metadata_total_reflects_pdf(self):
        """metadata.total_pages = 76 (PDF), không phải 1 (số trang vừa ghi)."""
        _, ds_path, _ = self._ingest([42])
        meta = json.loads((ds_path / "metadata.json").read_text(encoding="utf-8"))
        self.assertEqual(self.PDF_TOTAL_PAGES, meta["total_pages"])
        self.assertEqual([42], meta["processed_pages"])


# ---------------------------------------------------------------------------
# Test B: nhiều pages upload (regression range)
# ---------------------------------------------------------------------------
class Bug5TestBMultiplePages(_Bug5Fixture):
    def test_multi_page_range_lands_in_dataset(self):
        """3 pages upload → dataset chứa đúng 3 pages."""
        _, ds_path, _ = self._ingest([62, 63, 64])

        written = self._written_page_numbers(ds_path)
        self.assertEqual([62, 63, 64], written)

    def test_multi_page_state_marked_processed(self):
        """State file: processed_pages chứa đủ requested."""
        self._ingest([62, 63, 64])
        state = self._state()
        assert state is not None
        self.assertEqual({62, 63, 64}, state.processed_pages)
        # total_pages đã được set từ book_info (PDF 76), không phải 3
        self.assertEqual(self.PDF_TOTAL_PAGES, state.total_pages)


# ---------------------------------------------------------------------------
# Test C: page range mới trên cùng PDF (verify merge)
# ---------------------------------------------------------------------------
class Bug5TestCNewRangeSamePdf(_Bug5Fixture):
    def test_disjoint_ranges_merge_into_one_dataset(self):
        """Upload 1-2 sau đó 70-71 → dataset chứa {1, 2, 70, 71}."""
        self._ingest([1, 2])
        _, ds_path, _ = self._ingest([70, 71])

        written = self._written_page_numbers(ds_path)
        self.assertEqual([1, 2, 70, 71], written)
        # Vẫn chỉ 1 dataset directory
        self.assertEqual(1, len(list_datasets(self.datasets_root)))

    def test_state_accumulates_processed_pages(self):
        """State.processed_pages = UNION existing + new."""
        self._ingest([1, 2])
        self._ingest([70, 71])
        state = self._state()
        assert state is not None
        self.assertEqual({1, 2, 70, 71}, state.processed_pages)


# ---------------------------------------------------------------------------
# Test D: page range overlap (regression merge, no dup)
# ---------------------------------------------------------------------------
class Bug5TestDOverlappingRanges(_Bug5Fixture):
    def test_overlap_merges_without_duplicates(self):
        """Upload 1-3, 2-5 → dataset chứa {1, 2, 3, 4, 5} sorted, no dup."""
        self._ingest([1, 2, 3])
        _, ds_path, _ = self._ingest([2, 3, 4, 5])

        written = self._written_page_numbers(ds_path)
        self.assertEqual([1, 2, 3, 4, 5], written)
        # Mỗi page chỉ xuất hiện 1 lần trong dataset.json
        ds = read_dataset(ds_path)
        assert ds is not None
        for page in ds["pages"]:
            page_num = page["page_number"]
            # Count: chính xác 1 page entry
            self.assertEqual(
                1,
                sum(1 for p in ds["pages"] if p["page_number"] == page_num),
                f"page {page_num} duplicated",
            )


# ---------------------------------------------------------------------------
# Test E: re-upload cùng PDF + cùng page range (idempotent)
# ---------------------------------------------------------------------------
class Bug5TestEReuploadSameRange(_Bug5Fixture):
    def test_reupload_same_range_is_idempotent(self):
        """Upload 70-71 hai lần → dataset không có duplicate, vẫn [70, 71]."""
        self._ingest([70, 71])
        _, ds_path, _ = self._ingest([70, 71])

        written = self._written_page_numbers(ds_path)
        self.assertEqual([70, 71], written)
        # Block count: mỗi page chỉ giữ blocks từ lần đầu (idempotent)
        ds = read_dataset(ds_path)
        assert ds is not None
        for page in ds["pages"]:
            # 1 block per page (default n_blocks=1)
            self.assertEqual(1, page["block_count"])


if __name__ == "__main__":
    unittest.main()
