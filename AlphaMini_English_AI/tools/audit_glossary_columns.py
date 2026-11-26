"""Measure the column geometry of the glossary pages.

A glossary prints a row per entry:

    <headword>   <phonetic>   <Vietnamese gloss>   <unit marker>

The columns are separated by their **x position**, not by the text, so
the rule generalises to every book of the series.  This script groups
the records of the glossary pages into rows (by y) and reports the x
range of every column, so the rule can be written from measurements
instead of from a guess.
"""
from __future__ import annotations

import collections
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

RE_PHONETIC = re.compile(r"^[/\[].*[/\]]$")
RE_UNIT_MARKER = re.compile(r"^[Uu∪]\s*\d{1,2}$")
RE_VI = re.compile(r"[àáảãạăâêôơưđÀÁẢÃẠĂÂÊÔƠƯĐ]")


def main() -> int:
    dataset = ROOT / "data" / "datasets" / "ds-16c56ba97ee9c2a2" / "dataset.json"
    doc = json.loads(dataset.read_text(encoding="utf-8"))

    pages = [
        p
        for p in doc.get("pages", [])
        if any(
            (b.get("normalized_text") or "").strip().upper() == "GLOSSARY"
            for b in p.get("blocks", [])
        )
    ]
    print(f"glossary pages: {[p.get('page_number') for p in pages]}")
    print()

    columns: dict[str, list[int]] = collections.defaultdict(list)
    rows_total = 0
    for page in pages:
        rows: dict[int, list] = {}
        for b in page.get("blocks", []):
            bb = b.get("layout", {}).get("bbox") or [0, 0, 0, 0]
            y = round((bb[1] + bb[3]) / 2)
            x = bb[0]
            rows.setdefault(y, []).append((x, (b.get("normalized_text") or "").strip()))
        for y, cells in sorted(rows.items()):
            cells.sort()
            texts = [t for _, t in cells if t]
            if not texts or texts[0].upper() == "GLOSSARY":
                continue
            rows_total += 1
            for x, t in cells:
                if not t:
                    continue
                if RE_PHONETIC.match(t):
                    kind = "phonetic"
                elif RE_UNIT_MARKER.match(t):
                    kind = "unit_marker"
                elif RE_VI.search(t):
                    kind = "vietnamese"
                else:
                    kind = "headword"
                columns[kind].append(int(x))

    print(f"rows measured: {rows_total}")
    print()
    print(f"{'column kind':<14} {'count':>6} {'x min':>7} {'x max':>7} {'median':>7}")
    for kind, xs in sorted(columns.items()):
        xs_sorted = sorted(xs)
        med = xs_sorted[len(xs_sorted) // 2]
        print(f"{kind:<14} {len(xs):>6} {min(xs):>7} {max(xs):>7} {med:>7}")
    print()

    # the headword column must be separable from the others by x alone
    head = sorted(columns.get("headword", []))
    other = sorted(
        columns.get("phonetic", [])
        + columns.get("vietnamese", [])
        + columns.get("unit_marker", [])
    )
    if head and other:
        print(f"headword x range    : {min(head)}..{max(head)}")
        print(f"other columns x range: {min(other)}..{max(other)}")
        # a threshold that separates them
        if max(head) < min(other):
            print(f"-> perfectly separable by x (< {min(other)})")
        else:
            overlap = [x for x in head if x >= min(other)]
            print(f"-> OVERLAP: {len(overlap)} headword cells sit right of the first other column")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
