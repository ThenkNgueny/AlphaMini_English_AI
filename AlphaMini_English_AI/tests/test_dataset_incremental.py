"""Regression test for incremental Dataset (Test C).

Verifies that processing the same PDF at different page subsets results in
ONE Dataset per source (sha-keyed) with merged, deduplicated, ordered pages.

Cases:
  1. Process pages A (1-3).
  2. Process pages B (4-6) — disjoint from A.
  3. Process pages C (2-5) — overlaps A and B.

Expected:
  - Exactly one Dataset directory is created.
  - dataset.json pages = sorted union of {1,2,3,4,5,6} — no duplicates.
  - Pages from A still present after C is processed.
  - dataset_id is sha-keyed (deterministic from SHA alone, not page range).
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.ingestion.dataset_writer import write_dataset, read_dataset, list_datasets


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
            f"Hello world this is English vocabulary grammar lesson text for page {page_number} block {b}."
        )
        for b in range(n_blocks)
    ]
    return {"page_number": page_number, "blocks": blocks}


def _book(source_sha: str, total_pages: int) -> dict:
    return {
        "source_sha256": source_sha,
        "source_file": "lesson.pdf",
        "total_pages": total_pages,
    }


def _pdf(tmp: Path, name: str = "lesson.pdf") -> Path:
    p = tmp / name
    p.write_bytes(b"%PDF-1.4\nfake\n%%EOF\n")
    return p


class IncrementalDatasetTests(unittest.TestCase):
    """Test C: incremental Dataset across page ranges."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.datasets_root = self.root / "datasets"
        self.pdf = _pdf(self.root)

    def _ingest(self, pages_range: range, total_pages: int):
        pages = [_page(n) for n in pages_range]
        book = _book("a" * 64, total_pages=total_pages)
        return write_dataset(
            pdf_path=self.pdf,
            pages=pages,
            book_info=book,
            datasets_root=self.datasets_root,
        )

    def test_three_overlapping_ranges_merge_into_one_dataset(self):
        sha = "a" * 64
        total = 6

        # Range A: pages 1-3
        ds_id_a, path_a, _ = self._ingest(range(1, 4), total)

        # Range B: pages 4-6 (disjoint from A)
        ds_id_b, path_b, _ = self._ingest(range(4, 7), total)
        self.assertEqual(ds_id_a, ds_id_b, "same SHA must yield same dataset_id")
        self.assertEqual(path_a, path_b, "same SHA must yield same dataset directory")

        # Range C: pages 2-5 (overlaps A and B)
        ds_id_c, path_c, _ = self._ingest(range(2, 6), total)
        self.assertEqual(ds_id_a, ds_id_c)
        self.assertEqual(path_a, path_c)

        # Exactly one dataset directory on disk
        self.assertEqual(
            1,
            sum(1 for d in self.datasets_root.iterdir() if d.is_dir()),
            "Exactly one dataset directory must exist",
        )

        # Read back dataset.json
        ds = read_dataset(path_a)
        page_numbers = [p["page_number"] for p in ds["pages"]]
        self.assertEqual([1, 2, 3, 4, 5, 6], page_numbers,
                         "Pages must be sorted union with no duplicates")
        self.assertEqual(len(set(page_numbers)), len(page_numbers),
                         "No duplicate page numbers")

        # Page 1 (oldest from A) must still be present
        self.assertIn(1, page_numbers, "Page 1 from range A must not be lost")
        # Page 6 (from range B) must still be present
        self.assertIn(6, page_numbers, "Page 6 from range B must not be lost")
        # Pages 2-5 (from C) must be present (only one entry each)
        for n in range(2, 6):
            count = sum(1 for p in ds["pages"] if p["page_number"] == n)
            self.assertEqual(1, count, f"Page {n} must appear exactly once")

    def test_dataset_id_is_sha_keyed_not_filename(self):
        # Same SHA, different source_filename in book — id still sha-only
        ds_id_a, path_a, _ = self._ingest(range(1, 4), total_pages=6)
        # Second call with different filename but same SHA
        other_pdf = _pdf(self.root, "renamed.pdf")
        pages = [_page(n) for n in range(4, 7)]
        book = {
            "source_sha256": "a" * 64,
            "source_file": "renamed.pdf",
            "total_pages": 6,
        }
        ds_id_b, path_b, _ = write_dataset(
            pdf_path=other_pdf,
            pages=pages,
            book_info=book,
            datasets_root=self.datasets_root,
        )
        self.assertEqual(ds_id_a, ds_id_b)
        self.assertEqual(path_a, path_b)

    def test_dataset_id_changes_with_sha(self):
        ds_a, path_a, _ = self._ingest(range(1, 4), total_pages=6)
        pages = [_page(n) for n in range(1, 4)]
        book = {
            "source_sha256": "b" * 64,  # different SHA
            "source_file": "lesson.pdf",
            "total_pages": 6,
        }
        ds_b, path_b, _ = write_dataset(
            pdf_path=self.pdf,
            pages=pages,
            book_info=book,
            datasets_root=self.datasets_root,
        )
        self.assertNotEqual(ds_a, ds_b)
        self.assertNotEqual(path_a, path_b)
        self.assertEqual(2, sum(1 for d in self.datasets_root.iterdir() if d.is_dir()))


if __name__ == "__main__":
    unittest.main()