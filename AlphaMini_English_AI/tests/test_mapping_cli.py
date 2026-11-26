"""Regression for the ``mapping`` CLI command (was a stub).

The command rebuilt the ontology mapping of a Dataset **in memory**
through the real pipeline (``src.kb.pipeline.run_pipeline`` with
``dry_run=True``) and reported the class counts, the stage counters and
the SHACL verdict.

Two properties are pinned down here:

1. The command is **read-only** — it never publishes and never writes
   into a named graph.  A mapping report must not change the state of
   Fuseki.
2. It reports the *real* mapping of a real Dataset, and it skips the
   manual ``.backup-*`` / ``.verify-*`` artifact directories the same
   way the rest of the project does (``is_artifact_dir_name``).
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DATASETS_ROOT = REPO / "data" / "datasets"
REAL_DATASET = DATASETS_ROOT / "ds-0d20233d637d6d93"


def _run(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    """Run the unified CLI with the project venv."""
    return subprocess.run(
        [sys.executable, "-m", "src.cli.main", "mapping", *args],
        capture_output=True,
        text=True,
        cwd=str(cwd or REPO),
        timeout=300,
        env={**_clean_env()},
    )


def _clean_env() -> dict:
    import os

    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    return env


class MappingCliTest(unittest.TestCase):
    """The ``mapping`` subcommand of the unified CLI."""

    def test_the_help_text_lists_the_options(self):
        result = _run("--help")
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        out = result.stdout + result.stderr
        self.assertIn("--all", out)
        self.assertIn("--datasets-root", out)

    def test_a_missing_dataset_is_reported_not_raised(self):
        result = _run("ds-does-not-exist-000000")
        self.assertEqual(result.returncode, 4, msg=result.stdout + result.stderr)
        self.assertIn("FAIL", result.stdout + result.stderr)

    def test_a_dataset_without_a_target_is_rejected(self):
        result = _run()
        self.assertEqual(result.returncode, 2, msg=result.stdout + result.stderr)
        self.assertIn("FAIL", result.stdout + result.stderr)

    @unittest.skipUnless(
        REAL_DATASET.is_dir(), "real Dataset không có trong workspace"
    )
    def test_a_real_dataset_is_mapped_and_validated(self):
        result = _run(
            "ds-0d20233d637d6d93", "--datasets-root", str(DATASETS_ROOT)
        )
        self.assertEqual(result.returncode, 0, msg=result.stdout + result.stderr)
        out = result.stdout
        self.assertIn("ds-0d20233d637d6d93", out)
        self.assertIn("SHACL:", out)
        self.assertIn("PASS", out)
        self.assertIn("VocabularyItem", out)

    @unittest.skipUnless(
        REAL_DATASET.is_dir(), "real Dataset không có trong workspace"
    )
    def test_the_report_is_written_as_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "mapping.json"
            result = _run(
                "ds-0d20233d637d6d93",
                "--datasets-root",
                str(DATASETS_ROOT),
                "--json",
                str(out_path),
            )
            self.assertEqual(
                result.returncode, 0, msg=result.stdout + result.stderr
            )
            payload = json.loads(out_path.read_text(encoding="utf-8"))
        self.assertEqual(len(payload), 1)
        report = payload[0]
        self.assertEqual(report["dataset"], "ds-0d20233d637d6d93")
        self.assertGreater(report["triples"], 0)
        self.assertTrue(report["shacl_conforms"])

    @unittest.skipUnless(
        REAL_DATASET.is_dir(), "real Dataset không có trong workspace"
    )
    def test_all_skips_the_manual_artifact_directories(self):
        result = _run("--all", "--datasets-root", str(DATASETS_ROOT))
        self.assertEqual(result.returncode, 0, msg=result.stdout + result.stderr)
        out = result.stdout + result.stderr
        self.assertNotIn("backup-pre-rebuild", out)
        self.assertNotIn("verify-bug73-followup", out)
        self.assertIn("ds-0d20233d637d6d93", out)

    @unittest.skipUnless(
        REAL_DATASET.is_dir(), "real Dataset không có trong workspace"
    )
    def test_the_command_does_not_write_into_fuseki(self):
        """A mapping report is read-only — no graph may appear."""
        from src.kb.fuseki_client import FusekiClient

        client = FusekiClient(
            endpoint="http://localhost:3030", dataset="AlphaminiEnglishAi"
        )
        try:
            before = set(client.list_graphs())
        except Exception as exc:  # pragma: no cover - Fuseki offline
            self.skipTest(f"Fuseki không khả dụng: {exc}")
        _run("ds-0d20233d637d6d93", "--datasets-root", str(DATASETS_ROOT))
        after = set(client.list_graphs())
        self.assertEqual(
            before,
            after,
            "the mapping command must not create or drop a named graph",
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
