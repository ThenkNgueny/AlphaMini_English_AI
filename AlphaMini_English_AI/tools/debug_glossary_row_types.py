#!/usr/bin/env python
"""Why are some glossary headwords typed ``vocabulary`` and others not?

The glossary table has one row per entry.  The taxonomy decides the
type of a cell from its *row peers* (a lone word among lone words is
a table cell), so a headword that shares its row with a phonetic
transcription, a Vietnamese gloss and a unit marker can end up with a
different type than a headword whose row is read differently.

This probe prints, for every row of the glossary table: the cells, the
row peers the classifier saw, and the type it assigned.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ingestion.content_taxonomy import assign_regions  # noqa: E402
from src.ingestion.layout_regions import group_blocks_by_row  # noqa: E402
from src.structure.heading_detector import detect_headings  # noqa: E402


def main() -> int:
    dataset = ROOT / "data" / "datasets" / "ds-16c56ba97ee9c2a2" / "dataset.json"
    doc = json.loads(dataset.read_text(encoding="utf-8"))

    for page in doc.get("pages", []):
        pno = int(page.get("page_number") or 0)
        if pno not in (74, 75):
            continue
        blocks = list(page.get("blocks", []))
        by_id = {b.get("block_id"): b for b in blocks}
        index: dict[str, str] = {}
        for ev in detect_headings(blocks):
            if ev.block_id:
                index.setdefault(ev.block_id, ev.classification)
        typed = {c["block_id"]: c for c in assign_regions(blocks, heading_index=index)}
        rows = group_blocks_by_row(blocks)

        print(f"===== page {pno}: {len(blocks)} blocks, {len(rows)} rows")
        # show the blocks that share the same *text* (duplicates?)
        seen: dict[str, int] = {}
        for b in blocks:
            t = (b.get("normalized_text") or "").strip()
            seen[t] = seen.get(t, 0) + 1
        dups = {t: n for t, n in seen.items() if n > 1}
        print(f"   duplicate texts in the page: {len(dups)}  e.g. {list(dups.items())[:6]}")

        for row_ids in list(rows.values())[:14]:
            cells = [by_id[i] for i in row_ids if i in by_id]
            print(f"   --- row ({len(cells)} cells)")
            for cell in cells:
                bid = cell.get("block_id")
                t = (cell.get("normalized_text") or "").strip()
                c = typed.get(bid, {})
                peers = [
                    (by_id[p].get("normalized_text") or "").strip()
                    for p in rows.get(bid, [])
                    if p in by_id and p != bid
                ]
                print(
                    f"       {t!r:18} type={str(c.get('content_type')):14} "
                    f"sub={str(c.get('content_subtype')):16} peers={peers}"
                )
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
