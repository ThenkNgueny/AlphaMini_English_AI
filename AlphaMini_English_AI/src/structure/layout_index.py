"""Structural detection of *index / table* pages.

Why this module exists
----------------------
A textbook volume opens with a "Book map" (a table of contents laid out
as a **table**: one row per unit, one column per learning strand, and a
column of page references).  The OCR of such a page yields blocks that
look exactly like headings::

    row 0:  'Unit'   'Phonics'   'Vocabulary'   'Sentence patterns'   'Page'
    row 1:  '1'      'Bb'        'ball, bike…'  "Hi, I'm Bill."       '12'
    row 2:  '2'      'Cc'        'cake, car…'   'I have a car.'       '14'

Two of those cells used to be read as a *Unit banner*: the cell "Unit"
and the cell "1" below it were joined into the heading ``"Unit 1"``
(:func:`src.structure.heading_detector._join_split_markers`).  The
consequence was a hierarchy that was **inverted**::

    GS-LESSON-U1-1   parent -> GS-UNIT-10     (phantom unit from a table)

and 68 headings of the real book were dropped as orphans because their
phantom container had no Lesson above it.

The rule that fixes it
----------------------
A table of contents is recognised by its **layout**, not by its text:

* the page is laid out in a **grid**: several rows that each carry
  three or more cells on the same text baseline;
* one **column** of that grid holds a strictly increasing sequence of
  bare numbers — the page references.

Both signals are properties of the *page*, so the rule works for every
book, every grade and every volume, and it never depends on a unit
number, a title or a page number.

What this module deliberately does **not** do
---------------------------------------------
It does not look at the *content* of the cells.  A real page of a book
can also contain a grid (an exercise with three columns of options), so
the grid alone is not enough — the increasing reference column is what
makes it an index.  And a page whose grid has no reference column (a
worksheet) is *not* an index: its cells may legitimately be headings.

API
---
:func:`index_page_numbers` returns the set of pages that are index
pages.  :func:`is_index_grid_page` answers the same question for a
single page.
"""
from __future__ import annotations

__version__ = "1.0.0"

import collections
import re
from typing import Iterable, Sequence

#: Two blocks belong to the same *text row* when their baselines are
#: closer than this fraction of the page height.  The OCR of a table
#: keeps the cells of a row on the same baseline; the cells of two
#: consecutive rows are further apart than this.
ROW_BASELINE_TOLERANCE = 0.02

#: Width (in pixels) of one column slot when the columns of a grid are
#: counted.  A cell belongs to the column whose left edge is the nearest
#: multiple of this value.
COLUMN_SLOT_WIDTH = 60.0

#: A grid row must carry at least this many cells to count as a row of
#: a table.
MIN_GRID_CELLS = 3

#: The grid must have at least this many rows before the page is
#: considered a table at all.
MIN_GRID_ROWS = 4

#: The reference column must hold at least this many *strictly
#: increasing* numbers.
MIN_REFERENCE_ROWS = 4

#: ...and they must span at least this many integers, so a column of
#: small numbers ("1", "2", "3", "4" — a numbered list) is not mistaken
#: for a page-reference column.
MIN_REFERENCE_SPREAD = 10

#: A bare number — a cell that holds nothing but digits.
_BARE_NUMBER = re.compile(r"^\d{1,3}$")


def _bbox(block: dict) -> tuple[float, float, float, float] | None:
    """The bounding box of a block, or ``None`` when it has no geometry."""
    layout = block.get("layout") or {}
    raw = layout.get("bbox")
    if not raw or len(raw) < 4:
        return None
    try:
        x0, y0, x1, y1 = (float(v) for v in raw[:4])
    except (TypeError, ValueError):
        return None
    if x1 < x0:
        x0, x1 = x1, x0
    if y1 < y0:
        y0, y1 = y1, y0
    return (x0, y0, x1, y1)


