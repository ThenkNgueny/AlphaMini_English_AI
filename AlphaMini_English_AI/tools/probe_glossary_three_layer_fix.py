#!/usr/bin/env python
"""Validate the three-layer fix for PHASE 28 before touching the source.

Three defects stack up and hide ~64 English headwords of the glossary:

T1  ``heading_detector`` maps the "GLOSSARY" banner onto ``section`` (the
    ``SECTION_CANONICAL`` table), so the taxonomy's *vocabulary zone*
    (``_VOCAB_HEADINGS``) never opens on the glossary pages.

T2  ``layout_regions._band_tolerance`` returns the *height of the row*
    whenever the incoming block does not overlap it, so every cell of a
    glossary table joins the **previous** row: the peers of a headword
    are the cells of the row above it.

T3  ``layout_regions.assemble_units`` merges the cells of two consecutive
    rows of the same column into one "unit", so the headwords become
    ``continuation_line`` records typed ``other`` and never reach the
    mapping stage.

This script monkey-patches the three defects and reports what changes.
"""
from __future__ import annotations

import collections
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.ingestion import layout_regions as lr  # noqa: E402
from src.ingestion.content_taxonomy import assign_regions  # noqa: E402
from src.structure.heading_detector import detect_headings  # noqa: E402

RE_PHONETIC = re.compile(r"^[/\\[].*[/\\]]$")
RE_UNIT_MARKER = re.compile(r"^[Uu∪Ｕ]\s*\d{1,2}$")


# --------------------------------------------------------------------------
# T2 — a block that does not overlap the row band is NOT a cell of that row
# --------------------------------------------------------------------------
def _band_tolerance_fixed(rect, row_rects):
    top = max(r[1] for r in row_rects)
    bottom = min(r[3] for r in row_rects)
    if bottom > top:
        # The block must *reach into* the band.  A block that lies
        # entirely below the band is the next row of a table.
        if rect[3] > bottom + lr.FLAT_BAND_TOLERANCE:
            return 0.0
        if rect[1] < top - lr.FLAT_BAND_TOLERANCE:
            return 0.0
        return bottom - top
    if abs(rect[1] - top) <= lr.FLAT_BAND_TOLERANCE and abs(rect[3] - bottom) <= lr.FLAT_BAND_TOLERANCE:
        return 1.0
    return 0.0


# --------------------------------------------------------------------------
# T3 — a table cell is never the continuation of the cell above it
# --------------------------------------------------------------------------
_TABLE_ROW_MIN_CELLS = 3


def _install_t3():
    original = lr._find_predecessor
    row_size: dict[str, int] = {}

    def patched(units, rect, text, max_gap):
        for unit in reversed(units):
            prev_ids = unit.get("block_ids") or []
            if prev_ids and row_size.get(prev_ids[0], 1) >= _TABLE_ROW_MIN_CELLS:
                continue
            break
        return original(units, rect, text, max_gap)

    def assemble_units(blocks):
        items = [b for b in blocks if lr._rect_text(b)]
        row_size.clear()
        if items:
            index = lr.group_blocks_by_row(items)
            for ids in index.values():
                for bid in ids:
                    row_size[bid] = len(ids)
        return original_assemble(blocks)

    global original_assemble
    original_assemble = lr.assemble_units
    lr._find_predecessor = patched
    lr.assemble_units = assemble_units
    return original_assemble


def _install_t2():
    lr._band_tolerance = _band_tolerance_fixed


def _restore(original_assemble, original_tolerance, original_predecessor):
    lr._band_tolerance = original_tolerance
    lr._find_predecessor = original_predecessor
    lr.assemble_units = original_assemble


def _column_roles(blocks):
    """Cluster the x of the cells into columns; return the role of each."""
    xs = sorted(
        ((sum((b.get("bbox") or [0] * 8)[0::2]) / 4.0), i, b)
        for i, b in enumerate(blocks)
    )
    if not xs:
        return []
    cols: list[list[tuple[float, dict]]] = [[(xs[0][0], xs[0][2])]]
    gaps = [xs[i + 1][0] - xs[i][0] for i in range(len(xs) - 1)]
    median = sorted(gaps)[len(gaps) // 2] if gaps else 0.0
    threshold = max(60.0, median * 3)
    for (_x, _i, b), (nx, _ni, _nb) in zip(xs, xs[1:]):
        if nx - _x > threshold:
            cols.append([(nx, _nb)])
        else:
            cols[-1].append((nx, _nb))
    out = []
    for col in cols:
        texts = [(b.get("normalized_text") or "").strip() for _x, b in col]
        role = "headword"
        if sum(1 for t in texts if RE_PHONETIC.match(t)) * 2 >= len(texts):
            role = "phonetic"
        elif sum(1 for t in texts if RE_UNIT_MARKER.match(t)) * 2 >= len(texts):
            role = "unit_marker"
        elif sum(1 for t in texts if any(ord(c) > 127 for c in t)) * 2 >= len(texts):
            role = "gloss"
        out.append((role, len(texts), col))
    return out


def _measure(label: str) -> None:
    total_head = 0
    typed_vocab = 0
    published_shape = collections.Counter()
    for ds_dir in sorted((ROOT / "data" / "datasets").iterdir()):
        path = ds_dir / "dataset.json"
        if not path.is_file():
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
            typed = {c["block_id"]: c for c in assign_regions(blocks, heading_index=index)}
            roles = _column_roles(blocks)
            if not any(r == "phonetic" for r, _n, _c in roles):
                continue
            hw_cols = [i for i, (r, _n, _c) in enumerate(roles) if r == "headword" and _n >= 5]
            if not hw_cols:
                continue
            hw_col = hw_cols[0]
            for i, (_role, _n, col) in enumerate(roles):
                if i != hw_col:
                    continue
                for _x, b in col:
                    total_head += 1
                    t = typed.get(b.get("block_id"), {})
                    if t.get("content_type") == "vocabulary":
                        typed_vocab += 1
    print(f"  {label:12} headword cells={total_head:4}  typed vocabulary={typed_vocab:4}")


def main() -> int:
    print("=== headword cells typed as vocabulary (glossary tables) ===")
    _measure("CURRENT")

    original_assemble = lr.assemble_units
    original_tolerance = lr._band_tolerance
    original_predecessor = lr._find_predecessor
    try:
        _install_t2()
        _measure("T2 rows")
        _install_t3()
        _measure("T2+T3")
    finally:
        _restore(original_assemble, original_tolerance, original_predecessor)

    _measure("CURRENT again")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
