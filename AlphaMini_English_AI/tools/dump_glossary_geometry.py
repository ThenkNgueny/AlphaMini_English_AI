#!/usr/bin/env python
"""Is the glossary table aligned geometrically, or is the OCR one row off?

Prints, for the headword column and the phonetic column of the glossary
table, the y-span of every cell — so the *pairing* rule can be chosen
from the geometry instead of from the reading order.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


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
    for page in doc.get("pages", []):
        pno = int(page.get("page_number") or 0)
        if pno not in (74, 75):
            continue
        blocks = [b for b in page.get("blocks", []) if (b.get("normalized_text") or "").strip()]
        print(f"===== page {pno}")
        rows = []
        for b in blocks:
            x0, y0, x1, y1 = _box(b)
            rows.append((y0, y1, x0, (b.get("normalized_text") or "").strip(), b.get("reading_order")))
        rows.sort()
        for y0, y1, x0, t, ro in rows[:22]:
            print(f"   ro={ro:>3} x={x0:>7.0f} y={y0:>7.1f}..{y1:<7.1f} {t!r}")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