def _page_height(blocks: Sequence[dict]) -> float:
    """The height of the page, taken from the blocks themselves."""
    best = 0.0
    for block in blocks:
        layout = block.get("layout") or {}
        try:
            height = float(layout.get("page_height") or 0.0)
        except (TypeError, ValueError):
            height = 0.0
        if height > best:
            best = height
    return best


def _rows(blocks: Sequence[dict], page_height: float) -> list[list[tuple[tuple[float, float, float, float], str]]]:
    """Group the blocks of a page into *text rows*.

    A row is a set of blocks that share a text baseline.  The blocks
    are sorted by their vertical position first, so the result is
    deterministic.
    """
    items: list[tuple[tuple[float, float, float, float], str]] = []
    for block in blocks:
        text = (block.get("normalized_text") or block.get("raw_text") or "").strip()
        rect = _bbox(block)
        if text and rect:
            items.append((rect, text))
    items.sort(key=lambda item: (item[0][1], item[0][0]))

    tolerance = page_height * ROW_BASELINE_TOLERANCE
    rows: list[list[tuple[tuple[float, float, float, float], str]]] = []
    baselines: list[float] = []
    for rect, text in items:
        if rows and abs(rect[1] - baselines[-1]) <= tolerance:
            rows[-1].append((rect, text))
            baselines[-1] = (baselines[-1] + rect[1]) / 2.0
        else:
            rows.append([(rect, text)])
            baselines.append(rect[1])
    return rows


def _reference_column_length(grid_rows: Sequence[Sequence]) -> int:
    """Length of the longest strictly increasing column of bare numbers."""
    columns: dict[int, list[int]] = collections.defaultdict(list)
    for cells in grid_rows:
        for rect, text in cells:
            match = _BARE_NUMBER.match(text)
            if match:
                columns[int(rect[0] // COLUMN_SLOT_WIDTH)].append(int(match.group(0)))

    best = 0
    for values in columns.values():
        values.sort()
        increasing: list[int] = []
        for value in values:
            if not increasing or value > increasing[-1]:
                increasing.append(value)
        if (
            len(increasing) >= MIN_REFERENCE_ROWS
            and increasing[-1] - increasing[0] >= MIN_REFERENCE_SPREAD
        ):
            best = max(best, len(increasing))
    return best


def is_index_grid_page(blocks: Sequence[dict]) -> bool:
    """True when the blocks of a page form an *index / table of contents*.

    The page must

    * contain at least :data:`MIN_GRID_ROWS` rows of at least
      :data:`MIN_GRID_CELLS` cells each, and
    * one of the columns of that grid must hold at least
      :data:`MIN_REFERENCE_ROWS` strictly increasing bare numbers that
      span at least :data:`MIN_REFERENCE_SPREAD` integers.

    The rule is purely geometric: it reads no label, no title and no
    page number, so it applies to every book of the series.
    """
    if not blocks:
        return False
    page_height = _page_height(blocks)
    if page_height <= 0:
        return False
    rows = _rows(blocks, page_height)
    grid = [cells for cells in rows if len(cells) >= MIN_GRID_CELLS]
    if len(grid) < MIN_GRID_ROWS:
        return False
    return _reference_column_length(grid) >= MIN_REFERENCE_ROWS


def index_page_numbers(blocks: Iterable[dict]) -> set[int]:
    """The page numbers that are index / table-of-contents pages."""
    by_page: dict[int, list[dict]] = collections.defaultdict(list)
    for block in blocks:
        try:
            page = int(block.get("page_number", 0) or 0)
        except (TypeError, ValueError):
            continue
        by_page[page].append(block)
    return {
        page
        for page, page_blocks in by_page.items()
        if is_index_grid_page(page_blocks)
    }


__all__ = [
    "COLUMN_SLOT_WIDTH",
    "MIN_GRID_CELLS",
    "MIN_GRID_ROWS",
    "MIN_REFERENCE_ROWS",
    "MIN_REFERENCE_SPREAD",
    "ROW_BASELINE_TOLERANCE",
    "index_page_numbers",
    "is_index_grid_page",
]
