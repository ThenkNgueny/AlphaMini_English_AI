"""Regression tests for the system-wide KB hierarchy fixes.

Root causes covered
-------------------
1. **Table-of-contents / book-map pages fake the hierarchy.**  A page
   that lays its content out as a *table* (several columns, one cell per
   row) was read as a sequence of headings: the cell "Unit" and the cell
   "10" were joined into the heading "Unit 10", so the unit that owns
   the first lessons of the book was invented from a table cell.  The
   result was an inverted hierarchy (``Lesson 1 of Unit 1`` became a
   child of the phantom ``Unit 10``) and 68 orphan nodes on the
   Grade-1 book.

2. **A heading that has no container was silently dropped.**  The
   router dropped the node instead of reporting the loss, so a whole
   part of a book disappeared from the KB while the SHACL gate stayed
   green.

3. **The hierarchy must be resolved from the *data*, not from the order
   the headings appear in.**  A lesson printed before the banner of its
   own unit must still belong to that unit.
"""
from __future__ import annotations

import unittest

from src.structure.class_router import (
    ONTOLOGY_NS,
    RESOURCE_NS,
    route_headings_with_stats,
)
from src.structure.heading_detector import detect_headings_with_context


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _bl(page: int, ro: int, text: str, *, y: float = 100.0, x: float = 0.0,
        conf: float = 0.95, page_height: float = 1000.0) -> dict:
    """A block with a real geometry, so the layout rules can be exercised.

    The bbox is a quadrilateral (8 values), the same shape the real
    Dataset carries.
    """
    return {
        "block_id": f"p{page:04d}-r{ro:03d}",
        "page_number": page,
        "layout": {
            "reading_order": ro,
            "bbox": [x, y, x + 120.0, y, x + 120.0, y + 20.0, x, y + 20.0],
            "page_height": page_height,
        },
        "normalized_text": text,
        "raw_text": text,
        "quality": {"confidence": conf, "needs_review": False},
    }


def _table_page(page: int, rows: list[tuple[str, str, str]]) -> list[dict]:
    """Build a page that looks like a *table*: one row per line, several
    columns side by side (unit / phonics / vocabulary / page-number).

    This is the shape of the "Book map" page of a Global Success volume:
    a row reads "Unit | Bb | ball, bike, book | 12", which is a table
    cell, not a heading.  The last column carries the *page references*
    — a strictly increasing sequence, which is what makes the page an
    index and not a worksheet.
    """
    blocks: list[dict] = []
    ro = 0
    for row_index, (left, mid, right) in enumerate(rows):
        row_y = 100.0 + row_index * 60.0
        for x, text in ((0.0, left), (300.0, mid), (600.0, right)):
            ro += 1
            blocks.append(_bl(page, ro, text, y=row_y, x=x))
    return blocks


#: A "Book map" page: a header row plus one row per unit, with the page
#: references growing down the last column.
def _book_map_page(page: int = 4) -> list[dict]:
    blocks = _table_page(
        page,
        [
            ("Unit", "Phonics", "Page"),
            ("1", "Bb", "12"),
            ("2", "Cc", "14"),
            ("3", "Aa", "17"),
            ("4", "Dd", "20"),
            ("5", "Ee", "23"),
        ],
    )
    # The marker cell of a book map is a *column header*, not a banner.
    blocks[0]["normalized_text"] = "Unit"
    blocks[0]["raw_text"] = "Unit"
    return blocks


# ---------------------------------------------------------------------------
# 1. Table-of-contents pages must not produce headings
# ---------------------------------------------------------------------------

class TableOfContentsPageTest(unittest.TestCase):
    def test_table_page_does_not_produce_unit_heading(self):
        """A "Unit | 1" table row is a table cell, not a Unit banner."""
        blocks = _book_map_page()
        events, _ctx = detect_headings_with_context(blocks)
        unit_events = [e for e in events if e.classification == "unit"]
        self.assertEqual(
            unit_events, [],
            f"table page must not yield Unit headings: {unit_events}",
        )

    def test_table_page_does_not_produce_any_structure_heading(self):
        """A table page yields no Unit / Lesson / Review / Fun-time node."""
        blocks = _book_map_page()
        events, _ctx = detect_headings_with_context(blocks)
        structure = [
            e for e in events
            if e.classification in ("unit", "lesson", "review", "fun_time", "section")
        ]
        self.assertEqual(
            structure, [],
            f"table page must not yield structure headings: {structure}",
        )

    def test_real_banner_still_detected_on_normal_page(self):
        """The fix must not disable the genuine Unit banner.

        A banner prints the marker and its number on the same baseline
        ("UNIT" | "10"), which is what the geometric join looks for.
        """
        blocks = [
            _bl(68, 1, "UNIT", y=131.5, x=191.0),
            _bl(68, 2, "10", y=131.5, x=153.0),
            _bl(68, 3, "Break time activities", y=200.0, x=516.0),
        ]
        events, _ctx = detect_headings_with_context(blocks)
        units = [e for e in events if e.classification == "unit"]
        self.assertEqual(len(units), 1, repr(events))
        self.assertEqual(units[0].stable_key, "GS-UNIT-10")

    def test_two_column_content_page_is_not_a_table(self):
        """A page with two columns of prose is not a table page."""
        blocks = [
            _bl(3, 1, "Listen and repeat.", y=597.0, x=323.0),
            _bl(3, 2, "Point and say.", y=790.0, x=316.0),
            _bl(3, 3, "ball", y=900.0, x=325.0),
        ]
        events, _ctx = detect_headings_with_context(blocks)
        self.assertTrue(events, "activity headings must still be found")


