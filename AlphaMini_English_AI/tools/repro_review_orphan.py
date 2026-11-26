#!/usr/bin/env python3
"""Reproduce the 2 SHACL violations (partOfUnit / belongsTo) of job 13d827aa.

Read-only: builds the graph in memory from the Dataset on disk and runs the
SHACL gate.  Nothing is published, nothing is written.

Usage:
    env -u PYTHONPATH .venv/Scripts/python.exe tools/repro_review_orphan.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.kb.pipeline import run_pipeline  # noqa: E402

DATASET = ROOT / "data" / "datasets" / "ds-8181c9225c20091d"


def load_blocks(dataset_dir: Path) -> list[dict]:
    payload = json.loads((dataset_dir / "dataset.json").read_text(encoding="utf-8"))
    blocks: list[dict] = []
    for page in payload.get("pages", []):
        for block in page.get("blocks", []):
            b = dict(block)
            b["page_number"] = page["page_number"]
            blocks.append(b)
    return blocks


def main() -> int:
    if not DATASET.exists():
        print(f"DATASET NOT FOUND: {DATASET}")
        return 2
    blocks = load_blocks(DATASET)
    print(f"dataset={DATASET.name} blocks={len(blocks)}")
    result = run_pipeline(
        blocks,
        dry_run=True,
        run_shacl=True,
        pdf_filename="Tieng-anh-3-Global-Success-Tap-2.pdf",
    )
    report = result.get("shacl_report") or {}
    print(f"conforms={report.get('conforms')}")
    print(f"triples={len(result.get('graph') or [])}")
    print(f"route_stats={result.get('route_stats')}")
    for v in report.get("violations") or []:
        print("--- violation ---")
        for key in (
            "focusNode",
            "sourceShape",
            "resultPath",
            "value",
            "sourceConstraintComponent",
            "resultMessage",
            "resultSeverity",
        ):
            print(f"  {key:26}: {v.get(key)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
