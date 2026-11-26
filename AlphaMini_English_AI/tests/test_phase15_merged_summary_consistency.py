"""Phase 15 — merged canonical summary must describe the merged content.

PHASE 14 đã gỡ mâu thuẫn ở *page records* (một trang có block thật thì
không được là ``FAILED``).  Nhưng phần *summary* mô tả chúng —
``book.block_count`` và ``validation_report`` — vẫn được copy nguyên
từ run ghi canonical **đầu tiên**.  Sau nhiều lần ingest tăng dần,
canonical trên đĩa mô tả một run không còn tồn tại:

* ``book.block_count`` chỉ đếm block của run đầu;
* ``validation_report.page_count`` / ``block_count`` cũng cũ;
* ``validation_report.failed_pages`` bỏ sót trang FAILED của các run
  sau, và ``validation_report.status`` vẫn là ``COMPLETE``.

Hệ quả: một canonical có trang ``FAILED`` vẫn tự quảng bá là
``COMPLETE`` + ``reusable``.  ``src.canonical.service.load_payload``
từ chối canonical không ``COMPLETE``, còn ``reusable`` là cờ cho
phép tái dùng payload — nên một canonical đã tích lũy lỗi vẫn được
tái sử dụng như thể nó sạch.

Bộ test này khóa lại hành vi đúng: **summary phải mô tả nội dung
đã merge**, và verdict phải dùng *đúng một* quy tắc
(``build_validation``) để không có hai bản copy của logic.
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from src.ingestion.models import build_validation
from src.ingestion.storage import (
    CanonicalIntegrityError,
    CanonicalStore,
    _recompute_merged_summary,
    _reconcile_page_records,
)


# ----------------------------------------------------------------------
# Fixtures
# ----------------------------------------------------------------------

SHA = "a" * 64


def _page(number: int, *, status: str = "SUCCESS", blocks: int = 1) -> dict:
    return {
        "page_id": f"page-{number:04d}",
        "document_id": SHA,
        "page_number": number,
        "status": status,
        "block_ids": [f"b{number}-{i}" for i in range(blocks)],
        "warnings": [],
    }


def _block(number: int, index: int) -> dict:
    return {
        "block_id": f"b{number}-{index}",
        "document_id": SHA,
        "page_number": number,
        "block_type": "TextBlock",
        "raw_text": f"text {number}/{index}",
        "normalized_text": f"text {number}/{index}",
        "provenance": {"source_sha256": SHA, "page_number": number},
    }


def _payload(pages: list[dict], blocks: list[dict], *, total_pages: int = 80) -> dict:
    """A payload that satisfies the single-run contract of _validate_payload.

    The validation report is built with the very same rule the pipeline
    uses (:func:`build_validation`), so the fixture is a payload the
    store would really accept — a report that says ``COMPLETE`` while
    a page is ``FAILED`` is rejected by the single-run contract.
    """
    book = {
        "document_id": SHA,
        "source_sha256": SHA,
        "source_file": "lesson.pdf",
        "page_count": total_pages,
        "selected_page_count": len(pages),
        "block_count": len(blocks),
        "status": "FAILED" if any(p.get("status") == "FAILED" for p in pages) else "SUCCESS",
    }
    report, review = build_validation(book, pages, blocks)
    return {
        "book": book,
        "pages": pages,
        "blocks": blocks,
        "review_queue": review,
        "validation_report": report,
    }


# ----------------------------------------------------------------------
# 1. The unit of behaviour: _recompute_merged_summary
# ----------------------------------------------------------------------


class TestRecomputeMergedSummary:
    def test_counters_describe_the_merged_content(self):
        merged = _payload(
            [_page(1, blocks=2), _page(2, blocks=3)],
            [_block(1, 0), _block(1, 1), _block(2, 0), _block(2, 1), _block(2, 2)],
        )
        # Stale summary of an earlier run that only had 1 page / 1 block.
        merged["validation_report"]["page_count"] = 1
        merged["validation_report"]["block_count"] = 1
        merged["book"]["block_count"] = 1

        _recompute_merged_summary(merged, merged)

        assert merged["validation_report"]["page_count"] == 2
        assert merged["validation_report"]["block_count"] == 5
        assert merged["book"]["block_count"] == 5

    def test_failed_page_makes_the_merged_verdict_failed(self):
        merged = _payload(
            [_page(1), _page(2, status="FAILED", blocks=0)],
            [_block(1, 0)],
        )
        # The stale report still claims the run was complete.
        merged["validation_report"]["status"] = "COMPLETE"
        merged["validation_report"]["reusable"] = True

        _recompute_merged_summary(merged, merged)

        report = merged["validation_report"]
        assert report["status"] == "FAILED"
        assert report["failed_pages"] == [2]
        assert report["reusable"] is False
        assert report["valid"] is False

    def test_a_clean_merge_stays_complete_and_reusable(self):
        merged = _payload([_page(1), _page(2)], [_block(1, 0), _block(2, 0)])
        _recompute_merged_summary(merged, merged)

        report = merged["validation_report"]
        assert report["status"] == "COMPLETE"
        assert report["reusable"] is True
        assert report["failed_pages"] == []

    def test_verdict_uses_the_same_rule_as_a_single_run(self):
        """Không được có hai bản copy của luật verdict."""
        merged = _payload(
            [_page(1), _page(2, status="FAILED", blocks=0)],
            [_block(1, 0)],
        )
        _recompute_merged_summary(merged, merged)

        expected, _review = build_validation(
            merged["book"], merged["pages"], merged["blocks"]
        )
        for key in ("status", "valid", "reusable", "failed_pages", "page_count", "block_count"):
            assert merged["validation_report"][key] == expected[key], (
                f"the merged verdict for {key!r} drifted from build_validation"
            )

    def test_a_partial_run_keeps_the_partial_verdict(self):
        """Run bị ngắt (PARTIAL) ⇒ canonical đã merge cũng không hoàn tất."""
        merged = _payload([_page(1)], [_block(1, 0)])
        incoming = _payload([_page(1)], [_block(1, 0)])
        incoming["validation_report"]["status"] = "PARTIAL"

        _recompute_merged_summary(merged, incoming)

        assert merged["validation_report"]["status"] == "PARTIAL"
        assert merged["validation_report"]["reusable"] is False

    def test_review_count_is_the_merged_queue_length(self):
        merged = _payload([_page(1)], [_block(1, 0)])
        merged["review_queue"] = [{"reason": "x"}, {"reason": "y"}]
        _recompute_merged_summary(merged, merged)
        assert merged["validation_report"]["review_count"] == 2

    def test_is_idempotent(self):
        merged = _payload(
            [_page(1), _page(2, status="FAILED", blocks=0)],
            [_block(1, 0)],
        )
        _recompute_merged_summary(merged, merged)
        first = json.dumps(merged["validation_report"], sort_keys=True)
        _recompute_merged_summary(merged, merged)
        assert json.dumps(merged["validation_report"], sort_keys=True) == first


# ----------------------------------------------------------------------
# 2. End-to-end through CanonicalStore.save()
# ----------------------------------------------------------------------


class TestStoreMergedSummary:
    def _store(self, tmp: Path) -> CanonicalStore:
        return CanonicalStore(tmp / "canonical")

    def _source(self, tmp: Path) -> Path:
        source = tmp / "lesson.pdf"
        source.write_bytes(b"%PDF-1.4\n%fake\n%%EOF\n")
        return source

    def test_incremental_save_refreshes_the_summary(self, tmp_path):
        import hashlib

        source = self._source(tmp_path)
        source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
        store = self._store(tmp_path)

        first = _payload([_page(1), _page(2)], [_block(1, 0), _block(2, 0)])
        first["book"]["source_sha256"] = source_hash
        first["book"]["document_id"] = source_hash
        for page in first["pages"]:
            page["document_id"] = source_hash
        for block in first["blocks"]:
            block["document_id"] = source_hash
            block["provenance"]["source_sha256"] = source_hash
        store.save(first, source, source_hash, "fp-one")

        # Second run: another page, and one page that failed.
        second = _payload(
            [_page(3), _page(4, status="FAILED", blocks=0)],
            [_block(3, 0)],
        )
        second["book"]["source_sha256"] = source_hash
        second["book"]["document_id"] = source_hash
        for page in second["pages"]:
            page["document_id"] = source_hash
        for block in second["blocks"]:
            block["document_id"] = source_hash
            block["provenance"]["source_sha256"] = source_hash
        store.save(second, source, source_hash, "fp-two")

        saved = json.loads(
            (tmp_path / "canonical" / f"s-{source_hash[:32]}" / "canonical.json").read_text(
                encoding="utf-8"
            )
        )
        report = saved["validation_report"]
        assert report["page_count"] == 4
        # The merged content holds 3 blocks: two from the first run
        # (pages 1 and 2) and one from the second run (page 3).  The
        # summary must describe the *merged* content — counting only
        # the last run's block would be exactly the staleness this
        # test exists to catch.
        assert report["block_count"] == 3
        assert report["failed_pages"] == [4]
        assert report["status"] == "FAILED"
        assert report["reusable"] is False
        assert saved["book"]["block_count"] == 3

    def test_the_saved_canonical_has_no_self_contradiction(self, tmp_path):
        """Canonical đã merge phải tự nhất quán — page record và summary."""
        import hashlib

        source = self._source(tmp_path)
        source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
        store = self._store(tmp_path)

        def _adapt(payload: dict) -> dict:
            payload["book"]["source_sha256"] = source_hash
            payload["book"]["document_id"] = source_hash
            for page in payload["pages"]:
                page["document_id"] = source_hash
            for block in payload["blocks"]:
                block["document_id"] = source_hash
                block["provenance"]["source_sha256"] = source_hash
            return payload

        store.save(
            _adapt(_payload([_page(1), _page(2)], [_block(1, 0), _block(2, 0)])),
            source,
            source_hash,
            "fp-one",
        )
        store.save(
            _adapt(_payload([_page(3, status="FAILED", blocks=0)], [])),
            source,
            source_hash,
            "fp-two",
        )

        saved = json.loads(
            (tmp_path / "canonical" / f"s-{source_hash[:32]}" / "canonical.json").read_text(
                encoding="utf-8"
            )
        )
        owned = {}
        for block in saved["blocks"]:
            owned.setdefault(block["page_number"], []).append(block["block_id"])
        reconciled = _reconcile_page_records(saved["pages"], owned)
        for page in reconciled:
            if page["status"] == "FAILED":
                assert not owned.get(page["page_number"]), (
                    "a FAILED page must not own blocks"
                )
        report = saved["validation_report"]
        assert report["failed_pages"] == [
            p["page_number"] for p in reconciled if p["status"] == "FAILED"
        ]

    def test_the_summary_of_a_fresh_canonical_is_untouched(self, tmp_path):
        """Một canonical mới (chưa merge) không bị đổi verdict."""
        import hashlib

        source = self._source(tmp_path)
        source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
        store = self._store(tmp_path)
        payload = _payload([_page(1)], [_block(1, 0)])
        payload["book"]["source_sha256"] = source_hash
        payload["book"]["document_id"] = source_hash
        payload["pages"][0]["document_id"] = source_hash
        payload["blocks"][0]["document_id"] = source_hash
        payload["blocks"][0]["provenance"]["source_sha256"] = source_hash

        store.save(payload, source, source_hash, "fp-one")
        saved = json.loads(
            (tmp_path / "canonical" / f"s-{source_hash[:32]}" / "canonical.json").read_text(
                encoding="utf-8"
            )
        )
        assert saved["validation_report"]["status"] == "COMPLETE"
        assert saved["validation_report"]["reusable"] is True
        assert saved["validation_report"]["page_count"] == 1


# ----------------------------------------------------------------------
# 3. The invariant on the real data
# ----------------------------------------------------------------------


class TestRealCanonicalData:
    """Canonical trên đĩa không được tự mâu thuẫn với chính nó."""

    def _canonicals(self) -> list[Path]:
        root = Path("data/canonical")
        if not root.is_dir():
            return []
        return sorted(root.glob("*/canonical.json"))

    def test_no_canonical_contradicts_itself(self):
        offenders = []
        for path in self._canonicals():
            data = json.loads(path.read_text(encoding="utf-8"))
            pages = data.get("pages") or []
            blocks = data.get("blocks") or []
            report = data.get("validation_report") or {}

            owned: dict[int, int] = {}
            for block in blocks:
                owned[block["page_number"]] = owned.get(block["page_number"], 0) + 1

            failed = sorted(p["page_number"] for p in pages if p.get("status") == "FAILED")
            for pn in failed:
                if owned.get(pn):
                    offenders.append(f"{path.parent.name}: page {pn} FAILED but owns blocks")
            if report.get("failed_pages") is not None and sorted(
                report.get("failed_pages") or []
            ) != failed:
                offenders.append(
                    f"{path.parent.name}: report.failed_pages="
                    f"{report.get('failed_pages')} != {failed}"
                )
            if report.get("page_count") is not None and report["page_count"] != len(pages):
                offenders.append(
                    f"{path.parent.name}: report.page_count={report['page_count']} "
                    f"!= {len(pages)}"
                )
            if report.get("block_count") is not None and report["block_count"] != len(blocks):
                offenders.append(
                    f"{path.parent.name}: report.block_count={report['block_count']} "
                    f"!= {len(blocks)}"
                )
            if failed and report.get("status") == "COMPLETE":
                offenders.append(
                    f"{path.parent.name}: report says COMPLETE while {failed} failed"
                )

        assert not offenders, "canonical self-contradiction:\n" + "\n".join(offenders)
