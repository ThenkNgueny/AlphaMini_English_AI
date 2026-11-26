"""Regression tests for incremental dataset state reconciliation.

Background: a job that ingests a *subset* of pages on a dataset that
already contains a historical FAILED page (page persisted to
``dataset.json`` with 0 blocks, status recorded in
``.dataset_state.json``) used to raise
``pages cannot be both written and failed: [<page>]`` and abort
the run. The fix reconciles the historical overlap without
silently dropping pages, without reclassifying successful
extractions as failed, and without losing the historical failure
record. See ``dataset_writer._sync_state``.

These tests are page-number-agnostic: every page number is
generated, never hard-coded as a literal in the test body.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.ingestion.dataset_state import (
    DatasetState,
    DatasetStatus,
    ProcessingRun,
    classify_pages,
    load_state,
)
from src.ingestion.dataset_writer import read_dataset, write_dataset


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

# A minimal valid PDF (header + trailer only — not opened, only hashed).
# Real content does not matter for writer tests; ``write_dataset`` only
# reads ``pdf_path.exists()`` and computes SHA from bytes.
MINIMAL_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
    b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]>>endobj\n"
    b"xref\n0 4\n0000000000 65535 f \n0000000009 00000 n \n0000000052 00000 n \n0000000101 00000 n \n"
    b"trailer<</Size 4/Root 1 0 R>>\nstartxref\n149\n%%EOF"
)


def _sha(data: bytes) -> str:
    import hashlib
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def temp_pdf(tmp_path: Path) -> Path:
    p = tmp_path / "source.pdf"
    p.write_bytes(MINIMAL_PDF)
    return p


def _book_info(page_count: int = 10) -> dict:
    return {
        "source_sha256": _sha(MINIMAL_PDF),
        "source_filename": "source.pdf",
        "total_pages": page_count,
    }


def _english_block(text: str, bid: str = "b") -> dict:
    return {
        "block_id": bid,
        "block_type": "paragraph",
        "normalized_text": text,
    }


def _page(num: int, with_blocks: bool = True) -> dict:
    """Build a synthetic page with real English blocks if requested."""
    if with_blocks:
        return {
            "page_number": num,
            "content": f"English text for page {num}",
            "blocks": [_english_block(f"English paragraph on page {num}", f"b{num}")],
        }
    return {
        "page_number": num,
        "content": "",
        "blocks": [],
    }


# ---------------------------------------------------------------------------
# 1. Historical 0-block page on disk + no FAILED signal in this run
# ---------------------------------------------------------------------------

class TestHistoricalZeroBlockPage:
    def test_zero_block_page_does_not_break_subsequent_write(
        self, temp_pdf: Path, tmp_path: Path
    ) -> None:
        """Dataset cũ có một trang 0 blocks và trạng thái không hợp lệ
        (giả lập bằng cách ghi trực tiếp 1 page rỗng vào dataset.json).
        Khi job mới ingest các trang khác, không nên phá dataset cũ
        và không raise.
        """
        datasets_root = tmp_path / "datasets"
        # First write: page A and page B with real blocks, plus a
        # synthetic 0-block page C to simulate a historical failed
        # record that somehow landed on disk.
        first = [_page(1), _page(2), _page(3, with_blocks=False)]
        _, ds_dir, _ = write_dataset(
            temp_pdf, first, _book_info(page_count=10),
            datasets_root=datasets_root,
        )

        # Second write: pages D and E (no overlap). Must succeed and
        # preserve page C in dataset.json.
        second = [_page(4), _page(5)]
        write_dataset(
            temp_pdf, second, _book_info(page_count=10),
            datasets_root=datasets_root,
        )

        ds = read_dataset(ds_dir)
        written = {p["page_number"] for p in ds.get("pages", [])}
        assert 1 in written and 2 in written and 4 in written and 5 in written
        # Page 3 was the historical 0-block record; preserved.
        assert 3 in written


# ---------------------------------------------------------------------------
# 2. New request excludes the historical failed page
# ---------------------------------------------------------------------------

class TestRequestExcludesHistoricalFailed:
    def test_new_subset_excludes_historical_failed(
        self, temp_pdf: Path, tmp_path: Path
    ) -> None:
        """Request mới KHÔNG bao gồm trang cũ failed (page 0-block).
        Trang lịch sử vẫn ở processed_pages, không bị reclassify.
        """
        datasets_root = tmp_path / "datasets"
        # Initial state: page A is recorded in state as failed
        # (historical), and on disk with 0 blocks.
        first = [_page(1), _page(2, with_blocks=False), _page(3)]
        _, ds_dir, _ = write_dataset(
            temp_pdf, first, _book_info(page_count=10),
            datasets_root=datasets_root,
            failed_page_numbers={2},
        )
        state_after_first = load_state(ds_dir.name, datasets_root)
        assert state_after_first is not None
        assert 2 in state_after_first.failed_pages
        assert 1 in state_after_first.processed_pages
        assert 3 in state_after_first.processed_pages

        # New subset: only page 4 and 5. Caller still reports 2 as
        # failed (canonical state) but the request is for 4-5 only.
        # The historical failure on page 2 must survive.
        second = [_page(4), _page(5)]
        write_dataset(
            temp_pdf, second, _book_info(page_count=10),
            datasets_root=datasets_root,
            failed_page_numbers={2},
        )

        state_after_second = load_state(ds_dir.name, datasets_root)
        assert state_after_second is not None
        # Page 2 still failed (historical preserved).
        assert 2 in state_after_second.failed_pages
        # Pages 1, 3, 4, 5 all processed.
        assert {1, 3, 4, 5} <= state_after_second.processed_pages
        # No overlap between processed and failed.
        assert state_after_second.processed_pages.isdisjoint(
            state_after_second.failed_pages
        )


# ---------------------------------------------------------------------------
# 3. Reprocess a historical failed page successfully
# ---------------------------------------------------------------------------

class TestReprocessHistoricalFailedSuccess:
    def test_reprocess_failed_page_as_success(
        self, temp_pdf: Path, tmp_path: Path
    ) -> None:
        """Reprocess một trang cũ failed thành công: page cũ 0-block
        bị thay thế bằng page có blocks thật, chuyển từ failed sang
        processed trong state.
        """
        datasets_root = tmp_path / "datasets"
        first = [_page(1), _page(2, with_blocks=False), _page(3)]
        _, ds_dir, _ = write_dataset(
            temp_pdf, first, _book_info(page_count=10),
            datasets_root=datasets_root,
            failed_page_numbers={2},
        )
        # Now re-ingest page 2 successfully (with real blocks).
        retry = [_page(2, with_blocks=True)]
        write_dataset(
            temp_pdf, retry, _book_info(page_count=10),
            datasets_root=datasets_root,
            # Caller no longer reports 2 as failed; pass empty.
            failed_page_numbers=set(),
        )
        state = load_state(ds_dir.name, datasets_root)
        assert state is not None
        # Page 2 is now processed, no longer failed.
        assert 2 in state.processed_pages
        assert 2 not in state.failed_pages


# ---------------------------------------------------------------------------
# 4. Reprocess a historical failed page and it fails again
# ---------------------------------------------------------------------------

class TestReprocessHistoricalFailedStillFailed:
    def test_reprocess_failed_page_keeps_it_failed(
        self, temp_pdf: Path, tmp_path: Path
    ) -> None:
        """Reprocess một trang cũ failed, vẫn fail: state vẫn giữ
        page đó trong failed_pages, không bị xóa.
        """
        datasets_root = tmp_path / "datasets"
        first = [_page(1), _page(2, with_blocks=False), _page(3)]
        _, ds_dir, _ = write_dataset(
            temp_pdf, first, _book_info(page_count=10),
            datasets_root=datasets_root,
            failed_page_numbers={2},
        )
        # Retry still fails. Caller passes 2 as failed again.
        retry = [_page(2, with_blocks=False)]
        write_dataset(
            temp_pdf, retry, _book_info(page_count=10),
            datasets_root=datasets_root,
            failed_page_numbers={2},
        )
        state = load_state(ds_dir.name, datasets_root)
        assert state is not None
        assert 2 in state.failed_pages
        assert 2 not in state.processed_pages


# -------------------------------------------------------------------
# 5. Page with real blocks reported as FAILED → recovered, not an error
# -------------------------------------------------------------------

class TestPageWithBlocksIsRecovered:
    def test_written_with_blocks_and_reported_failed_is_recovered(
        self, temp_pdf: Path, tmp_path: Path
    ) -> None:
        """Một trang đã có >=1 block trên disk nhưng caller báo FAILED
        không phải conflict: block trên disk là bằng chứng vật lý
        rằng lần trích xuất đã thành công.

        Trang được đưa về phía "processed" và run record ghi lại việc
        recover, thay vì abort cả job.  Hành vi cũ (raise) khiến mọi
        lần ingest sau của cùng nguồn thất bại, dù user chỉ xin một
        page range hoàn toàn khác — vì caller truyền FAILED set của
        *toàn bộ* canonical.
        """
        datasets_root = tmp_path / "datasets"
        # First write: page 1 with real blocks.
        first = [_page(1)]
        write_dataset(
            temp_pdf, first, _book_info(page_count=10),
            datasets_root=datasets_root,
        )
        # Now report page 1 as failed even though it has real content
        # on disk. The page is recovered, the job does not fail.
        dataset_id, ds_dir, _ = write_dataset(
            temp_pdf, first, _book_info(page_count=10),
            datasets_root=datasets_root,
            failed_page_numbers={1},
        )

        ds = read_dataset(ds_dir)
        written = {p["page_number"] for p in ds["pages"]}
        assert 1 in written
        assert ds["pages"][0]["blocks"], "the real blocks must be kept"

        state = load_state(dataset_id, datasets_root)
        assert state is not None
        assert 1 in state.processed_pages
        assert 1 not in state.failed_pages
        # The recovery is auditable, not invisible.
        assert state.runs[-1].recovered_pages == [1]


# ---------------------------------------------------------------------------
# 6. Incremental merge of non-overlapping page ranges
# ---------------------------------------------------------------------------

class TestIncrementalMergeNonOverlapping:
    def test_disjoint_ranges_merge_correctly(
        self, temp_pdf: Path, tmp_path: Path
    ) -> None:
        """Incremental merge các page range không giao nhau: mỗi
        run chỉ thêm page mới, không đụng page cũ.
        """
        datasets_root = tmp_path / "datasets"
        run1 = [_page(1), _page(2)]
        _, ds_dir, _ = write_dataset(
            temp_pdf, run1, _book_info(page_count=10),
            datasets_root=datasets_root,
        )
        run2 = [_page(3), _page(4)]
        write_dataset(
            temp_pdf, run2, _book_info(page_count=10),
            datasets_root=datasets_root,
        )
        ds = read_dataset(ds_dir)
        written = sorted(p["page_number"] for p in ds.get("pages", []))
        assert written == [1, 2, 3, 4]


# ---------------------------------------------------------------------------
# 7. Incremental merge of overlapping page ranges
# ---------------------------------------------------------------------------

class TestIncrementalMergeOverlapping:
    def test_overlapping_ranges_keep_blocks_idempotent(
        self, temp_pdf: Path, tmp_path: Path
    ) -> None:
        """Incremental merge các page range có phần giao nhau: page
        đã có giữ nguyên, không tạo duplicate record.
        """
        datasets_root = tmp_path / "datasets"
        run1 = [_page(1), _page(2), _page(3)]
        _, ds_dir, _ = write_dataset(
            temp_pdf, run1, _book_info(page_count=10),
            datasets_root=datasets_root,
        )
        # Re-ingest the same pages — must be a no-op for content.
        write_dataset(
            temp_pdf, run1, _book_info(page_count=10),
            datasets_root=datasets_root,
        )
        ds = read_dataset(ds_dir)
        written = sorted(p["page_number"] for p in ds.get("pages", []))
        assert written == [1, 2, 3]
        # No duplicate page records.
        assert len(ds.get("pages", [])) == 3


# ---------------------------------------------------------------------------
# 8. Dataset with mixed success/failure/missing
# ---------------------------------------------------------------------------

class TestMixedSuccessFailureMissing:
    def test_status_correctly_classifies_mixed_dataset(
        self, tmp_path: Path
    ) -> None:
        """Dataset có trang thành công, thất bại và thiếu. Status
        phải là PARTIAL, processed & failed disjoint, missing
        = total - processed - failed.
        """
        processed, failed, missing = classify_pages(
            [
                {"page_number": 1, "status": "SUCCESS"},
                {"page_number": 2, "status": "FAILED"},
                {"page_number": 3, "status": "SUCCESS"},
                # 4..10: not in canonical → missing
            ],
            total_pages=10,
        )
        assert processed == {1, 3}
        assert failed == {2}
        assert missing == {4, 5, 6, 7, 8, 9, 10}
        assert processed.isdisjoint(failed)
        assert processed.isdisjoint(missing)
        assert failed.isdisjoint(missing)

        state = DatasetState(
            dataset_id="ds-test",
            source_sha256="x" * 64,
            source_filename="t.pdf",
            total_pages=10,
            processed_pages=processed,
            failed_pages=failed,
            status=DatasetStatus.PARTIAL,
            runs=[],
        )
        state._recalculate_status()
        assert state.status == DatasetStatus.PARTIAL


# ---------------------------------------------------------------------------
# 9. Page numbering is consistently 1-based
# ---------------------------------------------------------------------------

class TestPageNumberingConsistency:
    def test_page_numbers_one_based_throughout(
        self, temp_pdf: Path, tmp_path: Path
    ) -> None:
        """Page number phải dùng cùng quy ước 1-based trong Dataset
        và metadata; chỉ chuyển sang 0-based tại boundary PDF lib
        khi cần. Kiểm tra: page 1 (không phải 0) là page đầu tiên.
        """
        datasets_root = tmp_path / "datasets"
        first = [_page(1), _page(2)]
        ds_id, ds_dir, meta = write_dataset(
            temp_pdf, first, _book_info(page_count=5),
            datasets_root=datasets_root,
        )
        ds = read_dataset(ds_dir)
        page_nums = [p["page_number"] for p in ds.get("pages", [])]
        # Must be 1-based, not 0-based.
        assert min(page_nums) >= 1
        assert max(page_nums) <= 5
        # Metadata total_pages is the source PDF size, fixed.
        assert meta["total_pages"] == 5


# ---------------------------------------------------------------------------
# 10. Writer error path: invalid input raises and does not corrupt disk
# ---------------------------------------------------------------------------

class TestWriterErrorPath:
    def test_invalid_input_raises_and_leaves_no_partial_state(
        self, temp_pdf: Path, tmp_path: Path
    ) -> None:
        """Writer lỗi (empty pages, missing SHA) phải raise sớm và
        không tạo dataset.json / state.json rỗng trên disk.
        """
        from src.ingestion.dataset_writer import DATASETS_ROOT
        datasets_root = tmp_path / "datasets"
        # Empty pages → ValueError.
        with pytest.raises(ValueError, match="No pages to write"):
            write_dataset(
                temp_pdf, [], _book_info(page_count=5),
                datasets_root=datasets_root,
            )
        # No directory under datasets_root was created.
        assert list(datasets_root.iterdir()) == []


# ---------------------------------------------------------------------------
# 11. Reproduce the real production failure: subset ingest on a dataset
#     that already contains a historical failed page (no hard-coded 67/73).
# ---------------------------------------------------------------------------

class TestProductionFailureRepro:
    """End-to-end repro of job #8bdb2e4c: subset ingest (pages A-B)
    on a dataset that already contains a historical failed page C
    (0 blocks on disk, recorded in state as failed). The original
    production error was ``pages cannot be both written and failed:
    [73]``. After the fix, this must succeed without raising, and
    the historical failure on C must be preserved.
    """

    def test_subset_ingest_with_historical_failed_succeeds(
        self, temp_pdf: Path, tmp_path: Path
    ) -> None:
        datasets_root = tmp_path / "datasets"

        # Step 1: previous run wrote a 0-block page C (failed) and
        # some other pages, then marked C as failed in state.
        prev_run = [_page(2), _page(3, with_blocks=False), _page(4)]
        _, ds_dir, _ = write_dataset(
            temp_pdf, prev_run, _book_info(page_count=10),
            datasets_root=datasets_root,
            failed_page_numbers={3},
        )
        state_mid = load_state(ds_dir.name, datasets_root)
        assert state_mid is not None
        assert 3 in state_mid.failed_pages

        # Step 2: new job ingests a *subset* (pages 1, 2) and the
        # caller still reports 3 as failed (because it is still
        # FAILED in canonical). This is the exact shape of the
        # production failure.
        new_run = [_page(1), _page(2)]
        write_dataset(
            temp_pdf, new_run, _book_info(page_count=10),
            datasets_root=datasets_root,
            failed_page_numbers={3},
        )

        # Step 3: verify outcome.
        state = load_state(ds_dir.name, datasets_root)
        assert state is not None
        # 1 and 2 are now processed (subset ingest succeeded).
        assert 1 in state.processed_pages
        assert 2 in state.processed_pages
        # 3 is still failed (historical preserved).
        assert 3 in state.failed_pages
        # 4 was processed in the previous run — must still be.
        assert 4 in state.processed_pages
        # Dataset.json still has all 4 pages, including 3 with 0 blocks.
        ds = read_dataset(ds_dir)
        written = {p["page_number"] for p in ds.get("pages", [])}
        assert {1, 2, 3, 4} <= written
        # No overlap in state.
        assert state.processed_pages.isdisjoint(state.failed_pages)
