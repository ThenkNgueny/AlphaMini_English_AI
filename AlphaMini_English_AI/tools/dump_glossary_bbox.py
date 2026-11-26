#!/usr/bin/env python
"""Print the raw bbox of every block of a glossary page, sorted by y.

Read-only helper for the PHASE 28 investigation.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _rect(b: dict):
    bbox = (b.get("layout") or {}).get("bbox") or []
    vals = []
    for v in bbox:
        try:
            vals.append(float(v))
        except (TypeError, ValueError):
            return None
    if len(vals) < 4:
        return None
    xs = vals[0::2]
    ys = vals[1::2]
    return (min(xs), min(ys), max(xs), max(ys))


def main() -> int:
    ds = ROOT / "data" / "datasets" / "ds-16c56ba97ee9c2a2" / "dataset.json"
    doc = json.loads(ds.read_text(encoding="utf-8"))
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 16
    page_no = int(sys.argv[2]) if len(sys.argv) > 2 else 74
    for page in doc.get("pages", []):
        if int(page.get("page_number") or 0) != page_no:
            continue
        rows = []
        for b in page.get("blocks", []):
            r = _rect(b)
            if r is None:
                continue
            t = (b.get("normalized_text") or "").strip()
            rows.append((r[1], r[0], r, t, b.get("block_id", "")))
        rows.sort()
        for y, x, r, t, bid in rows[:limit]:
            print(f"  x0={r[0]:7.1f} y0={r[1]:7.1f} x1={r[2]:7.1f} y1={r[3]:7.1f} "
                  f"h={r[3]-r[1]:6.1f} ro={_ro(bid)} {t!r}")
        break
    return 0


def _ro(bid: str) -> str:
    return bid[:14]


if __name__ == "__main__":
    raise SystemExit(main())
