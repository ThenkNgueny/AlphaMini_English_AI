"""Layout-aware line / row assembly for Stage 1.

Why this module exists
----------------------
The canonical store keeps **one block per OCR text line**.  A sentence in
the book usually spans several lines::

    'I play volleyball at'   (x 860..1159)
    'break time. What'       (x 862..1147)
    'about you, Minh?'       (x 860..1149)

and a vocabulary table is several cells that share **one visual row**::

    'My school things' | 'black' | 'blue' | 'brown' | 'orange'

Downstream consumers (KB entity extraction, RAG chunking, human review)
need the *sentence* and the *table row* — not the raw line.  Without this
step a sentence arrives as three fragments and a vocabulary list arrives
as four unrelated tokens.

What this module provides
-------------------------
1. :func:`assemble_units` — groups raw lines into logical **units**
   (a full sentence, a table cell, a label).  Every unit keeps the ids of
   the lines it was built from, so nothing is lost and each unit can be
   traced back to its exact bbox in the PDF.
2. :func:`group_rows` — groups units that share one visual row, which is
   how a vocabulary table is laid out.

Design rules
------------
* **Geometry only.**  Bounding boxes + reading order.  No page number,
  unit title or file name is ever hard-coded.
* **Never destructive.**  Units reference their source lines; the raw
  blocks stay in the Dataset next to them.
* **Conservative joins.**  A line is only appended to a predecessor when
  the evidence is unambiguous: same column, no sentence terminator at the
  end of the predecessor, compatible widths.  Otherwise the lines stay
  separate and the classifier marks them ``needs_review``.
"""

from __future__ import annotations

__version__ = "1.2.0"

import re
import statistics
from typing import Iterable

from .table_geometry import TABLE_ROW_MIN_CELLS

# ---------------------------------------------------------------------------
# Tunables (geometry only — no book-specific knowledge)
# ---------------------------------------------------------------------------

#: Maximum vertical gap between two lines of the same column, expressed as a
#: multiple of the median line height of the page.  Multi-column pages
#: interleave the columns in reading order, so the gap between two lines of
#: the *same* column can be as large as a full line height.
MAX_LINE_GAP_FACTOR = 1.10

#: Lower bound for the vertical gap threshold (px), so tiny text does not
#: produce a threshold of zero.
MIN_LINE_GAP = 24.0

#: How much two consecutive lines may overlap vertically, expressed as a
#: fraction of the previous line height.  Large fonts ("UNIT 10") produce
#: boxes that overlap by tens of pixels; without this tolerance every
#: multi-line title would be split.
MAX_VERTICAL_OVERLAP_FACTOR = 0.35

#: A continuation line must overlap the previous line horizontally by at
#: least this fraction of the narrower box.
MIN_HORIZONTAL_OVERLAP = 0.50

#: Width ratio window for two lines to belong to the same text run.
MIN_WIDTH_RATIO = 0.45
MAX_WIDTH_RATIO = 2.20

#: Two vertical bands belong to the same visual row when they overlap by at
#: least this fraction of the smaller band.
ROW_BAND_OVERLAP = 0.50

#: Tolerance (px) used when the OCR boxes of a text line have zero height
#: (``y0 == y1``) — very common for single-line OCR polygons.
FLAT_BAND_TOLERANCE = 12.0

#: Terminal punctuation that closes an utterance.
_TERMINALS = (".", "!", "?", "…", "»")

#: Characters that may legitimately continue the previous line.
_CONTINUATION_CHARS = ("-", "(", "[")

#: A word of the language — the shape of a printed token.
_WORD = re.compile(r"[A-Za-zÀ-ỹ][A-Za-zÀ-ỹ'’-]*")

#: A **dialogue turn** — a speaker label followed by its utterance
#: ("A: I think", "Teacher: Good morning").  A turn is a complete
#: utterance of its own: it never continues the line above it.
#:
#: The colon may be followed by a space or not ("A: I think" and
#: "A:I think" are the same turn), and the turn must carry an
#: utterance after the label.
_SPEAKER_TURN = re.compile(
    r"^\s*(?:[A-Z][A-Za-zÀ-ỹ]{0,20}|[A-Z]{1,3})\s*:\s*\S"
)

