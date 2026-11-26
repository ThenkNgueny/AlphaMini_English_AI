#!/usr/bin/env python
"""Blast radius of fixing ``_band_tolerance`` in ``layout_regions``.

``_same_band`` computes the vertical overlap of a block with a row.
When the overlap is <= 0 it calls ``_band_tolerance``, which — when the
row has a positive height — returns **the height of the row**, no
matter where the block is.  A block that does not overlap the row at
all therefore joins it, and the rows of a table drift by one entry.

This probe re-runs the row grouping with the tolerance corrected and
reports, for every Dataset, how many rows change and how the taxonomy
counts move.  Read-only.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ingestion import layout_regions as lr  # noqa: E402
from src.ingestion.content_taxonomy import assign_regions  # noqa: E402
from src.structure.heading_detector import detect_headings  # noqa: E402


def _fixed_same_band(rect, row_rects) -> bool:
    """``_same_band`` with the tolerance restricted to flat boxes."""
    top = max(r[1] for r in row_rects)
    bottom = min(r[3] for r in row_rects)
    band = min(bottom, rect[3]) - max(top, rect[1])
    if band <= 0:
        # Only a *flat* box that sits on the row's baseline may join a
        # row it does not overlap.
        flat = lr._height(rect) <= 0 or (bottom - top) <= 0
        if flat and abs(rect[1] - top) <= lr.FLAT_BAND_TOLERANCE and abs(
            rect[3] - bottom
        ) <= lr.FLAT_BAND_TOLERANCE:
            band = 1.0
        else:
            return False
    shortest = min(lr._height(rect), bottom - top)
    if shortest <= 0:
        shortest = min(lr._band_height(rect), lr._band_height_of(row_rects))
    if shortest <= 0:
        centre = (rect[1] + rect[3]) / 2
        centres = [(r[1] + r[3]) / 2 for r in row_rects]
        return abs(centre - sum(centres) / len(centres)) <= lr.FLAT_BAND_TOLERANCE
    return band / shortest >= lr.ROW_BAND_OVERLAP


def _fixed_group(blocks):
    """``group_blocks_by_row`` with the corrected band test."""
    items = [b for b in blocks if b.get("block_id")]
    rows: list[list[dict]] = []
    for block in items:
        rect = lr._to_rect((block.get("layout") or {}).get("bbox"))
        if rect is None:
            rows.append([block])
            continue
        placed = False
        for row in rows:
            row_rects = [
                lr._to_rect((b.get("layout") or {}).get("bbox")) for b in row
            ]
            row_rects = [r for r in row_rects if r]
            if not row_rects:
                continue
            if _fixed_same_band(rect, row_rects):
                row.append(block)
                placed = True
                break
        if not placed:
            rows.append([block])
    index: dict[str, list[str]] = {}
    for row in rows:
        row.sort(
            key=lambda b: (
                lr._to_rect((b.get("layout") or {}).get("bbox")) or (0, 0, 0, 0)
            )[0]
        )
        ids = [b.get("block_id", "") for b in row]
        for bid in ids:
            index[bid] = ids
    return index


def _rows(index: dict[str, list[str]]) -> list[tuple[str, ...]]:
    return sorted({tuple(v) for v in index.values()})


def main() -> int:
    changed_pages = 0
    total_pages = 0
    before_types: Counter[str] = Counter()
    after_types: Counter[str] = Counter()
    for ds_dir in sorted((ROOT / "data" / "datasets").iterdir()):
        path = ds_dir / "dataset.json"
        if not path.exists():
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        for page in doc.get("pages", []):
            blocks = list(page.get("blocks", []))
            if not blocks:
                continue
            total_pages += 1
            old = lr.group_blocks_by_row(blocks)
            new = _fixed_group(blocks)
            if _rows(old) != _rows(new):
                changed_pages += 1
            index: dict[str, str] = {}
            for ev in detect_headings(blocks):
                if ev.block_id:
                    index.setdefault(ev.block_id, ev.classification)
            for c in assign_regions(blocks, heading_index=index):
                before_types[str(c.get("content_type"))] += 1
            # the fixed grouping is only used for the *comparison*; the
            # taxonomy itself still uses the current grouping, so this
            # measures the row drift, not the taxonomy change.
            if _rows(old) != _rows(new):
                by_id = {b.get("block_id"): b for b in blocks}
                drift = 0
                for ids in _rows(old):
                    for bid in ids:
                        b = by_id.get(bid)
                        if b is None:
                            continue
                        r = lr._to_rect((b.get("layout") or {}).get("bbox"))
                        if r is None:
                            continue
                        for oid in ids:
                            ob = by_id.get(oid)
                            if ob is None:
                                continue
                            orr = lr._to_rect((ob.get("layout") or {}).get("bbox"))
                            if orr is None:
                                continue
                            if abs(r[1] - orr[1]) > 40 and r is not orr:
                                drift += 1
                                break
                after_types["drift_cells"] += drift
    print(f"pages examined          : {total_pages}")
    print(f"pages whose rows change : {changed_pages}")
    print(f"cells sitting on a wrong row (old grouping): {after_types['drift_cells']}")
    print()
    print("content types (today, unchanged):", dict(before_types.most_common()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
