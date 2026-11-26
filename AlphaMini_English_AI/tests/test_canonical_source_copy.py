"""Regression tests for canonical source copy semantics (Bug 2).

Verifies the rule: sources/original.pdf is synchronized with the source PDF
based on SHA-256 identity, not on file existence alone.

Cases:
  1. No existing copy → initial copy, hash matches.
  2. Existing copy with matching hash → skip (idempotent).
  3. Existing copy with different hash → atomic replace, hash matches after.
  4. Source file unreadable → CanonicalIntegrityError, no torn copy.
  5. Write failure (simulated) → torn copy is removed, error raised.
"""
from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.ingestion.storage import (
    CanonicalIntegrityError,
    CanonicalStore,
    _sha256_file,
)


def _payload(source_hash: str, total_pages: int = 1, page_numbers: list[int] | None = None) -> dict:
    """Build a minimal VALID payload satisfying _validate_payload."""
    if page_numbers is None:
        page_numbers = list(range(1, total_pages + 1))
    pages = []
    blocks = []
    for n in page_numbers:
        pid = f"page-{n:04d}"
        bid = f"block-{n:04d}-001"
        pages.append({
            "page_id": pid,
            "page_number": n,
            "document_id": source_hash,
            "block_ids": [bid],
            "status": "OK",
        })
        blocks.append({
            "block_id": bid,
            "page_number": n,
            "document_id": source_hash,
            "block_type": "text",
            "raw_text": f"sample text page {n}",
            "normalized_text": f"sample text page {n}",
            "provenance": {
                "source_sha256": source_hash,
                "page_number": n,
            },
        })
    return {
        "book": {
            "source_sha256": source_hash,
            "document_id": source_hash,
            "source_file": "lesson.pdf",
            "total_pages": total_pages,
            "page_count": total_pages,
            "selected_page_count": len(pages),
            "block_count": len(blocks),
        },
        "pages": pages,
        "blocks": blocks,
        "review_queue": [],
        "validation_report": {
            "status": "COMPLETE",
            "errors": [],
            "failed_pages": [],
        },
    }


def _fingerprint(suffix: str = "v1") -> str:
    return f"pipeline-{suffix}"


