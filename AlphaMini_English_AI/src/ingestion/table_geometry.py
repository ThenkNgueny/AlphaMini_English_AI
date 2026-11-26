"""Geometry of the tables a textbook prints — rows, columns and roles.

Why this module exists
----------------------
A textbook prints its vocabulary as a **table**::

    | headword | transcription | Vietnamese gloss | unit |
    | apple    | /'æp1/      | quả táo         | U3   |
    | bag      | /bæg/       | cái túi         | U3   |

Reading such a table needs three facts, and none of them is a word of
the book:

* which cells share a **visual row** (the horizontal band);
* which **column** a cell belongs to (its x position);
* what **role** a column plays (headword / transcription / gloss / unit).

The role is what decides what is published: the headword is a
vocabulary *entry*, while the transcription, the gloss and the unit
marker are *attributes* of that entry.  Without the distinction the
transcription "/bæg/" and the gloss "cái túi" were published as
vocabulary items of their own and the real headwords were lost among
them.

Design rules
-------------
* **Geometry only.**  Bounding boxes and the text shape of the cells —
  never a page number, a book title or a list of words.
* **No heavy dependency.**  This module imports the standard library
  only, so it can be used from the ingestion layer *and* from the
  mapping layer without dragging ``rdflib`` or ``paddleocr`` into the
  import path.
* **Never destructive.**  The caller decides what to do with the roles;
  nothing is dropped here.
"""

from __future__ import annotations

__version__ = "1.0.0"

import re
from collections import Counter
from typing import Iterable

#: A visual row with at least this many cells is a **table row**.
#:
#: The cells of a table row are independent entries (the headword, the
#: transcription, the gloss and the unit of a glossary line).  A row
#: with one or two cells is ordinary page furniture (a banner, a page
#: number, a running head) and not a table.
TABLE_ROW_MIN_CELLS = 3

#: A transcription of a word: ``/bæg/`` or ``[bæg]``.
RE_PHONETIC_CELL = re.compile(r"^[/\[].*[/\]]$")

#: A unit marker of a vocabulary table: ``U3``, ``U 15``, ``∪6``, ``Ｕ11``.
#:
#: The OCR prints the union sign and the full-width ``U`` as well, so
#: all three shapes are accepted.
RE_UNIT_MARKER_CELL = re.compile(r"^[Uu∪Ｕ]\s*\d{1,2}$")

#: A block shorter than this is not *text* — it is a speck of the OCR
#: or the punctuation of a sentence.  Such blocks are ignored when the
#: median text height of a page is computed.
MIN_TEXT_HEIGHT_PX = 8.0


def block_rect(block: dict) -> tuple[float, float, float, float] | None:
    """The bounding rectangle of a block, normalised to ``(x0, y0, x1, y1)``.

    Canonical blocks store an 8-float polygon; some producers emit 4
    floats.  Returns ``None`` when the block carries no usable bbox.
    """
    bbox = (block.get("layout") or {}).get("bbox")
    if not bbox:
        return None
    try:
        values = [float(v) for v in bbox]
    except (TypeError, ValueError):
        return None
    if len(values) < 4:
        return None
    xs, ys = values[0::2], values[1::2]
    if not xs or not ys:
        return None
    return (min(xs), min(ys), max(xs), max(ys))


def cell_text(block: dict) -> str:
    """The text of a cell, stripped."""
    return (
        block.get("normalized_text")
        or block.get("raw_text")
        or block.get("text")
        or ""
    ).strip()


def cell_center_x(block: dict) -> float:
    """The horizontal centre of a cell (0 when it has no bbox)."""
    rect = block_rect(block)
    if rect is None:
        return 0.0
    return (rect[0] + rect[2]) / 2


