#!/usr/bin/env python
"""Compare the classification of one page before and after PHASE 28.

The tool runs the real taxonomy on the canonical blocks of a page, once
with the PHASE 28 fixes active and once with them switched off, and
prints the records whose type differs.

Read-only.  Usage::

    .venv/Scripts/python.exe tools/compare_page_classification.py \
        s-0d20233d637d6d93be1103922ee5d691 70
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ingestion import content_taxonomy as ct  # noqa: E402
from src.ingestion import layout_regions as lr  # noqa: E402
from src.ingestion.dataset_writer import _serialize_page_blocks  # noqa: E402
from src.mapping import entity_extractor as ee  # noqa: E402
from src.structure.heading_detector import detect_headings  # noqa: E402


def _old_band_tolerance(rect, row_rects):
    top = max(r[1] for r in row_rects)
    bottom = min(r[3] for r in row_rects)
    if bottom > top:
        return bottom - top
    if (
        abs(rect[1] - top) <= lr.FLAT_BAND_TOLERANCE
        and abs(rect[3] - bottom) <= lr.FLAT_BAND_TOLERANCE
    ):
        return 1.0
    return 0.0


def _old_table_cell_ids(blocks):
    return set()


_ORIGINAL = {
    "band": lr._band_tolerance,
    "table_cells": lr._table_cell_ids,
    "classify": ct.classify_block,
    "extract": ee._extract_vocabulary,
}


def _disable():
    lr._band_tolerance = _old_band_tolerance
    lr._table_cell_ids = _old_table_cell_ids
    original = _ORIGINAL["classify"]

    def wrapper(*args, **kwargs):
        kwargs.pop("table_role", None)
        return original(*args, **kwargs)

    ct.classify_block = wrapper
    original_extract = _ORIGINAL["extract"]

    def extract_wrapper(block, related):
        stripped = dict(block)
        stripped.pop("table_attributes", None)
        return original_extract(stripped, related)

    ee._extract_vocabulary = extract_wrapper


def _enable():
    lr._band_tolerance = _ORIGINAL["band"]
    lr._table_cell_ids = _ORIGINAL["table_cells"]
    ct.classify_block = _ORIGINAL["classify"]
    ee._extract_vocabulary = _ORIGINAL["extract"]


def main() -> int:
    source = sys.argv[1]
    page_number = int(sys.argv[2])
    canonical = ROOT / "data" / "canonical" / source / "canonical.json"
    payload = json.loads(canonical.read_text(encoding="utf-8"))
    blocks = [
        b
        for b in payload.get("blocks") or []
        if int(b.get("page_number") or 0) == page_number
    ]
    print(f"page {page_number}: {len(blocks)} blocks")

    index = {}
    for ev in detect_headings(blocks):
        if ev.block_id:
            index.setdefault(ev.block_id, ev.classification)

    def _types() -> dict[str, tuple]:
        typed = ct.assign_regions(blocks, heading_index=index)
        out = {}
        for record in typed:
            bid = str(record.get("block_id"))
            out[bid] = (
                record.get("content_type"),
                record.get("content_subtype"),
                tuple(record.get("evidence") or []),
            )
        return out

    _disable()
    before = _types()
    _enable()
    after = _types()

    print("=== records whose type changed ===")
    for bid in sorted(before):
        if before[bid] == after[bid]:
            continue
        text = next(
            (
                (b.get("normalized_text") or "").strip()
                for b in blocks
                if str(b.get("block_id")) == bid
            ),
            "",
        )
        print(f"  {bid[-8:]:>8} {text[:42]!r}")
        print(f"      before: {before[bid]}")
        print(f"      after : {after[bid]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
