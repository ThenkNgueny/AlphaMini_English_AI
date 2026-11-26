"""Regression tests for the Dataset identity invariant.

The invariant
-------------
**One logical source PDF = one stable Dataset identity.**

The identity is derived from the SHA-256 of the source bytes and from
nothing else.  The page range, the job id, the upload id, the
timestamp and the file name are *not* part of it.

The tests below cover the scenarios that motivated the fix:

A. Same PDF, same page range  -> same Dataset, no duplicate directory.
B. Same PDF, different ranges -> same Dataset, the earlier pages stay.
C. Same file name, different content -> different Datasets.
D. Concurrent identical uploads -> no duplicate Dataset.
E. Retry after a failed job -> the existing Dataset is reused.
F. Legacy directories -> no silent merge, conflicts are reported.

No test depends on a production PDF hash or on the number of the
Datasets that happen to exist on the machine: every fixture is
generated in a temporary directory.
"""
from __future__ import annotations

import hashlib
import json
import sys
import threading
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.ingestion.dataset_identity import (  # noqa: E402
    DatasetIdentityConflict,
    dataset_id_for_sha,
    find_dataset_by_sha,
    inventory_datasets,
    is_artifact_dir_name,
    is_dataset_dir_name,
    list_artifact_dirs,
    list_dataset_dirs,
    read_source_sha256,
    resolve_dataset,
)
from src.ingestion.dataset_state import load_state_sha  # noqa: E402
from src.ingestion.dataset_writer import (  # noqa: E402
    list_datasets,
    read_dataset,
    write_dataset,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _pdf_bytes(marker: bytes) -> bytes:
    """A minimal PDF-ish payload; only the bytes matter for identity."""
    return b"%PDF-1.7\n" + marker + b"\n%%EOF\n"


def _page(page_number: int, text: str = "Hello world") -> dict:
    return {
        "page_number": page_number,
        "blocks": [
            {
                "block_id": f"p{page_number}-b1",
                "type": "paragraph",
                "normalized_text": text,
                "reading_order": 1,
                "bbox": [10, 10, 100, 30],
            }
        ],
    }


def _book_info(sha: str, filename: str = "book.pdf", total_pages: int = 80) -> dict:
    return {
        "source_sha256": sha,
        "source_filename": filename,
        "source_file": filename,
        "total_pages": total_pages,
    }


class _DatasetFixture(unittest.TestCase):
    """A temporary datasets root with a real PDF file on disk."""

    def setUp(self) -> None:
        import tempfile

        self._tmp = tempfile.TemporaryDirectory(prefix="hermes-dsidentity-")
        self.root = Path(self._tmp.name)
        self.datasets_root = self.root / "datasets"
        self.pdf = self.root / "book.pdf"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write_pdf(self, data: bytes, name: str = "book.pdf") -> Path:
        path = self.root / name
        path.write_bytes(data)
        return path


# ---------------------------------------------------------------------------
# The identity rule itself
# ---------------------------------------------------------------------------


class DatasetIdRuleTest(unittest.TestCase):
    def test_the_id_depends_on_the_content_hash_only(self) -> None:
        sha = _sha(b"content")
        self.assertEqual(dataset_id_for_sha(sha), f"ds-{sha[:16]}")

    def test_the_id_is_stable_across_calls(self) -> None:
        sha = _sha(b"content")
        self.assertEqual(dataset_id_for_sha(sha), dataset_id_for_sha(sha))

    def test_different_content_gives_a_different_id(self) -> None:
        self.assertNotEqual(
            dataset_id_for_sha(_sha(b"a")),
            dataset_id_for_sha(_sha(b"b")),
        )

    def test_an_empty_hash_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            dataset_id_for_sha("")

    def test_a_non_hex_hash_stays_deterministic_and_safe(self) -> None:
        """A synthetic digest is sanitised, never rejected.

        The real pipeline always has a hex SHA-256; the sanitising keeps
        the name filesystem-safe for a synthetic input instead of
        failing the whole write.
        """
        first = dataset_id_for_sha("z" * 64)
        self.assertEqual(first, dataset_id_for_sha("z" * 64))
        self.assertTrue(is_dataset_dir_name(first))
        self.assertNotEqual(first, dataset_id_for_sha("y" * 64))

    def test_the_canonical_name_is_recognised(self) -> None:
        sha = _sha(b"content")
        self.assertTrue(is_dataset_dir_name(f"ds-{sha[:16]}"))
        self.assertFalse(is_dataset_dir_name(f"ds-{sha[:8]}"))
        self.assertFalse(is_dataset_dir_name("s-" + sha[:32]))

    def test_a_backup_is_recognised_as_an_artifact(self) -> None:
        sha = _sha(b"content")
        self.assertTrue(is_artifact_dir_name(f"ds-{sha[:16]}.backup-pre-fix"))
        self.assertTrue(is_artifact_dir_name(f"ds-{sha[:16]}.verify-run.bak"))
        self.assertFalse(is_artifact_dir_name(f"ds-{sha[:16]}"))


# ---------------------------------------------------------------------------
# Test A — same PDF, same page range
# ---------------------------------------------------------------------------


class SamePdfSameRangeTest(_DatasetFixture):
    def test_the_second_write_reuses_the_same_dataset(self) -> None:
        data = _pdf_bytes(b"same")
        sha = _sha(data)
        pdf = self.write_pdf(data)

        first_id, first_dir, _ = write_dataset(
            pdf, [_page(1)], _book_info(sha), self.datasets_root
        )
        second_id, second_dir, _ = write_dataset(
            pdf, [_page(1)], _book_info(sha), self.datasets_root
        )

        self.assertEqual(first_id, second_id)
        self.assertEqual(first_dir, second_dir)
        self.assertEqual(
            [p.name for p in self.datasets_root.iterdir() if p.is_dir()],
            [first_id],
            "a retry must not create a second Dataset directory",
        )

    def test_a_retry_creates_no_duplicate_record(self) -> None:
        data = _pdf_bytes(b"same")
        sha = _sha(data)
        pdf = self.write_pdf(data)

        _, path, _ = write_dataset(
            pdf, [_page(1)], _book_info(sha), self.datasets_root
        )
        _, path2, _ = write_dataset(
            pdf, [_page(1)], _book_info(sha), self.datasets_root
        )

        self.assertEqual(path, path2)
        dataset = read_dataset(path)
        self.assertEqual(len(dataset["pages"]), 1)
        block_ids = [b["block_id"] for p in dataset["pages"] for b in p["blocks"]]
        self.assertEqual(len(block_ids), len(set(block_ids)))

    def test_the_state_stays_in_the_canonical_dataset(self) -> None:
        data = _pdf_bytes(b"same")
        sha = _sha(data)
        pdf = self.write_pdf(data)

        write_dataset(pdf, [_page(1)], _book_info(sha), self.datasets_root)
        state = load_state_sha(self.datasets_root, sha)
        self.assertIsNotNone(state)
        self.assertEqual(state.dataset_id, dataset_id_for_sha(sha))


# ---------------------------------------------------------------------------
# Test B — same PDF, different page ranges
# ---------------------------------------------------------------------------


class SamePdfDifferentRangeTest(_DatasetFixture):
    def test_a_different_range_reuses_the_dataset_and_keeps_the_pages(self) -> None:
        data = _pdf_bytes(b"same")
        sha = _sha(data)
        pdf = self.write_pdf(data)

        first_id, first_dir, _ = write_dataset(
            pdf, [_page(35), _page(36)], _book_info(sha), self.datasets_root
        )
        second_id, second_dir, _ = write_dataset(
            pdf, [_page(67), _page(68)], _book_info(sha), self.datasets_root
        )

        self.assertEqual(first_id, second_id)
        self.assertEqual(first_dir, second_dir)
        self.assertEqual(
            [p.name for p in self.datasets_root.iterdir() if p.is_dir()],
            [first_id],
        )
        pages = sorted(p["page_number"] for p in read_dataset(second_dir)["pages"])
        self.assertEqual(pages, [35, 36, 67, 68])

    def test_the_page_range_does_not_enter_the_identity(self) -> None:
        data = _pdf_bytes(b"same")
        sha = _sha(data)
        pdf = self.write_pdf(data)

        id_a, _, _ = write_dataset(
            pdf, [_page(1)], _book_info(sha, "a.pdf"), self.datasets_root
        )
        id_b, _, _ = write_dataset(
            pdf, [_page(2)], _book_info(sha, "b.pdf"), self.datasets_root
        )
        self.assertEqual(id_a, id_b)


# ---------------------------------------------------------------------------
# Test C — same file name, different content
# ---------------------------------------------------------------------------


class SameNameDifferentContentTest(_DatasetFixture):
    def test_two_different_files_with_one_name_get_two_datasets(self) -> None:
        data_a = _pdf_bytes(b"content-a")
        data_b = _pdf_bytes(b"content-b")
        sha_a = _sha(data_a)
        sha_b = _sha(data_b)

        pdf_a = self.write_pdf(data_a, "Tieng-anh-3-Global-Success-Tap-1.pdf")
        pdf_b = self.write_pdf(data_b, "Tieng-anh-3-Global-Success-Tap-1.pdf")

        id_a, dir_a, _ = write_dataset(
            pdf_a, [_page(1)], _book_info(sha_a), self.datasets_root
        )
        id_b, dir_b, _ = write_dataset(
            pdf_b, [_page(1)], _book_info(sha_b), self.datasets_root
        )

        self.assertNotEqual(id_a, id_b)
        self.assertNotEqual(dir_a, dir_b)
        self.assertEqual(
            sorted(p.name for p in self.datasets_root.iterdir() if p.is_dir()),
            sorted([id_a, id_b]),
        )


# ---------------------------------------------------------------------------
# Test D — concurrent identical uploads
# ---------------------------------------------------------------------------


class ConcurrentIdenticalUploadsTest(_DatasetFixture):
    def test_two_threads_writing_the_same_source_end_with_one_dataset(self) -> None:
        data = _pdf_bytes(b"same")
        sha = _sha(data)
        pdf = self.write_pdf(data)

        results: list[tuple[str, Path]] = []
        errors: list[BaseException] = []
        barrier = threading.Barrier(2)

        def _worker(page_number: int) -> None:
            try:
                barrier.wait(timeout=10)
                ds_id, ds_dir, _ = write_dataset(
                    pdf,
                    [_page(page_number)],
                    _book_info(sha),
                    self.datasets_root,
                )
                results.append((ds_id, ds_dir))
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [
            threading.Thread(target=_worker, args=(1,)),
            threading.Thread(target=_worker, args=(2,)),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=60)

        self.assertEqual(errors, [], "a concurrent write must not fail")
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0][0], results[1][0])
        self.assertEqual(results[0][1], results[1][1])

        dirs = [p.name for p in self.datasets_root.iterdir() if p.is_dir()]
        self.assertEqual(dirs, [results[0][0]])

    def test_the_merged_dataset_holds_both_page_sets(self) -> None:
        data = _pdf_bytes(b"same")
        sha = _sha(data)
        pdf = self.write_pdf(data)

        errors: list[BaseException] = []
        barrier = threading.Barrier(2)

        def _worker(page_number: int) -> None:
            try:
                barrier.wait(timeout=10)
                write_dataset(
                    pdf, [_page(page_number)], _book_info(sha), self.datasets_root
                )
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [
            threading.Thread(target=_worker, args=(1,)),
            threading.Thread(target=_worker, args=(2,)),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=60)

        self.assertEqual(errors, [])
        dataset = read_dataset(
            self.datasets_root / dataset_id_for_sha(sha)
        )
        pages = sorted(p["page_number"] for p in dataset["pages"])
        self.assertEqual(pages, [1, 2])