#: An **entry label** — the label that opens a line: a speaker label
#: ("A:", "Teacher:"), a field label ("Food:", "Hotel:") or an item
#: marker in front of one ("3. A:", "2.A:").
#:
#: Unlike :data:`_SPEAKER_TURN` the label may sit **behind** an item
#: marker, because a printed exercise row prints the number of the row
#: before the label of its cell ("3. A: What colour").
#:
#: The label must **open** the line: a colon in the middle of a line is
#: not a label (``"Mã số ISBN: 978-..."``  — the colon belongs to the
#: abbreviation, and ``"SÔ ĐKXB: 5-2022/..."`` is the same).
#:
#: A label may hold **several words** ("How to get there: (2)") — but
#: only when the words after the first are written in lower case.  An
#: abbreviation is printed in capitals ("ĐKXB", "ISBN") and is part of
#: the sentence, not a label of its own.
_ENTRY_LABEL = re.compile(
    r"^\s*(?:\d{1,2}\s*[.)]\s*)?"
    r"([A-ZÀ-ỹ][\wÀ-ỹ'’-]*"
    r"(?:\s+[a-z][\w'’-]*){0,3})"
    r"\s*:\s*\S"
)


def _words(text: str) -> list[str]:
    return _WORD.findall(text or "")


def _is_closed_single_token(text: str) -> bool:
    """True for a single word that already closes an utterance.

    ``"noodles."`` — one word plus a sentence terminator.  Such a line
    is the **tail** of a sentence that was printed over two lines, not
    a cell of its own: a textbook that prints a headword in a table
    never puts a full stop behind it.
    """
    stripped = (text or "").strip()
    if not stripped or not stripped.endswith(_TERMINALS):
        return False
    return len(_words(stripped)) == 1


def _is_speaker_turn(text: str) -> bool:
    """True when the line opens with a speaker label."""
    return bool(_SPEAKER_TURN.match(text or ""))


# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------


def _to_rect(bbox: object) -> tuple[float, float, float, float] | None:
    """Normalise a canonical bbox into ``(x0, y0, x1, y1)``.

    Canonical stores an 8-float polygon; some producers emit 4 floats.
    """
    if not bbox:
        return None
    try:
        values = [float(v) for v in bbox]
    except (TypeError, ValueError):
        return None
    if len(values) < 4:
        return None
    xs = values[0::2]
    ys = values[1::2]
    if not xs or not ys:
        return None
    return (min(xs), min(ys), max(xs), max(ys))


def _rect_text(block: dict) -> str:
    return (
        block.get("normalized_text")
        or block.get("raw_text")
        or block.get("text")
        or ""
    ).strip()


def block_rect(block: dict) -> tuple[float, float, float, float] | None:
    """The bounding rectangle of a block, normalised to ``(x0, y0, x1, y1)``.

    Public accessor for the modules that reason about the geometry of a
    record (the taxonomy, the audit tools).  Returns ``None`` when the
    block carries no usable bbox.
    """
    return _to_rect((block.get("layout") or {}).get("bbox"))


def _width(rect: tuple[float, float, float, float]) -> float:
    return rect[2] - rect[0]


def _height(rect: tuple[float, float, float, float]) -> float:
    return rect[3] - rect[1]


