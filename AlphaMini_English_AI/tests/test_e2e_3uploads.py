"""E2E round-trip test: 3 sequential uploads with overlapping page ranges.

Scenarios (the ones mentioned in the Phase 13 TASK-STATUS):
  - Upload 1: pages 69-70
  - Upload 2: pages 71-72  (extends range, no overlap)
  - Upload 3: pages 70-73  (overlaps with #1 + extends to #3)

After all 3 uploads the dataset must contain pages {69, 70, 71, 72, 73} —
exact 5 pages, no duplicates, no missing.

The test is programmatic (no OCR / no Fuseki) — it directly drives
``write_dataset()`` which is the merge contract under test. The
``per-SHA lock`` added for Bug 5.5 / Test J guarantees the same contract
holds under concurrent threads.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

# Make src/ importable when running from repo root.
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.ingestion.dataset_writer import read_dataset, write_dataset  # noqa: E402


def _book_info(sha: str, total_pages: int = 76) -> dict:
    return {
        "title": "Test Lesson",
        "source_sha256": sha,
        "source_page_count": total_pages,
        "total_pages": total_pages,
        "ocr_backend": "paddleocr",
    }


def _fake_pages(numbers: list[int], text: str = "hello world") -> list[dict]:
    return [
        {"page_number": n, "blocks": [
            {"block_id": f"b-{n}", "block_type": "text",
             "normalized_text": text, "raw_text": text},
        ]}
        for n in numbers
    ]


def _fake_pdf(tmp: Path, name: str = "lesson.pdf", content: bytes = b"%PDF-fake") -> Path:
    p = tmp / name
    p.write_bytes(content)
    return p


class ThreeUploadsRoundTripTest(unittest.TestCase):
    """3 sequential uploads of overlapping/adjacent page ranges.

    Each upload invokes ``write_dataset()`` with the same source_sha256
    (deterministic) so the writer must merge into the same dataset dir.
    """

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.datasets = self.root / "datasets"
        self.datasets.mkdir()
        self.pdf = _fake_pdf(self.root)
        self.sha = "16c56ba97ee9c2a2602a50f793865a0e"  # matches an existing run

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_69_70_then_71_72_then_70_73_merges_to_five_pages(self) -> None:
        # Upload 1: pages 69-70
        did1, dpath1, _ = write_dataset(
            pdf_path=self.pdf,
            pages=_fake_pages([69, 70]),
            book_info=_book_info(self.sha),
            datasets_root=self.datasets,
        )
        self.assertTrue(dpath1.is_dir())
        ds1 = read_dataset(dpath1)
        self.assertEqual({p["page_number"] for p in ds1["pages"]}, {69, 70})

        # Upload 2: pages 71-72  (extends, no overlap)
        did2, dpath2, _ = write_dataset(
            pdf_path=self.pdf,
            pages=_fake_pages([71, 72]),
            book_info=_book_info(self.sha),
            datasets_root=self.datasets,
        )
        # MUST reuse the same dataset dir (same source_sha256).
        self.assertEqual(dpath2, dpath1,
                         "Upload 2 must merge into the same dataset dir")
        ds2 = read_dataset(dpath2)
        self.assertEqual(
            {p["page_number"] for p in ds2["pages"]},
            {69, 70, 71, 72},
            "After upload 2, dataset must contain pages 69-72",
        )

        # Upload 3: pages 70-73  (overlaps 70, extends to 73)
        did3, dpath3, _ = write_dataset(
            pdf_path=self.pdf,
            pages=_fake_pages([70, 71, 72, 73]),
            book_info=_book_info(self.sha),
            datasets_root=self.datasets,
        )
        self.assertEqual(dpath3, dpath1)
        ds3 = read_dataset(dpath3)
        pages = {p["page_number"] for p in ds3["pages"]}
        self.assertEqual(pages, {69, 70, 71, 72, 73},
                         "After upload 3, dataset must contain exactly 69-73")
        # No duplicates: each page appears exactly once.
        page_counts: dict[int, int] = {}
        for p in ds3["pages"]:
            n = p["page_number"]
            page_counts[n] = page_counts.get(n, 0) + 1
        for n, c in page_counts.items():
            self.assertEqual(c, 1, f"page {n} appears {c} times (must be 1)")

    def test_metadata_total_pages_reflects_source_pdf_not_uploaded(self) -> None:
        """Bug 5.4: total_pages is the PDF's total, not len(uploaded pages)."""
        write_dataset(
            pdf_path=self.pdf,
            pages=_fake_pages([69, 70]),
            book_info=_book_info(self.sha, total_pages=76),
            datasets_root=self.datasets,
        )
        # Re-read metadata.
        meta = json.loads((self.datasets / did1_meta_glob(self.sha)).read_text(encoding="utf-8"))  # type: ignore[name-defined]
        self.assertEqual(meta["total_pages"], 76,
                         "total_pages must be the source PDF's count (76), "
                         "not len([69,70]) = 2")


def did1_meta_glob(sha: str) -> str:
    """Helper: return relative path to metadata.json given a sha."""
    # dataset id = "ds-<sha[:16]>"  (see dataset_writer._compute_dataset_id)
    return f"ds-{sha[:16]}/metadata.json"


if __name__ == "__main__":
    unittest.main()
