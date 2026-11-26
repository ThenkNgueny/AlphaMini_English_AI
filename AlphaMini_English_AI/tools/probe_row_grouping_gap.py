#!/usr/bin/env python
"""Why do the cells of page 75 not join a visual row?

Page 74 groups into rows of four cells; page 75 groups into 146
singletons.  The grouping is greedy (a block joins the *first* row whose
band it overlaps), so the array order and the very first rows decide
the outcome.  This probe prints the array order and the row decisions
of page 75 next to page 74 so the difference is visible.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ingestion.layout_regions import (  # noqa: E402
    _same_band,
    _to_rect,
    group_blocks_by_row,
)


def main() -> int:
    dataset = ROOT / "data" / "datasets" / "ds-16c56ba97ee9c2a2" / "dataset.json"
    doc = json.loads(dataset.read_text(encoding="utf-8"))
    for pno in (74, 75):
        page = [p for p in doc["pages"] if int(p.get("page_number") or 0) == pno][0]
        blocks = list(page["blocks"])
        ros = [b.get("reading_order") for b in blocks]
        print(f"===== page {pno}: {len(blocks)} blocks, ro sorted? {ros == sorted(ros)}")
        print(f"      first 12 ro: {ros[:12]}")
        for i, b in enumerate(blocks[:8]):
            rect = _to_rect((b.get("layout") or {}).get("bbox"))
            t = (b.get("normalized_text") or "").strip()
            print(f"      arr={i} ro={b.get('reading_order')} rect={rect} {t!r}")
        # replicate the greedy algorithm and report the decisions
        rows: list[list[dict]] = []
        for block in blocks:
            rect = _to_rect((block.get("layout") or {}).get("bbox"))
            if rect is None:
                rows.append([block])
                continue
            placed = False
            for ri, row in enumerate(rows):
                row_rects = [_to_rect((b.get("layout") or {}).get("bbox")) for b in row]
                row_rects = [r for r in row_rects if r]
                if not row_rects:
                    continue
                if _same_band(rect, row_rects):
                    row.append(block)
                    placed = True
                    if ri > 0:
                        print(
                            f"      JOINED row#{ri} (not row#0): "
                            f"{(block.get('normalized_text') or '').strip()!r} rect={rect}"
                        )
                    break
            if not placed:
                rows.append([block])
        sizes = [len(r) for r in rows]
        print(f"      greedy rows: {len(rows)}  sizes: {sorted(set(sizes))}")
        print(f"      group_blocks_by_row distinct rows: {len(set(map(tuple, group_blocks_by_row(blocks).values())))}")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