def _horizontal_overlap(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> float:
    overlap = min(a[2], b[2]) - max(a[0], b[0])
    if overlap <= 0:
        return 0.0
    narrow = min(_width(a), _width(b))
    if narrow <= 0:
        return 0.0
    return overlap / narrow


def _ends_with_terminator(text: str) -> bool:
    stripped = text.rstrip()
    return bool(stripped) and stripped.endswith(_TERMINALS)


def _is_punctuation_fragment(text: str) -> bool:
    stripped = text.strip()
    return bool(stripped) and not any(ch.isalnum() for ch in stripped)


def _entry_labels(text: str) -> list[str]:
    """The labels that **open** this line ("A:", "Food:", "3. A:").

    A label is the head of an entry: a speaker ("A: What colour"), a
    field of a writing frame ("Food: (4)", "How to get there: (2)"), or
    an item marker in front of one ("3. A: What colour").

    Only a label at the **start** of the line counts.  A colon in the
    middle of a line belongs to the word it follows — ``"Mã số ISBN:
    978-604-0-29474-6"`` is a bibliographic line, not an entry — so
    the pattern is anchored and the label must be followed by text.

    A label may hold several words, but the words after the first are
    written in lower case: an abbreviation is printed in capitals
    (``"ĐKXB"``, ``"ISBN"``) and is part of the sentence it appears in.
    """
    stripped = (text or "").strip()
    if not stripped:
        return []
    match = _ENTRY_LABEL.match(stripped)
    if not match:
        return []
    label = match.group(1).strip()
    if not label or re.fullmatch(r"[\d.]+", label):
        return []
    return [label]


def _join_text(left: str, right: str) -> str:
    if not left:
        return right
    if not right:
        return left
    if left.endswith(_CONTINUATION_CHARS):
        return left + right
    if right.startswith((",", ".", "!", "?", ";", ":", ")", "]", "'", "’")):
        return left + right
    return f"{left} {right}"


# ---------------------------------------------------------------------------
# Unit assembly
# ---------------------------------------------------------------------------


def assemble_units(blocks: Iterable[dict]) -> list[dict]:
    """Group raw text lines into logical units using page geometry.

    Args:
        blocks: canonical blocks of one page (any order — they are sorted
            by ``layout.reading_order`` internally).

    Returns:
        list of unit dicts, ordered by reading order.  Each unit has::

            unit_id       stable id, derived from its first source line
            text          the joined text
            raw_text      the joined raw text (uncleaned)
            block_ids     ids of every source line
            layout        {bbox, reading_order, coordinate_space}
            quality       {confidence, needs_review, review_reasons}
            page_number   source page
    """
    items = [b for b in blocks if _rect_text(b)]
    if not items:
        return []

    def sort_key(block: dict) -> tuple[int, float]:
        layout = block.get("layout") or {}
        order = layout.get("reading_order")
        try:
            order = int(order)
        except (TypeError, ValueError):
            order = 0
        rect = _to_rect(layout.get("bbox"))
        y = rect[1] if rect else 0.0
        return (order, y)

    items.sort(key=sort_key)

    heights = []
    for block in items:
        rect = _to_rect((block.get("layout") or {}).get("bbox"))
        if rect:
            heights.append(_height(rect))
    median_height = statistics.median(heights) if heights else 0.0
    max_gap = max(MIN_LINE_GAP, median_height * MAX_LINE_GAP_FACTOR)

    units: list[dict] = []
    #: The blocks that are cells of a **table row** (see
    #: :data:`TABLE_ROW_MIN_CELLS`).  A table cell is a complete unit of
    #: its own: it is never appended to the cell above it and it never
    #: absorbs the line below it.
    table_cells = _table_cell_ids(items)
    for block in items:
        rect = _to_rect((block.get("layout") or {}).get("bbox"))
        text = _rect_text(block)
        raw = (block.get("raw_text") or text).strip()
        block_id = block.get("block_id", "")

        target = _find_wrapped_cell_predecessor(units, rect, text, max_gap)
        if target is None and block_id not in table_cells:
            target = _find_predecessor(units, rect, text, max_gap)
        if target is not None:
            unit = target
            unit["text"] = _join_text(unit["text"], text)
            unit["raw_text"] = _join_text(unit["raw_text"], raw)
            unit["block_ids"].append(block_id)
            unit.setdefault("_members", []).append(block)
            if rect:
                unit["_rect"] = _union_rect(unit.get("_rect"), rect)
            unit["_confidence"] = min(unit["_confidence"], _confidence(block))
            continue
        unit = {
            "unit_id": f"u-{block_id}" if block_id else f"u-{len(units):04d}",
            "text": text,
            "raw_text": raw,
            "block_ids": [block_id],
            "_members": [block],
            "page_number": block.get("page_number"),
            "layout": dict(block.get("layout") or {}),
            "quality": dict(block.get("quality") or {}),
            "_rect": rect,
            "_confidence": _confidence(block),
            "_table_cell": block_id in table_cells,
        }
        units.append(unit)

    # Finalise: stable layout + quality
    for unit in units:
        rect = unit.pop("_rect", None)
        confidence = unit.pop("_confidence", 0.0)
        unit.pop("_members", None)
        layout = unit["layout"]
        if rect:
            layout["bbox"] = _rect_to_bbox(rect)
            layout.setdefault("coordinate_space", "cleaned_image_pixel")
        # A block without a ``block_id`` still contributes to the unit;
        # the reading order is therefore derived from the unit's own
        # members, falling back to the unit index.  The members are
        # tracked by identity, not by id, because a block without an
        # id is still a real source line.
        members = unit.get("_members") or []
        orders = [_reading_order(b) for b in members]
        layout["reading_order"] = min(orders) if orders else 0
        quality = unit["quality"]
        quality["confidence"] = confidence
        quality.setdefault("needs_review", False)
        quality.setdefault("review_reasons", [])
        unit["block_id"] = unit["unit_id"]
        unit["normalized_text"] = unit["text"]

    return units


def _table_cell_ids(blocks: list[dict]) -> set[str]:
    """Ids of the blocks that are cells of a **table row**.

    A visual row that holds at least :data:`TABLE_ROW_MIN_CELLS` cells
    is a table: the cells are independent entries (the headword, the
    transcription, the gloss and the unit of a glossary line), so the
    assembly must not join them into one text.

    The row grouping is read from the geometry only — no page number,
    no book, no heading name.
    """
    rows = group_blocks_by_row(blocks)
    out: set[str] = set()
    for ids in rows.values():
        if len(ids) >= TABLE_ROW_MIN_CELLS:
            out.update(i for i in ids if i)
    return out


def _find_predecessor(
    units: list[dict],
    rect: tuple[float, float, float, float] | None,
    text: str,
    max_gap: float,
) -> dict | None:
    """Return the unit this line continues, or ``None``.

    The search walks the units backwards because multi-column pages
    interleave the columns in reading order — the geometric predecessor
    is not always the previous unit in the list.
    """
    if rect is None or not units:
        return None

    fragment = len(text) <= 4
    punctuation_fragment = fragment and _is_punctuation_fragment(text)

    for unit in reversed(units):
        # A table cell is a complete unit: it never absorbs the line
        # below it.  Without this the cells of a glossary column were
        # merged into one long text ("apple bag ball banana …") and the
        # headwords became ``continuation_line`` records of the first
        # cell — the whole table was lost.
        if unit.get("_table_cell"):
            continue
        prev_rect = unit.get("_rect")
        if prev_rect is None:
            continue
        prev_text = unit.get("text", "")

        # A finished utterance is never continued.
        if not punctuation_fragment and _ends_with_terminator(prev_text):
            continue

        # Two **entries** are never one text.
        #
        # A line that opens with a label ("B: They're", "Food: (5)") is
        # the head of its own entry.  When the line above already holds
        # a label ("3. A: What colour", "Food: (4)") the two lines are
        # two cells of a printed table — the question and its answer, or
        # two fields of a writing frame — and joining them destroys the
        # pair: the second entry disappears from the record and the
        # knowledge base can no longer tell a question from its answer.
        #
        # The label of the line above may sit behind an item marker
        # ("3. A:"), so both lines are read with :func:`_entry_labels`.
        if _entry_labels(text) and _entry_labels(prev_text):
            continue

        # Strictly below the predecessor, and close enough.
        gap = rect[1] - prev_rect[3]
        if rect[1] < prev_rect[1]:
            continue
        # Overlapping boxes (large fonts) are allowed up to a tolerance.
        prev_height = _height(prev_rect)
        overlap_tolerance = prev_height * MAX_VERTICAL_OVERLAP_FACTOR
        if not (-overlap_tolerance <= gap <= max_gap):
            continue

        if punctuation_fragment:
            # Only a trailing punctuation mark may hang off the previous
            # line ("... May I" + "?").  Never merge a stray number.
            if not prev_text or not prev_text[-1].isalnum():
                continue
            return unit

        # Same column: the lines must overlap horizontally.
        overlap = _horizontal_overlap(prev_rect, rect)
        if overlap < MIN_HORIZONTAL_OVERLAP:
            continue

        # Compatible widths — a narrow cell is NOT a continuation of a
        # wide line (that is a table cell next to a paragraph).
        prev_width = _width(prev_rect)
        cur_width = _width(rect)
        if prev_width <= 0 or cur_width <= 0:
            continue
        ratio = cur_width / prev_width
        if not (MIN_WIDTH_RATIO <= ratio <= MAX_WIDTH_RATIO):
            continue

        return unit

    return None


def _find_wrapped_cell_predecessor(
    units: list[dict],
    rect: tuple[float, float, float, float] | None,
    text: str,
    max_gap: float,
) -> dict | None:
    """Return the **table cell** this line continues, or ``None``.

    A textbook prints the content of one table cell over **two lines**
    when the cell is narrow::

        | She's having |
        |   noodles.   |

    The OCR reads two blocks, but the book printed one cell.  The
    second line then looks like a single word that closes an utterance
    ("noodles.") and the taxonomy reads it as a headword — a word that
    never reaches the knowledge base.

    The line below is the tail of the cell only when **all** of these
    hold (every signal is geometric or shape-based — no book, no page,
    no unit name):

    1. the line is a **closed single token** ("noodles.") — one word
       plus a sentence terminator;
    2. the cell above it **does not end** an utterance ("She's having")
       — a finished cell never continues;
    3. the cell above it holds **at least two words** — a one-word cell
       is a headword of its own, not the first half of a sentence;
    4. the cell above it is **not** a dialogue turn ("A: I think") —
       two turns are two utterances;
    5. both lines are **cells of the same table** (a row of at least
       :data:`TABLE_ROW_MIN_CELLS` cells);
    6. both lines are in the **same column** and **adjacent
       vertically**.

    A cell of a glossary ("apple | /ˈæp.əl/ | quả táo") never matches:
    its headword does not end with a full stop, and the cell above it
    is not the first half of a sentence.
    """
    if rect is None or not units:
        return None
    if not _is_closed_single_token(text):
        return None

    for unit in reversed(units):
        if not unit.get("_table_cell"):
            continue
        prev_rect = unit.get("_rect")
        if prev_rect is None:
            continue
        prev_text = (unit.get("text") or "").strip()
        if not prev_text:
            continue
        # A finished cell is never continued.
        if _ends_with_terminator(prev_text):
            continue
        # A dialogue turn is an utterance of its own.
        if _is_speaker_turn(prev_text):
            continue
        # A one-word cell is a headword, not the first half of a
        # sentence.
        if len(_words(prev_text)) < 2:
            continue
        # Same column.
        if _horizontal_overlap(prev_rect, rect) < MIN_HORIZONTAL_OVERLAP:
            continue
        # Directly below the cell above, close enough.
        gap = rect[1] - prev_rect[3]
        tolerance = _height(prev_rect) * MAX_VERTICAL_OVERLAP_FACTOR
        if not (-tolerance <= gap <= max_gap):
            continue
        return unit

    return None


def _union_rect(
    a: tuple[float, float, float, float] | None,
    b: tuple[float, float, float, float] | None,
) -> tuple[float, float, float, float] | None:
    if a is None:
        return b
    if b is None:
        return a
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def _rect_to_bbox(rect: tuple[float, float, float, float]) -> list[float]:
    x0, y0, x1, y1 = rect
    return [x0, y0, x1, y0, x1, y1, x0, y1]


def _confidence(block: dict) -> float:
    quality = block.get("quality") or {}
    try:
        return float(quality.get("confidence") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _reading_order(block: dict) -> int:
    layout = block.get("layout") or {}
    try:
        return int(layout.get("reading_order") or 0)
    except (TypeError, ValueError):
        return 0


# ---------------------------------------------------------------------------
# Row grouping
# ---------------------------------------------------------------------------


def group_rows(units: list[dict]) -> list[list[dict]]:
    """Group units that share one visual row.

    A vocabulary table is laid out as several cells on the same horizontal
    band.  Grouping them lets the classifier recognise a word list instead
    of a set of unrelated single tokens.

    Returns:
        list of rows; each row is a list of units ordered left to right.
    """
    rows: list[list[dict]] = []
    for unit in units:
        rect = _to_rect((unit.get("layout") or {}).get("bbox"))
        if rect is None:
            rows.append([unit])
            continue
        placed = False
        for row in rows:
            row_rects = [
                _to_rect((u.get("layout") or {}).get("bbox")) for u in row
            ]
            row_rects = [r for r in row_rects if r]
            if not row_rects:
                continue
            if _same_band(rect, row_rects):
                row.append(unit)
                placed = True
                break
        if not placed:
            rows.append([unit])

    # Order the cells inside each row by their left edge.
    for row in rows:
        row.sort(key=lambda u: (_to_rect((u.get("layout") or {}).get("bbox")) or (0, 0, 0, 0))[0])
    return rows


def group_blocks_by_row(blocks: Iterable[dict]) -> dict[str, list[str]]:
    """Map ``block_id -> ids of the other blocks on the same visual row``.

    A vocabulary table in a textbook is laid out as several cells sharing
    one horizontal band (``black | blue | brown | orange``).  Knowing the
    row peers lets the classifier tell a table cell apart from an isolated
    token — a single letter next to other single letters is a choice label
    (``a``/``b``), a short word next to other short words is a vocabulary
    entry.

    Returns:
        dict mapping ``block_id`` to the list of peer ``block_id``s (the
        block itself is included as the first element).
    """
    items = [b for b in blocks if b.get("block_id")]
    rows: list[list[dict]] = []
    for block in items:
        rect = _to_rect((block.get("layout") or {}).get("bbox"))
        if rect is None:
            rows.append([block])
            continue
        placed = False
        for row in rows:
            row_rects = [
                _to_rect((b.get("layout") or {}).get("bbox")) for b in row
            ]
            row_rects = [r for r in row_rects if r]
            if not row_rects:
                continue
            if _same_band(rect, row_rects):
                row.append(block)
                placed = True
                break
        if not placed:
            rows.append([block])

    index: dict[str, list[str]] = {}
    for row in rows:
        row.sort(key=lambda b: (_to_rect((b.get("layout") or {}).get("bbox")) or (0, 0, 0, 0))[0])
        ids = [b.get("block_id", "") for b in row]
        for block_id in ids:
            index[block_id] = ids
    return index


def _same_band(
    rect: tuple[float, float, float, float],
    row_rects: list[tuple[float, float, float, float]],
) -> bool:
    top = max(r[1] for r in row_rects)
    bottom = min(r[3] for r in row_rects)
    band = min(bottom, rect[3]) - max(top, rect[1])
    if band <= 0:
        # OCR boxes of a single text line can have zero height (y0 == y1).
        # Fall back to a tolerance so those cells are still recognised as
        # belonging to the same visual row.
        band = _band_tolerance(rect, row_rects)
        if band <= 0:
            return False
    shortest = min(_height(rect), bottom - top)
    if shortest <= 0:
        shortest = min(_band_height(rect), _band_height_of(row_rects))
    if shortest <= 0:
        # Both boxes are flat lines — accept when their centres are close.
        centre = (rect[1] + rect[3]) / 2
        centres = [(r[1] + r[3]) / 2 for r in row_rects]
        return abs(centre - sum(centres) / len(centres)) <= FLAT_BAND_TOLERANCE
    return band / shortest >= ROW_BAND_OVERLAP


def _band_height(rect: tuple[float, float, float, float]) -> float:
    return max(rect[3] - rect[1], 0.0)


def _band_height_of(
    row_rects: list[tuple[float, float, float, float]],
) -> float:
    if not row_rects:
        return 0.0
    tops = [r[1] for r in row_rects]
    bottoms = [r[3] for r in row_rects]
    return max(bottoms) - min(tops)


def _band_tolerance(
    rect: tuple[float, float, float, float],
    row_rects: list[tuple[float, float, float, float]],
) -> float:
    """Positive band when the boxes overlap but have no height.

    A block that lies **entirely outside** the band is not a cell of
    that row: it is the next row of the table (or the line above).
    The old code returned the height of the band for *every* block
    that did not overlap it, so every cell of a glossary table joined
    the row above it and the peers of a headword were the cells of a
    different entry.
    """
    top = max(r[1] for r in row_rects)
    bottom = min(r[3] for r in row_rects)
    if bottom > top:
        # The block must *reach into* the band.  A block that lies
        # entirely below the band is the next row of a table; a block
        # that lies entirely above it is the previous row.
        if rect[3] <= top + FLAT_BAND_TOLERANCE:
            return 0.0
        if rect[1] >= bottom - FLAT_BAND_TOLERANCE:
            return 0.0
        return bottom - top
    # Zero-height boxes on the same baseline: treat them as overlapping.
    if abs(rect[1] - top) <= FLAT_BAND_TOLERANCE and abs(rect[3] - bottom) <= FLAT_BAND_TOLERANCE:
        return 1.0
    return 0.0


__all__ = [
    "assemble_units",
    "group_rows",
    "MAX_LINE_GAP_FACTOR",
    "MIN_LINE_GAP",
    "MIN_HORIZONTAL_OVERLAP",
    "MIN_WIDTH_RATIO",
    "MAX_WIDTH_RATIO",
    "ROW_BAND_OVERLAP",
]
