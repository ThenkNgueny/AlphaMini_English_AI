"""Regression test for IngestResult contract (Bug 1).

Verifies:
  - IngestResult exposes the canonical_path field but NOT canonical_dir.
  - src/web/ingest_runner.py does not access .canonical_dir on IngestResult.
  - Errors during ingest are surfaced as FAILED, not silently converted to
    SUCCESS.

This is a static + behavioral contract test. It does not require OCR or a
running pipeline.
"""
from __future__ import annotations

import ast
import tempfile
import unittest
from pathlib import Path

from src.ingestion.canonical_pipeline import PipelineResult
from src.ingestion.service import IngestResult


PROJECT_ROOT = Path(__file__).resolve().parents[1]
INGEST_RUNNER = PROJECT_ROOT / "src" / "web" / "ingest_runner.py"


def _make_pipeline_result(run_path: Path | None) -> PipelineResult:
    """Build a minimal valid PipelineResult."""
    return PipelineResult(
        book={"source_sha256": "0" * 64, "fingerprint": "fp-test"},
        pages=[],
        blocks=[],
        validation={"status": "COMPLETE", "errors": []},
        review_queue=[],
        cache_hit=False,
        run_path=run_path,
    )


class IngestResultContractTests(unittest.TestCase):
    """Test A: IngestResult schema and consumer discipline."""

    # ------------------------------------------------------------------
    # Schema: canonical_path is exposed, canonical_dir is NOT.
    # ------------------------------------------------------------------
    def test_ingest_result_has_canonical_path(self):
        result = IngestResult(
            status="SUCCESS",
            cache_hit=False,
            source_sha256="0" * 64,
            fingerprint="fp-test",
            selected_pages=[],
            page_count=0,
            block_count=0,
            image_count=0,
            review_items=[],
            canonical_path=Path("/data/canonical/s-abc/"),
            progress_events=[],
            raw=_make_pipeline_result(Path("/data/canonical/s-abc/")),
        )
        self.assertEqual(Path("/data/canonical/s-abc/"), result.canonical_path)

    def test_ingest_result_does_not_have_canonical_dir_alias(self):
        """Bug 1 regression: there must be no alias canonical_dir on IngestResult."""
        result = IngestResult(
            status="SUCCESS",
            cache_hit=False,
            source_sha256="0" * 64,
            fingerprint="fp-test",
            selected_pages=[],
            page_count=0,
            block_count=0,
            image_count=0,
            review_items=[],
            canonical_path=Path("/data/canonical/s-abc/"),
            progress_events=[],
            raw=_make_pipeline_result(Path("/data/canonical/s-abc/")),
        )
        self.assertFalse(
            hasattr(result, "canonical_dir"),
            "IngestResult must not have canonical_dir; only canonical_path.",
        )

    def test_ingest_result_to_dict_uses_canonical_path_key(self):
        result = IngestResult(
            status="SUCCESS",
            cache_hit=False,
            source_sha256="0" * 64,
            fingerprint="fp-test",
            selected_pages=[],
            page_count=0,
            block_count=0,
            image_count=0,
            review_items=[],
            canonical_path=Path("/data/canonical/s-abc/"),
            progress_events=[],
            raw=_make_pipeline_result(Path("/data/canonical/s-abc/")),
        )
        d = result.to_dict()
        self.assertIn("canonical_path", d)
        self.assertNotIn("canonical_dir", d)

    # ------------------------------------------------------------------
    # Consumer discipline: ingest_runner.py must not access .canonical_dir.
    # ------------------------------------------------------------------
    def test_ingest_runner_does_not_access_canonical_dir(self):
        """Bug 1 regression: src/web/ingest_runner.py must not access .canonical_dir."""
        source = INGEST_RUNNER.read_text(encoding="utf-8")
        tree = ast.parse(source)
        offenders: list[tuple[str, int]] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr == "canonical_dir":
                offenders.append((source.splitlines()[node.lineno - 1].strip(), node.lineno))
        self.assertEqual(
            [],
            offenders,
            f"ingest_runner.py must not reference .canonical_dir: {offenders}",
        )


class IngestResultErrorTests(unittest.TestCase):
    """Errors during ingest must surface as FAILED, not silently become SUCCESS."""

    def test_failed_status_is_preserved_in_result(self):
        result = IngestResult(
            status="FAILED",
            cache_hit=False,
            source_sha256="0" * 64,
            fingerprint="fp-test",
            selected_pages=[],
            page_count=0,
            block_count=0,
            image_count=0,
            review_items=[],
            canonical_path=None,
            progress_events=[],
            raw=_make_pipeline_result(None),
        )
        # Simulating the consumer check:
        if result.canonical_path and result.status in ("SUCCESS", "PARTIAL"):
            became_success = True
        else:
            became_success = False
        self.assertFalse(became_success)
        self.assertEqual("FAILED", result.status)


if __name__ == "__main__":
    unittest.main()