# ---------------------------------------------------------------------------
# Test E — retry after a failure
# ---------------------------------------------------------------------------


class RetryAfterFailureTest(_DatasetFixture):
    def test_a_failed_run_does_not_leave_a_second_dataset(self) -> None:
        data = _pdf_bytes(b"same")
        sha = _sha(data)
        pdf = self.write_pdf(data)

        # The first run fails *after* the Dataset was written.
        first_id, first_dir, _ = write_dataset(
            pdf, [_page(1)], _book_info(sha), self.datasets_root
        )
        # The retry re-runs the same pages.
        second_id, second_dir, _ = write_dataset(
            pdf, [_page(1)], _book_info(sha), self.datasets_root
        )

        self.assertEqual(first_id, second_id)
        self.assertEqual(first_dir, second_dir)
        self.assertEqual(
            [p.name for p in self.datasets_root.iterdir() if p.is_dir()],
            [first_id],
        )

    def test_a_failed_run_that_wrote_nothing_is_reused_on_retry(self) -> None:
        data = _pdf_bytes(b"same")
        sha = _sha(data)
        pdf = self.write_pdf(data)

        # The first attempt never reached the writer (e.g. the OCR
        # failed), so no Dataset exists yet.
        self.assertIsNone(find_dataset_by_sha(sha, self.datasets_root))

        ds_id, ds_dir, _ = write_dataset(
            pdf, [_page(1)], _book_info(sha), self.datasets_root
        )
        self.assertEqual(ds_id, dataset_id_for_sha(sha))
        self.assertTrue(ds_dir.is_dir())


