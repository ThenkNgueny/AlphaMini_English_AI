#!/usr/bin/env python
"""Print the glossary table **column by column** so the pairing rule is
chosen from the data.

A glossary table has four columns:

    | EN headword | phonetic | VI gloss | unit marker |

The OCR may align the columns imperfectly (the headword column can be
one row off the phonetic column), so a rule that pairs by *visual row*
can pair a headword with the wrong transcription.  This script clusters
the cells into columns by their x, sorts each column by y, and prints
the columns side by side — the pairing rule can then be chosen from
what the data actually shows.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _x0(b: dict) -> float:
    bbox = (b.get("layout") or {}).get("bbox") or []
    return float(bbox[0]) if bbox else 0.0


def _y0(b: dict) -> float:
    bbox = (b.get("layout") or {}).get("bbox") or []
    return float(bbox[1]) if bbox else 0.0


def _columns(cells: list[dict]) -> list[list[dict]]:
    """Cluster the cells into columns by their x (1-D gap clustering)."""
    if not cells:
        return []
    xs = sorted(_x0(b) for b in cells)
    gaps = [(xs[i + 1] - xs[i], xs[i], xs[i + 1]) for i in range(len(xs) - 1)]
    median = sorted(g[0] for g in gaps)[len(gaps) // 2] if gaps else 0.0
    threshold = max(60.0, median * 3)
    bounds: list[tuple[float, float]] = []
    start = prev = xs[0]
    for gap, a, b in gaps:
        if gap > threshold:
            bounds.append((start, prev))
            start = b
        prev = b
    bounds.append((start, prev))
    cols: list[list[dict]] = [[] for _ in bounds]
    for cell in cells:
        x = _x0(cell)
        best = min(range(len(bounds)), key=lambda i: min(abs(x - bounds[i][0]), abs(x - bounds[i][1])))
        cols[best].append(cell)
    for col in cols:
        col.sort(key=_y0)
    return cols


def main() -> int:
    dataset = ROOT / "data" / "datasets" / "ds-16c56ba97ee9c2a2" / "dataset.json"
    doc = json.loads(dataset.read_text(encoding="utf-8"))
    for page in doc.get("pages", []):
        pno = int(page.get("page_number") or 0)
        if pno not in (74, 75):
            continue
        blocks = list(page.get("blocks", []))
        cells = [b for b in blocks if (b.get("normalized_text") or "").strip()]
        cols = _columns(cells)
        print(f"===== page {pno}: {len(blocks)} blocks, {len(cols)} columns")
        for i, col in enumerate(cols):
            print(f"  --- column {i} ({len(col)} cells) x0={_x0(col[0]):.0f}..{_x0(col[-1]):.0f}")
        n = max(len(c) for c in cols)
        for r in range(min(n, 26)):
            parts = []
            for col in cols:
                if r < len(col):
                    t = (col[r].get("normalized_text") or "").strip()
                    parts.append(f"{t!r:>22}")
                else:
                    parts.append(" " * 22)
            print(f"   {r:>3} | " + " | ".join(parts))
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