# ---------------------------------------------------------------------------
# 2. The hierarchy is resolved from the data, not from the reading order
# ---------------------------------------------------------------------------

class HierarchyResolutionTest(unittest.TestCase):
    def test_lesson_of_a_unit_never_gets_a_different_unit(self):
        """The parent of a Lesson must be a Unit *of the same book page run*.

        Before the fix, the Lesson of Unit 1 was attached to a phantom
        "Unit 10" that had been read out of a table cell.
        """
        events = []
        from src.structure.heading_detector import HeadingEvent

        events.append(
            HeadingEvent(
                page_number=6, block_id="b1", reading_order=1,
                classification="unit", canonical_key="unit-1",
                canonical_label_en="Unit 1", canonical_label_vi=None,
                stable_key="GS-UNIT-1", raw_text="Unit 1",
                cleaned_text="Unit 1", confidence=0.95, ocr_corrected=False,
            )
        )
        events.append(
            HeadingEvent(
                page_number=6, block_id="b2", reading_order=5,
                classification="lesson", canonical_key="lesson-u1-1",
                canonical_label_en="Lesson 1", canonical_label_vi=None,
                stable_key="GS-LESSON-U1-1", raw_text="Lesson1",
                cleaned_text="Lesson 1", confidence=0.95, ocr_corrected=False,
            )
        )
        nodes, stats = route_headings_with_stats(events)
        by_uri = {n.instance_uri: n for n in nodes}
        lesson = by_uri.get(RESOURCE_NS + "GS-LESSON-U1-1")
        self.assertIsNotNone(lesson, f"lesson was dropped: {stats}")
        self.assertEqual(
            lesson.parent_uri,
            RESOURCE_NS + "GS-UNIT-1",
            "the lesson must hang under its own unit",
        )

    def test_dropped_nodes_are_reported_with_a_reason(self):
        """A node that cannot be placed is reported, never silent."""
        from src.structure.heading_detector import HeadingEvent

        events = [
            HeadingEvent(
                page_number=3, block_id="b1", reading_order=1,
                classification="activity", canonical_key="act-listen-and-repeat",
                canonical_label_en="Listen and repeat", canonical_label_vi=None,
                stable_key="GS-ACT-LISTEN-AND-REPEAT", raw_text="Listen and repeat.",
                cleaned_text="Listen and repeat", confidence=0.95, ocr_corrected=False,
            )
        ]
        nodes, stats = route_headings_with_stats(events)
        self.assertEqual(stats.get("dropped_orphans"), 1, stats)
        self.assertTrue(stats.get("unplaced_reasons"), stats)
        self.assertEqual(nodes, [])


# ---------------------------------------------------------------------------
# 3. The number of a *unit* must not be a page number
# ---------------------------------------------------------------------------

class UnitNumberProvenanceTest(unittest.TestCase):
    def test_unit_number_must_be_in_the_banner_header_band(self):
        """A "Unit" marker whose number sits far below the banner top is
        not a Unit banner — it is a table cell or a running label."""
        from src.structure.heading_detector import detect_headings

        blocks = [
            _bl(4, 1, "Unit", y=347.0, x=307.0),
            _bl(4, 2, "Phonics", y=348.0, x=543.0),
            _bl(4, 3, "Vocabulary", y=350.0, x=729.0),
            _bl(4, 4, "Page", y=347.0, x=1355.0),
            _bl(4, 5, "1", y=424.0, x=336.0),
            _bl(4, 6, "2", y=569.0, x=328.0),
        ]
        events = detect_headings(blocks)
        units = [e for e in events if e.classification == "unit"]
        self.assertEqual(
            units, [],
            f"a table header row must not become a Unit banner: {units}",
        )


if __name__ == "__main__":
    unittest.main()
