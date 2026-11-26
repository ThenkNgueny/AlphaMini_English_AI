#!/usr/bin/env python
"""Is the block array of a page ordered by reading order?

``group_blocks_by_row`` groups the blocks into visual rows *greedily*:
a block joins the first row whose band it overlaps.  That result depends
on the order the blocks are handed over.  This probe prints the array
order of a glossary page next to the reading order, so the two can be
compared.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ingestion.layout_regions import group_blocks_by_row  # noqa: E402


def _box(b: dict) -> tuple[float, float, float, float]:
    bb = (b.get("layout") or {}).get("bbox") or []
    if len(bb) != 8:
        return (0.0, 0.0, 0.0, 0.0)
    xs = bb[0::2]
    ys = bb[1::2]
    return (min(xs), min(ys), max(xs), max(ys))


def main() -> int:
    dataset = ROOT / "data" / "datasets" / "ds-16c56ba97ee9c2a2" / "dataset.json"
    doc = json.loads(dataset.read_text(encoding="utf-8"))
    page = [p for p in doc["pages"] if int(p.get("page_number") or 0) == 74][0]
    blocks = list(page["blocks"])

    ros = [b.get("reading_order") for b in blocks]
    sorted_ros = sorted(ros)
    print(f"blocks={len(blocks)}  reading_order sorted? {ros == sorted_ros}")
    print(f"first 20 reading_order values: {ros[:20]}")

    print("\n=== array order (first 24 blocks) ===")
    for i, b in enumerate(blocks[:24]):
        x0, y0, x1, y1 = _box(b)
        t = (b.get("normalized_text") or "").strip()
        print(
            f"  arr={i:>3} ro={b.get('reading_order'):>3} "
            f"x={x0:>7.0f} y={y0:>7.1f}..{y1:<7.1f} {t!r}"
        )

    print("\n=== rows produced by group_blocks_by_row (distinct) ===")
    rows = group_blocks_by_row(blocks)
    seen: set[tuple[str, ...]] = set()
    for bid, ids in rows.items():
        key = tuple(ids)
        if key in seen:
            continue
        seen.add(key)
        cells = [b for b in blocks if b.get("block_id") in set(ids)]
        cells.sort(key=lambda b: _box(b)[0])
        desc = ", ".join(
            f"{(c.get('normalized_text') or '').strip()!r}@x{_box(c)[0]:.0f}"
            f"/y{_box(c)[1]:.0f}"
            for c in cells
        )
        print(f"  row: {desc}")
        if len(seen) >= 8:
            break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