# ---------------------------------------------------------------------------
# Test F — legacy / conflicting directories
# ---------------------------------------------------------------------------


class LegacyDirectoryTest(_DatasetFixture):
    def _make_dataset_dir(self, name: str, sha: str, pages: list[int]) -> Path:
        directory = self.datasets_root / name
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "dataset.json").write_text(
            json.dumps(
                {
                    "dataset_id": name,
                    "source_sha256": sha,
                    "source_filename": "book.pdf",
                    "version": "2.0",
                    "total_pages": 80,
                    "total_blocks": len(pages),
                    "pages": [
                        {
                            "page_number": p,
                            "block_count": 1,
                            "blocks": [
                                {
                                    "block_id": f"p{p}-b1",
                                    "type": "paragraph",
                                    "normalized_text": "x",
                                    "reading_order": 1,
                                }
                            ],
                        }
                        for p in pages
                    ],
                }
            ),
            encoding="utf-8",
        )
        (directory / "metadata.json").write_text(
            json.dumps(
                {
                    "dataset_id": name,
                    "source_sha256": sha,
                    "source_filename": "book.pdf",
                    "total_pages": 80,
                    "processed_pages": pages,
                    "total_blocks": len(pages),
                    "status": "SUCCESS",
                }
            ),
            encoding="utf-8",
        )
        return directory

    def test_an_artifact_directory_is_not_a_dataset(self) -> None:
        data = _pdf_bytes(b"same")
        sha = _sha(data)
        artifact = self._make_dataset_dir(
            f"ds-{sha[:16]}.backup-pre-fix", sha, [1, 2]
        )
        self.assertTrue(artifact.is_dir())

        self.assertEqual(list_dataset_dirs(self.datasets_root), [])
        self.assertEqual(
            [p.name for p in list_artifact_dirs(self.datasets_root)],
            [artifact.name],
        )
        self.assertEqual(list_datasets(self.datasets_root), [])

    def test_the_state_of_an_artifact_is_never_loaded(self) -> None:
        data = _pdf_bytes(b"same")
        sha = _sha(data)
        artifact = self._make_dataset_dir(
            f"ds-{sha[:16]}.backup-pre-fix", sha, [1, 2]
        )
        (artifact / ".dataset_state.json").write_text(
            json.dumps(
                {
                    "dataset_id": artifact.name,
                    "source_sha256": sha,
                    "source_filename": "book.pdf",
                    "total_pages": 80,
                    "processed_pages": [1, 2],
                    "failed_pages": [],
                    "status": "PARTIAL",
                    "runs": [],
                }
            ),
            encoding="utf-8",
        )

        # The resolver points at the canonical directory (which does not
        # exist yet) and never at the artifact.
        resolved = resolve_dataset(sha, self.datasets_root)
        self.assertEqual(resolved.directory.name, f"ds-{sha[:16]}")
        self.assertFalse(resolved.exists)
        self.assertIsNone(load_state_sha(self.datasets_root, sha))

    def test_two_legacy_directories_with_one_identity_are_reported(self) -> None:
        data = _pdf_bytes(b"same")
        sha = _sha(data)
        self._make_dataset_dir("legacy-a", sha, [1])
        self._make_dataset_dir("legacy-b", sha, [2])

        with self.assertRaises(DatasetIdentityConflict) as ctx:
            resolve_dataset(sha, self.datasets_root)

        conflict = ctx.exception
        self.assertEqual(conflict.source_sha256, sha)
        self.assertEqual(conflict.dataset_id, f"ds-{sha[:16]}")
        self.assertEqual(
            sorted(d.name for d in conflict.directories),
            ["legacy-a", "legacy-b"],
        )
        self.assertIn("manual review", str(conflict))

    def test_a_conflict_does_not_merge_anything(self) -> None:
        data = _pdf_bytes(b"same")
        sha = _sha(data)
        a = self._make_dataset_dir("legacy-a", sha, [1])
        b = self._make_dataset_dir("legacy-b", sha, [2])

        with self.assertRaises(DatasetIdentityConflict):
            write_dataset(
                self.write_pdf(data), [_page(3)], _book_info(sha), self.datasets_root
            )

        # Nothing was written, nothing was deleted.
        self.assertEqual(
            json.loads((a / "metadata.json").read_text(encoding="utf-8"))[
                "processed_pages"
            ],
            [1],
        )
        self.assertEqual(
            json.loads((b / "metadata.json").read_text(encoding="utf-8"))[
                "processed_pages"
            ],
            [2],
        )

    def test_the_inventory_reports_every_directory(self) -> None:
        data = _pdf_bytes(b"same")
        sha = _sha(data)
        self._make_dataset_dir(f"ds-{sha[:16]}", sha, [1, 2])
        self._make_dataset_dir(f"ds-{sha[:16]}.backup-pre-fix", sha, [1])

        entries = inventory_datasets(self.datasets_root)
        self.assertEqual(len(entries), 2)
        by_name = {e.name: e for e in entries}
        canonical = by_name[f"ds-{sha[:16]}"]
        self.assertEqual(canonical.classification, "Canonical Dataset")
        self.assertEqual(canonical.source_sha256, sha)
        self.assertEqual(canonical.processed_pages, [1, 2])
        artifact = by_name[f"ds-{sha[:16]}.backup-pre-fix"]
        self.assertTrue(artifact.classification.startswith("ARTIFACT"))
        self.assertEqual(artifact.source_sha256, sha)

    def test_an_unresolved_directory_is_reported_as_such(self) -> None:
        directory = self.datasets_root / "mystery"
        directory.mkdir(parents=True)
        (directory / "dataset.json").write_text("{}", encoding="utf-8")

        entries = inventory_datasets(self.datasets_root)
        self.assertEqual(len(entries), 1)
        self.assertTrue(
            entries[0].classification.startswith("Unresolved"),
            entries[0].classification,
        )


if __name__ == "__main__":
    unittest.main()
