"""Test scripts.run_kb_pipeline CLI."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CLI = REPO / "scripts" / "run_kb_pipeline.py"
VENV = REPO / ".venv" / "Scripts" / "python.exe"


def _block(text: str) -> dict:
    return {
        "block_id": "test-p0001-b0001",
        "page_number": 1,
        "normalized_text": text,
        "raw_text": text,
        "layout": {"reading_order": 1, "bbox": [0, 0, 100, 20]},
        "quality": {"confidence": 0.95, "needs_review": False},
    }


class CliRunnerSmokeTest(unittest.TestCase):
    def test_help_flag_prints_help(self):
        result = subprocess.run(
            [str(VENV), str(CLI), "--help"],
            capture_output=True,
            text=True,
            timeout=20,
        )
        # --help exits 0 normally; argparse may exit 0 with help to stdout.
        self.assertIn("blocks.jsonl", result.stdout + result.stderr)

    def test_dry_run_succeeds(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            blocks_path = Path(temp_dir) / "blocks.jsonl"
            blocks_path.write_text(
                "\n".join(
                    json.dumps(_block(text), ensure_ascii=False)
                    for text in ("ICONS", "Track 1", "Aa apple")
                )
                + "\n",
                encoding="utf-8",
            )
            result = subprocess.run(
                [str(VENV), "-m", "scripts.run_kb_pipeline", str(blocks_path), "--dry-run", "--verbose"],
                capture_output=True,
                text=True,
                cwd=REPO,
                timeout=120,
            )
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertIn("\"triples\":", result.stdout)


if __name__ == "__main__":
    unittest.main()
