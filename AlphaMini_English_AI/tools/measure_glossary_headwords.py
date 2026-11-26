#!/usr/bin/env python
"""Measure the glossary table of the real corpus, page by page.

A glossary prints one row per entry, in four columns:

    | EN headword | phonetic | VI gloss | unit marker |

The columns are found *geometrically* (the x of every cell is clustered
into columns), so nothing here depends on the page number or on the
book.  The script then reports, for every row, the headword and the
content type the Dataset gave it — that is the number the fix has to
move.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ingestion.layout_regions import group_blocks_by_row  # noqa: E402

#: a phonetic transcription: /'æp1/ , /bæg/ , [bæg]
RE_PHONETIC = re.compile(r"^[/\[].*[/\]]$")
#: a unit marker: U3, U13, ∪6, Ｕ11
RE_UNIT_MARKER = re.compile(r"^[Uu∪Ｕ]\s*\d{1,2}$")


def _center_x(b: dict) -> float:
    bbox = b.get("bbox") or []
    if len(bbox) != 8:
        return 0.0
    xs = bbox[0::2]
    return sum(xs) / len(xs)


def _columns(blocks: list[dict], rows: dict[str, list[str]]) -> list[tuple[float, float]]:
    """Cluster the x of every cell into columns (1-D, simple binning)."""
    xs = sorted(_center_x(b) for b in blocks)
    if not xs:
        return []
    gaps = [(xs[i + 1] - xs[i], xs[i], xs[i + 1]) for i in range(len(xs) - 1)]
    # split where the gap is larger than 3x the median gap
    median = sorted(g[0] for g in gaps)[len(gaps) // 2] if gaps else 0.0
    threshold = max(60.0, median * 3)
    columns: list[tuple[float, float]] = []
    start = xs[0]
    prev = xs[0]
    for gap, a, b in gaps:
        if gap > threshold:
            columns.append((start, prev))
            start = b
        prev = b
    columns.append((start, prev))
    return columns


def _col_index(columns: list[tuple[float, float]], x: float) -> int:
    for i, (lo, hi) in enumerate(columns):
        if lo - 5 <= x <= hi + 5:
            return i
    # nearest
    return min(
        range(len(columns)),
        key=lambda i: min(abs(x - columns[i][0]), abs(x - columns[i][1])),
    )


def main() -> int:
    totals: Counter[str] = Counter()
    for ds_dir in sorted((ROOT / "data" / "datasets").iterdir()):
        path = ds_dir / "dataset.json"
        if not path.exists():
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        pages = doc.get("pages", [])
        for page in pages:
            blocks = list(page.get("blocks", []))
            if not blocks:
                continue
            by_id = {b.get("block_id"): b for b in blocks}
            rows = group_blocks_by_row(blocks)
            # only rows with at least 3 cells look like a glossary table
            table_rows = {k: v for k, v in rows.items() if len(v) >= 3}
            if len(table_rows) < 5:
                continue
            cols = _columns(blocks, rows)
            print(
                f"=== {ds_dir.name} page {page.get('page_number')}: "
                f"rows={len(table_rows)} columns={len(cols)}"
            )
            role_counts: Counter[str] = Counter()
            types: Counter[str] = Counter()
            for row_ids in table_rows.values():
                cells = [by_id[i] for i in row_ids if i in by_id]
                cells.sort(key=_center_x)
                head = cells[0]
                head_text = (head.get("normalized_text") or "").strip()
                if not head_text:
                    continue
                # the row role of the other cells
                for cell in cells[1:]:
                    t = (cell.get("normalized_text") or "").strip()
                    if RE_PHONETIC.match(t):
                        role_counts["phonetic"] += 1
                    elif RE_UNIT_MARKER.match(t):
                        role_counts["unit_marker"] += 1
                    else:
                        role_counts["gloss"] += 1
                ctype = head.get("content_type")
                types[ctype] += 1
                totals[ctype] += 1
            print(f"    headword cell types: {dict(types)}")
            print(f"    other cell roles   : {dict(role_counts)}")
    print()
    print("=== headword cell types over every glossary table:", dict(totals))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