def cluster_columns(blocks: Iterable[dict]) -> list[tuple[float, float]]:
    """Cluster the cells into columns, by their x position.

    The clustering is one-dimensional: the gaps between the sorted x
    centres are compared with the median gap, and a gap that is three
    times larger than the median opens a new column.  A table whose
    columns are far apart therefore yields one cluster per column.
    """
    xs = sorted(cell_center_x(b) for b in blocks if block_rect(b))
    if not xs:
        return []
    gaps = [(xs[i + 1] - xs[i], xs[i], xs[i + 1]) for i in range(len(xs) - 1)]
    median = sorted(g[0] for g in gaps)[len(gaps) // 2] if gaps else 0.0
    threshold = max(60.0, median * 3)
    columns: list[tuple[float, float]] = []
    start = prev = xs[0]
    for gap, _a, b in gaps:
        if gap > threshold:
            columns.append((start, prev))
            start = b
        prev = b
    columns.append((start, prev))
    return columns


def column_of(columns: list[tuple[float, float]], x: float) -> int:
    """Index of the column a point belongs to."""
    for i, (lo, hi) in enumerate(columns):
        if lo - 5 <= x <= hi + 5:
            return i
    if not columns:
        return 0
    return min(
        range(len(columns)),
        key=lambda i: min(abs(x - columns[i][0]), abs(x - columns[i][1])),
    )


def _assign_to_columns(
    cells: list[dict],
    reference: list[float],
) -> dict[int, dict]:
    """Assign the cells of one row to the columns of the table.

    The reference is the list of the column centres (ascending).  The
    assignment keeps the order — the leftmost cell goes to the leftmost
    column — and costs the distance between the cell and the centre of
    its column, so a row that is missing a cell does not shift every
    later cell one column to the left.
    """
    if not cells or not reference:
        return {}
    ordered = sorted(cells, key=cell_center_x)
    n, k = len(ordered), len(reference)
    # dp[i][j] = cheapest assignment of the first i cells to the first
    # j columns (each cell and each column used at most once).
    inf = float("inf")
    dp = [[inf] * (k + 1) for _ in range(n + 1)]
    back: list[list[tuple[int, int] | None]] = [[None] * (k + 1) for _ in range(n + 1)]
    dp[0][0] = 0.0
    for i in range(1, n + 1):
        for j in range(1, k + 1):
            # the j-th column stays empty
            if dp[i][j - 1] < inf:
                dp[i][j] = dp[i][j - 1]
                back[i][j] = (i, j - 1)
            # the i-th cell goes to the j-th column
            cost = abs(cell_center_x(ordered[i - 1]) - reference[j - 1])
            if dp[i - 1][j - 1] < inf and dp[i - 1][j - 1] + cost < dp[i][j]:
                dp[i][j] = dp[i - 1][j - 1] + cost
                back[i][j] = (i - 1, j - 1)
    out: dict[int, dict] = {}
    i, j = n, k
    while i > 0 and j > 0:
        prev = back[i][j]
        if prev is None:
            break
        pi, pj = prev
        if pj != j - 1 or pi != i - 1:
            # The cell was not assigned to this column.
            i, j = pi, pj
            continue
        out[j - 1] = ordered[i - 1]
        i, j = pi, pj
    return out


def block_height(block: dict) -> float:
    """The printed height of a block (``0`` when it has no bbox)."""
    rect = block_rect(block)
    if rect is None:
        return 0.0
    return rect[3] - rect[1]


def median_text_height(blocks: Iterable[dict]) -> float:
    """The median height of the *text* of a page.

    The books of the series are printed at different scales, so an
    absolute size says nothing; the size of a label **against the text
    of its own page** does.  A label printed under an illustration is
    at least as large as the running text; a label on a map, in a
    table of contents or in a caption is smaller.

    Blocks that are too small to be text (a speck of the OCR, the
    punctuation of a sentence) are ignored, so they do not drag the
    median down.
    """
    heights = sorted(
        height
        for height in (block_height(b) for b in blocks)
        if height >= MIN_TEXT_HEIGHT_PX
    )
    if not heights:
        return 0.0
    return heights[len(heights) // 2]


def column_groups(
    blocks: Iterable[dict],
    *,
    min_cells: int = 2,
) -> dict[str, list[str]]:
    """Map ``block_id -> ids of the other blocks in the same column``.

    A list of words printed **one under the other** ("window",
    "washing", "Wendy", "water" — the word cards of a phonics
    activity) is a column, not a row.  The row grouping alone cannot
    see it: every card is a row of its own.

    The column of a cell is the cluster of the x positions of the
    cells of the page; a cluster with at least :data:`min_cells` cells
    is a column.

    Returns:
        dict mapping ``block_id`` to the ids of its column (the cell
        itself included).  A cell without a column is not in the
        mapping.
    """
    items = [b for b in blocks if b.get("block_id")]
    if len(items) < min_cells:
        return {}
    columns = cluster_columns(items)
    if len(columns) < 2:
        return {}
    grouped: dict[int, list[dict]] = {}
    for block in items:
        centre = cell_center_x(block)
        for idx, (lo, hi) in enumerate(columns):
            if lo - 5 <= centre <= hi + 5:
                grouped.setdefault(idx, []).append(block)
                break
    out: dict[str, list[str]] = {}
    for cells in grouped.values():
        if len(cells) < min_cells:
            continue
        ids = [str(b.get("block_id") or "") for b in cells]
        for block_id in ids:
            out[block_id] = ids
    return out


def vocabulary_table_layout(blocks: Iterable[dict]) -> dict[str, dict]:
    """Role of every cell of a vocabulary table, by the table's geometry.

    The **role** of a column is read from what the column holds:

    * a column whose cells are transcriptions (``/bæg/``) is the
      transcription column;
    * a column whose cells are unit markers (``U3``) is the unit column;
    * the headword column is the column **left of** the transcription;
    * the gloss column is the column **right of** the transcription.

    The gloss is decided by *position*, not by the shape of the text: the
    OCR drops the diacritics of a Vietnamese gloss often enough that
    "con ngựa" arrives as "con nga", so a gloss column can hold cells
    without any Vietnamese letter at all.  The order of the columns
    (headword | transcription | gloss | unit) is what the book prints.

    The columns themselves are the **positions inside a row**, not the
    x clusters of the whole page: a table of a single row has no
    "x cluster" at all, and the banner that stands above the table
    would otherwise open a column of its own and shift every column to
    the right.  The cells of a row are aligned with the reference
    columns of the table, so a row that is missing a cell does not
    shift the cells after it.

    Returns:
        ``{block_id: {"role": ..., "row": [block_id, ...],
        "attributes": {...}}}`` for every cell of the table.  The
        ``attributes`` of a headword carry the transcription, the gloss
        and the unit marker printed in the other columns of its row.
        An empty mapping means the page does not hold a vocabulary table.
    """
    block_list = [b for b in blocks if b.get("block_id")]
    if not block_list:
        return {}

    from .layout_regions import group_blocks_by_row

    rows = group_blocks_by_row(block_list)
    table_rows: list[list[str]] = []
    seen: set[tuple[str, ...]] = set()
    for ids in rows.values():
        key = tuple(ids)
        if key in seen:
            continue
        seen.add(key)
        if len(ids) >= TABLE_ROW_MIN_CELLS:
            table_rows.append(list(ids))
    if not table_rows:
        return {}

    by_id = {str(b.get("block_id") or ""): b for b in block_list}
    # A cell without text carries no entry and no attribute.
    table_rows = [
        [bid for bid in ids if bid in by_id and cell_text(by_id[bid])]
        for ids in table_rows
    ]
    table_rows = [r for r in table_rows if len(r) >= TABLE_ROW_MIN_CELLS]
    if not table_rows:
        return {}

    # How many columns the table has: the number of cells the rows have
    # most often.  A row that lost a cell to the OCR does not shrink
    # the table.
    widths = Counter(len(r) for r in table_rows)
    best = max(widths.values())
    width = min(w for w, n in widths.items() if n == best)

    # The reference centres of the columns, taken from the rows that
    # have the full width.
    full_rows = [r for r in table_rows if len(r) == width]
    if not full_rows:
        return {}
    reference: list[float] = []
    for ordinal in range(width):
        centres = sorted(
            cell_center_x(by_id[sorted(r, key=lambda b: cell_center_x(by_id[b]))[ordinal]])
            for r in full_rows
        )
        reference.append(centres[len(centres) // 2])
    if len(reference) < 3:
        return {}

    # The cells of every row, assigned to the columns.
    columns: list[list[dict]] = [[] for _ in range(width)]
    row_of_block: dict[str, list[str]] = {}
    column_of_block: dict[str, int] = {}
    for ids in table_rows:
        cells = [by_id[bid] for bid in ids]
        assigned = _assign_to_columns(cells, reference)
        row = sorted(
            (b["block_id"] for b in assigned.values()),
            key=lambda bid: cell_center_x(by_id[bid]),
        )
        for ordinal, block in assigned.items():
            columns[ordinal].append(block)
            bid = str(block["block_id"])
            row_of_block[bid] = row
            column_of_block[bid] = ordinal

    # What each column holds.
    kinds_by_col: dict[int, Counter] = {}
    for ordinal, cells in enumerate(columns):
        kinds = Counter()
        for block in cells:
            text = cell_text(block)
            if RE_PHONETIC_CELL.match(text):
                kinds["phonetic"] += 1
            elif RE_UNIT_MARKER_CELL.match(text):
                kinds["unit_marker"] += 1
            else:
                kinds["plain"] += 1
        kinds_by_col[ordinal] = kinds

    def _role_candidates(kind: str) -> list[int]:
        out = []
        for ordinal, kinds in kinds_by_col.items():
            total = sum(kinds.values())
            if total and kinds[kind] and kinds[kind] >= total * 0.4:
                out.append(ordinal)
        return out

    # The transcription column marks the table.
    phonetic_cols = _role_candidates("phonetic")
    if not phonetic_cols:
        return {}
    phonetic_col = min(phonetic_cols)

    # The unit column holds the unit every entry belongs to.
    unit_cols = [c for c in _role_candidates("unit_marker") if c != phonetic_col]
    unit_col = unit_cols[0] if unit_cols else None

    left = [c for c in range(width) if c < phonetic_col and c != unit_col]
    if not left:
        return {}
    headword_col = max(left)
    right = [c for c in range(width) if c > phonetic_col and c != unit_col]
    gloss_col = min(right) if right else None

    out: dict[str, dict] = {}
    for ids in table_rows:
        row = row_of_block.get(ids[0], ids)
        attrs: dict[str, str] = {}
        for bid in row:
            block = by_id[bid]
            col = column_of_block.get(bid)
            if col is None:
                continue
            if col == headword_col:
                role = "headword"
            elif col == phonetic_col:
                role = "phonetic"
            elif unit_col is not None and col == unit_col:
                role = "unit_marker"
            elif gloss_col is not None and col == gloss_col:
                role = "gloss"
            else:
                continue
            out[bid] = {"role": role, "row": row}
            if role != "headword":
                attrs[role] = cell_text(block)
        for bid in row:
            entry = out.get(bid)
            if entry and entry["role"] == "headword" and attrs:
                entry["attributes"] = dict(attrs)
    return out


__all__ = [
    "TABLE_ROW_MIN_CELLS",
    "RE_PHONETIC_CELL",
    "RE_UNIT_MARKER_CELL",
    "MIN_TEXT_HEIGHT_PX",
    "block_rect",
    "block_height",
    "cell_text",
    "cell_center_x",
    "cluster_columns",
    "column_of",
    "column_groups",
    "median_text_height",
    "vocabulary_table_layout",
]
