#!/usr/bin/env python
"""Measure the glossary table with each fix applied in isolation.

Three variants are compared on the real corpus:

* **CURRENT** — the code as it is today.
* **ROWFIX** — ``layout_regions._band_tolerance`` corrected, so the cells
  of a table row really land in one row.
* **ROWFIX+ZONE** — the row fix *and* the glossary heading typed as
  ``glossary`` (so the taxonomy opens the vocabulary zone).

For each variant the script reports, for the glossary table of every
page:

* how many **headword** cells are typed ``vocabulary`` (the ones that
  reach the graph);
* how many **phonetic / gloss / unit-marker** cells are typed
  ``vocabulary`` as well (those are *not* headwords — publishing them
  puts a phonetic transcription or a Vietnamese gloss into the English
  word list).

The headwords are found **geometrically**: the cells of the page are
clustered into columns (by x), and the column that holds a phonetic
transcription marks the table.  Nothing depends on a page number or on
a book.

Read-only.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ingestion import layout_regions as lr  # noqa: E402
from src.ingestion import content_taxonomy as ct  # noqa: E402
from src.ingestion.content_taxonomy import assign_regions  # noqa: E402
from src.structure.heading_detector import detect_headings  # noqa: E402

RE_PHONETIC = re.compile(r"^[/\[].*[/\]]$")
RE_UNIT_MARKER = re.compile(r"^[Uu∪Ｕ]\s*\d{1,2}$")
RE_VI = re.compile(r"[àáảãạăâêôơưđÀÁẢÃẠĂÂÊÔƠƯĐ]")


def _rect(b: dict):
    return lr._to_rect((b.get("layout") or {}).get("bbox"))


def _center_x(b: dict) -> float:
    rect = _rect(b)
    if rect is None:
        return 0.0
    return (rect[0] + rect[2]) / 2


def _fixed_band_tolerance(rect, row_rects) -> float:
    """``_band_tolerance`` that does not claim an overlap it cannot see."""
    top = max(r[1] for r in row_rects)
    bottom = min(r[3] for r in row_rects)
    if bottom > top:
        if rect[1] >= bottom or rect[3] <= top:
            return 0.0
        return bottom - top
    if (
        abs(rect[1] - top) <= lr.FLAT_BAND_TOLERANCE
        and abs(rect[3] - bottom) <= lr.FLAT_BAND_TOLERANCE
    ):
        return 1.0
    return 0.0


def _fixed_same_band(rect, row_rects) -> bool:
    top = max(r[1] for r in row_rects)
    bottom = min(r[3] for r in row_rects)
    band = min(bottom, rect[3]) - max(top, rect[1])
    if band <= 0:
        band = _fixed_band_tolerance(rect, row_rects)
        if band <= 0:
            return False
    shortest = min(lr._height(rect), bottom - top)
    if shortest <= 0:
        shortest = min(lr._band_height(rect), lr._band_height_of(row_rects))
    if shortest <= 0:
        centre = (rect[1] + rect[3]) / 2
        centres = [(r[1] + r[3]) / 2 for r in row_rects]
        return abs(centre - sum(centres) / len(centres)) <= lr.FLAT_BAND_TOLERANCE
    return band / shortest >= lr.ROW_BAND_OVERLAP


def _group(blocks, same_band):
    items = [b for b in blocks if b.get("block_id")]
    rows: list[list[dict]] = []
    for block in items:
        rect = _rect(block)
        if rect is None:
            rows.append([block])
            continue
        placed = False
        for row in rows:
            row_rects = [r for r in (_rect(b) for b in row) if r]
            if not row_rects:
                continue
            if same_band(rect, row_rects):
                row.append(block)
                placed = True
                break
        if not placed:
            rows.append([block])
    index: dict[str, list[str]] = {}
    for row in rows:
        row.sort(key=lambda b: (_rect(b) or (0, 0, 0, 0))[0])
        ids = [b.get("block_id", "") for b in row]
        for bid in ids:
            index[bid] = ids
    return index


def _columns(blocks: list[dict]) -> list[tuple[float, float]]:
    xs = sorted(_center_x(b) for b in blocks if _rect(b))
    if not xs:
        return []
    gaps = [(xs[i + 1] - xs[i], xs[i], xs[i + 1]) for i in range(len(xs) - 1)]
    median = sorted(g[0] for g in gaps)[len(gaps) // 2] if gaps else 0.0
    threshold = max(60.0, median * 3)
    columns: list[tuple[float, float]] = []
    start = prev = xs[0]
    for gap, a, b in gaps:
        if gap > threshold:
            columns.append((start, prev))
            start = b
        prev = b
    columns.append((start, prev))
    return columns


def _col_of(columns, x: float) -> int:
    for i, (lo, hi) in enumerate(columns):
        if lo - 5 <= x <= hi + 5:
            return i
    return min(
        range(len(columns)),
        key=lambda i: min(abs(x - columns[i][0]), abs(x - columns[i][1])),
    )


def _role(text: str) -> str:
    if RE_PHONETIC.match(text):
        return "phonetic"
    if RE_UNIT_MARKER.match(text):
        return "unit_marker"
    if RE_VI.search(text):
        return "gloss"
    return "headword"


def _glossary_columns(blocks: list[dict]) -> tuple[list[tuple[float, float]], dict[int, str]] | None:
    """Return the column geometry and the role of every column."""
    columns = _columns(blocks)
    if len(columns) < 3:
        return None
    roles: dict[int, str] = {}
    for idx, (lo, hi) in enumerate(columns):
        texts = [
            (b.get("normalized_text") or "").strip()
            for b in blocks
            if _rect(b) and lo - 5 <= _center_x(b) <= hi + 5
        ]
        texts = [t for t in texts if t]
        if not texts:
            continue
        kinds = Counter(_role(t) for t in texts)
        if kinds["phonetic"] >= max(3, len(texts) * 0.4):
            roles[idx] = "phonetic"
        elif kinds["unit_marker"] >= max(3, len(texts) * 0.4):
            roles[idx] = "unit_marker"
        elif kinds["gloss"] >= max(3, len(texts) * 0.4):
            roles[idx] = "gloss"
        else:
            roles[idx] = "headword"
    if "phonetic" not in roles.values():
        return None
    return columns, roles


def main() -> int:
    variants = ("CURRENT", "ROWFIX", "ROWFIX+ZONE")
    headword_ok = Counter()
    headword_total = Counter()
    non_headword_vocab = Counter()
    detail: dict[str, list[str]] = {v: [] for v in variants}

    for ds_dir in sorted((ROOT / "data" / "datasets").iterdir()):
        path = ds_dir / "dataset.json"
        if not path.exists():
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        for page in doc.get("pages", []):
            blocks = list(page.get("blocks", []))
            if not blocks:
                continue
            geometry = _glossary_columns(blocks)
            if geometry is None:
                continue
            columns, roles = geometry
            # the headword column = the leftmost column that is not the
            # page-number gutter
            hw_cols = [i for i, r in roles.items() if r == "headword"]
            if not hw_cols:
                continue
            hw_col = min(hw_cols)
            headword_ids = {
                b.get("block_id")
                for b in blocks
                if _rect(b) and _col_of(columns, _center_x(b)) == hw_col
            }
            headword_total[ds_dir.name] += len(headword_ids)

            index: dict[str, str] = {}
            for ev in detect_headings(blocks):
                if ev.block_id:
                    index.setdefault(ev.block_id, ev.classification)

            for variant in variants:
                if variant == "CURRENT":
                    ct.group_blocks_by_row = lr.group_blocks_by_row
                    idx = dict(index)
                else:
                    ct.group_blocks_by_row = lambda bl: _group(bl, _fixed_same_band)
                    idx = dict(index)
                    if variant == "ROWFIX+ZONE":
                        # the glossary banner opens the vocabulary zone
                        for ev in detect_headings(blocks):
                            if not ev.block_id:
                                continue
                            up = (ev.raw_text or "").strip().upper()
                            if up == "GLOSSARY":
                                idx[ev.block_id] = "glossary"
                            elif up == "WORDLIST":
                                idx[ev.block_id] = "wordlist"
                typed = {
                    c["block_id"]: c for c in assign_regions(blocks, heading_index=idx)
                }
                ok = 0
                bad = 0
                for bid in headword_ids:
                    c = typed.get(bid)
                    if c is None:
                        continue
                    if c.get("content_type") == "vocabulary":
                        ok += 1
                for b in blocks:
                    bid = b.get("block_id")
                    if bid in headword_ids:
                        continue
                    col = _col_of(columns, _center_x(b)) if _rect(b) else None
                    role = roles.get(col) if col is not None else None
                    if role in ("phonetic", "gloss", "unit_marker"):
                        c = typed.get(bid) or {}
                        if c.get("content_type") == "vocabulary":
                            bad += 1
                headword_ok[variant] += ok
                non_headword_vocab[variant] += bad
                detail[variant].append(
                    f"{ds_dir.name} p{page.get('page_number')}: "
                    f"headwords {ok}/{len(headword_ids)}  "
                    f"non-headword published as vocabulary {bad}"
                )

    print("=== headword cells typed as vocabulary (per variant) ===")
    for v in variants:
        print(f"  {v:14} {headword_ok[v]}")
    print()
    print("=== non-headword cells wrongly typed as vocabulary ===")
    for v in variants:
        print(f"  {v:14} {non_headword_vocab[v]}")
    print()
    for v in variants:
        print(f"--- {v}")
        for line in detail[v]:
            print(f"    {line}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