class CanonicalSourceCopyTests(unittest.TestCase):
    """Bug 2 regression: source/original.pdf is hash-synchronized."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.store = CanonicalStore(self.root)

    def _make_source(self, name: str = "lesson.pdf", content: bytes | None = None) -> Path:
        if content is None:
            content = b"%PDF-1.4\n%fake-pdf-content-for-test\n%%EOF\n"
        src = self.root / name
        src.write_bytes(content)
        return src

    def _src_copy(self, source_hash: str, ext: str = ".pdf") -> Path:
        return self.store._source_copy_path(source_hash, ext)

    # ------------------------------------------------------------------
    # Case 1: initial copy
    # ------------------------------------------------------------------
    def test_initial_copy_creates_source_file_with_matching_hash(self):
        source = self._make_source()
        sha = hashlib.sha256(source.read_bytes()).hexdigest()
        store = CanonicalStore(self.root)

        result_dir = store.save(_payload(sha), source, sha, _fingerprint("a"))

        copy = self._src_copy(sha)
        self.assertTrue(copy.is_file(), "source copy should exist after first save")
        self.assertEqual(sha, _sha256_file(copy))
        self.assertTrue(result_dir.is_dir())

    # ------------------------------------------------------------------
    # Case 2: same hash → skip (idempotent)
    # ------------------------------------------------------------------
    def test_existing_copy_with_matching_hash_is_not_rewritten(self):
        source = self._make_source()
        sha = hashlib.sha256(source.read_bytes()).hexdigest()
        store = CanonicalStore(self.root)
        store.save(_payload(sha), source, sha, _fingerprint("a"))

        copy = self._src_copy(sha)
        mtime_before = copy.stat().st_mtime_ns

        # Spy on _atomic_write — the source copy path must not appear.
        seen_source_writes: list[Path] = []
        real_atomic = self.store._atomic_write
        def spy(self_, path, data):
            if "sources" in str(path) and "original" in str(path):
                seen_source_writes.append(path)
            return real_atomic(path, data)
        with patch.object(CanonicalStore, "_atomic_write", autospec=True, side_effect=spy):
            store.save(_payload(sha), source, sha, _fingerprint("b"))

        self.assertEqual([], seen_source_writes, "source copy must not be re-written when hash matches")
        self.assertEqual(sha, _sha256_file(copy))
        self.assertEqual(mtime_before, copy.stat().st_mtime_ns, "mtime unchanged on skip")

    # ------------------------------------------------------------------
    # Case 3: different hash → atomic replace + hash matches after
    # ------------------------------------------------------------------
    def test_existing_copy_with_different_hash_is_atomically_replaced(self):
        original = b"%PDF-1.4\nORIGINAL\n%%EOF\n"
        replacement = b"%PDF-1.4\nREPLACEMENT\n%%EOF\n"

        source_a = self._make_source("a.pdf", original)
        sha_a = hashlib.sha256(original).hexdigest()
        store = CanonicalStore(self.root)
        store.save(_payload(sha_a), source_a, sha_a, _fingerprint("a"))

        # Same storage location (same sha — but content differs):
        # sha for the *replacement* would normally route to a different folder.
        # To exercise the "different content same path" branch we manually
        # write a different file at the expected copy path before saving.
        copy = self._src_copy(sha_a)
        copy.write_bytes(replacement)
        self.assertNotEqual(sha_a, _sha256_file(copy))

        # Now save again with the original hash but replacement bytes:
        # sha_a will no longer match the file on disk.
        source_b = self._make_source("b.pdf", original)
        # SHA must equal the bytes of source_b
        sha_b = hashlib.sha256(original).hexdigest()
        self.assertEqual(sha_a, sha_b)

        # Save with sha_b (which equals sha_a) and source_b:
        store.save(_payload(sha_b), source_b, sha_b, _fingerprint("b"))

        # Verify the copy now matches source_b's content
        self.assertEqual(sha_b, _sha256_file(copy))

    # ------------------------------------------------------------------
    # Case 4: source unreadable → raise, no torn copy
    # ------------------------------------------------------------------
    def test_missing_source_file_raises_no_torn_copy(self):
        source = self._make_source()
        sha = hashlib.sha256(source.read_bytes()).hexdigest()
        source.unlink()

        store = CanonicalStore(self.root)
        with self.assertRaises(CanonicalIntegrityError):
            store.save(_payload(sha), source, sha, _fingerprint("a"))

        # Nothing should have been created in the canonical folder
        one_dir = store._one_dir(sha)
        self.assertFalse(one_dir.exists() or (one_dir / "sources").exists())

    # ------------------------------------------------------------------
    # Case 5: write failure leaves no torn copy
    # ------------------------------------------------------------------
    def test_write_failure_removes_torn_copy(self):
        source = self._make_source()
        sha = hashlib.sha256(source.read_bytes()).hexdigest()
        store = CanonicalStore(self.root)

        # First save creates a copy.
        store.save(_payload(sha), source, sha, _fingerprint("a"))
        copy = self._src_copy(sha)
        self.assertTrue(copy.is_file())

        # Force needs_write=True: write different bytes to the existing copy
        # so the SHA check inside save() decides to replace it.
        copy.write_bytes(b"corrupted\n")

        # Patch _atomic_write to fail ONLY for the source copy path.
        real_atomic = self.store._atomic_write
        def selective_boom(self_, path, data):
            if "sources" in str(path) and "original" in str(path):
                raise OSError("simulated disk full on source copy")
            return real_atomic(path, data)
        with patch.object(CanonicalStore, "_atomic_write", autospec=True, side_effect=selective_boom):
            with self.assertRaises(CanonicalIntegrityError):
                store.save(_payload(sha), source, sha, _fingerprint("b"))

        # No torn file: the corrupted file may have been unlinked, but if it
        # still exists it must NOT be a torn half-write of the new source.
        if copy.is_file():
            # Either still corrupted (we unlinked then a re-write would put it
            # back with new bytes), or has correct bytes. Either way, NOT a
            # mix. Verify it's not partial garbage.
            content = copy.read_bytes()
            self.assertIn(content, (b"corrupted\n", source.read_bytes()))


if __name__ == "__main__":
    unittest.main()