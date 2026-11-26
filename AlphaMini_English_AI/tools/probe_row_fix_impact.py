#!/usr/bin/env python
"""How many records change type when the row grouping is corrected?

``layout_regions._band_tolerance`` returns the *height of the row* when
the incoming block does not overlap it, so every block that is not in
the row joins the first row that has a positive height.  The rows of a
table therefore drift by one entry.

This probe re-runs ``assign_regions`` with the corrected grouping and
reports how many records change their content type, per Dataset.  It
also lists the changes so the *direction* of each one can be checked.

Read-only.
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
    top = max(r[1] for r in row_rects)
    bottom = min(r[3] for r in row_rects)
    band = min(bottom, rect[3]) - max(top, rect[1])
    if band <= 0:
        # Only a box that lies *inside* the row's vertical span may join
        # it without overlapping (the flat-line case).
        if not (top <= rect[1] and rect[3] <= bottom):
            return False
        band = 1.0
    shortest = min(lr._height(rect), bottom - top)
    if shortest <= 0:
        shortest = min(lr._band_height(rect), lr._band_height_of(row_rects))
    if shortest <= 0:
        centre = (rect[1] + rect[3]) / 2
        centres = [(r[1] + r[3]) / 2 for r in row_rects]
        return abs(centre - sum(centres) / len(centres)) <= lr.FLAT_BAND_TOLERANCE
    return band / shortest >= lr.ROW_BAND_OVERLAP


def _fixed_group(blocks):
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


def main() -> int:
    total = 0
    changed = 0
    moves: Counter[str] = Counter()
    per_ds: Counter[str] = Counter()
    examples: list[str] = []
    for ds_dir in sorted((ROOT / "data" / "datasets").iterdir()):
        path = ds_dir / "dataset.json"
        if not path.exists():
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        for page in doc.get("pages", []):
            blocks = list(page.get("blocks", []))
            if not blocks:
                continue
            index: dict[str, str] = {}
            for ev in detect_headings(blocks):
                if ev.block_id:
                    index.setdefault(ev.block_id, ev.classification)
            old = {
                c["block_id"]: c
                for c in assign_regions(blocks, heading_index=index)
            }
            # re-run the taxonomy with the corrected grouping by
            # patching the module function temporarily
            original = lr.group_blocks_by_row
            lr.group_blocks_by_row = _fixed_group
            try:
                import src.ingestion.content_taxonomy as ct

                ct.group_blocks_by_row = _fixed_group
                new = {
                    c["block_id"]: c
                    for c in assign_regions(blocks, heading_index=index)
                }
            finally:
                lr.group_blocks_by_row = original
                import src.ingestion.content_taxonomy as ct

                ct.group_blocks_by_row = original
            for bid, oc in old.items():
                nc = new.get(bid)
                if nc is None:
                    continue
                total += 1
                a = str(oc.get("content_type"))
                b = str(nc.get("content_type"))
                if a != b:
                    changed += 1
                    per_ds[ds_dir.name] += 1
                    moves[f"{a} -> {b}"] += 1
                    if len(examples) < 40:
                        text = str(
                            next(
                                (
                                    x.get("normalized_text")
                                    for x in blocks
                                    if x.get("block_id") == bid
                                ),
                                "",
                            )
                        )
                        examples.append(
                            f"  p{page.get('page_number')} {text!r:24} {a} -> {b}"
                        )
    print(f"records examined          : {total}")
    print(f"records whose type changes: {changed}")
    print()
    print("moves:")
    for k, v in moves.most_common():
        print(f"  {k:38} {v}")
    print()
    print("per dataset:")
    for k, v in per_ds.most_common():
        print(f"  {k:28} {v}")
    print()
    print("examples:")
    for e in examples:
        print(e)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
