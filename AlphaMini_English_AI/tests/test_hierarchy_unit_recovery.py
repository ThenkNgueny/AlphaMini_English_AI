"""Regression tests for the hierarchy fix of the Tap-2 range (pages 60-65).

The defect
----------
Job ``ca110be74f4745c1a2661186e99e1edc`` (Dataset ``ds-1d6dbee9a76bcd48``,
pages 60-65 of ``Tieng-anh-5-Global-Success-Tap-2.pdf``) published
**2 294 triples** and reported ``SUCCESS`` / ``FUSEKI_SYNCED``, but the
pipeline logged::

    dropped 9 heading(s) without a container (they cannot satisfy their
    SHACL shape)

Nine real headings were lost.  Two independent causes:

1. **The unit was never recovered.**  The running head of the page states
   the unit ("Unit 19 - Places of interest"), but the OCR emitted it
   *without* the page number in front of it, while the detector only
   accepted a running head that started with the page number.  No
   ``ex:Unit`` node was therefore created, so every Lesson / Track /
   Activity of the range lost its ``ex:partOfUnit`` and was dropped.

2. **The unit banner was split by the OCR.**  The banner of page 65 reads
   ``UNIT`` / ``our summer`` / ``20`` / ``holidays``: the marker and its
   number are *not* adjacent, so the positional join missed it and the
   unit of the last page stayed unknown.

The fix is geometric and book-independent: a unit label is read from the
running-head band (footer) and a banner marker is joined with the number
that belongs to it (same page, header band, same column, close by).

The rules these tests pin down
------------------------------
* a page whose unit is stated gets that unit — even when the OCR split
  the running head into two blocks;
* a unit banner whose number is separated from its marker is still one
  heading;
* **no parent is ever invented**: a page that states no unit keeps no
  unit, and its headings stay unresolved (they are dropped, not
  published under a made-up unit);
* the hierarchy supports a *finite* page range: the unit of a page that
  follows the first page of the unit is propagated, and the unit of a
  page that precedes it is not invented.
"""
from __future__ import annotations

import unittest

from src.structure.class_router import route_headings_with_stats
from src.structure.heading_detector import (
    detect_headings,
    detect_headings_with_context,
)

PAGE_HEIGHT = 1000.0
BODY_Y = 100.0
FOOTER_Y = 950.0
HEADER_Y = 20.0


def _block(
    page: int,
    ro: int,
    text: str,
    *,
    y: float = BODY_Y,
    x0: float = 50.0,
    x1: float = 550.0,
    conf: float = 0.95,
) -> dict:
    """One block of a textbook page with a real polygon bbox."""
    bbox = [x0, y, x1, y, x1, y + 20.0, x0, y + 20.0]
    return {
        "block_id": f"p{page:04d}-r{ro:03d}",
        "page_number": page,
        "layout": {
            "reading_order": ro,
            "bbox": bbox,
            "coordinate_space": "cleaned_image_pixel",
            "page_height": PAGE_HEIGHT,
        },
        "normalized_text": text,
        "raw_text": text,
        "content_type": "heading" if text.strip().upper() in {
            "UNIT", "LESSON 1", "LESSON 2", "LESSON 3", "TRACK",
        } else "other",
        "quality": {"confidence": conf},
    }


def _footer(page: int, ro: int, text: str, *, x0: float = 50.0, x1: float = 550.0) -> dict:
    return _block(page, ro, text, y=FOOTER_Y, x0=x0, x1=x1)


def _header(page: int, ro: int, text: str, *, x0: float = 50.0, x1: float = 550.0) -> dict:
    return _block(page, ro, text, y=HEADER_Y, x0=x0, x1=x1)


class UnitRecoveredFromSplitRunningHeadTest(unittest.TestCase):
    """H1 — the running head may be split; the unit is still stated."""

    @staticmethod
    def _range_with_offset() -> list[dict]:
        """A range whose printed page numbers are shifted by one.

        The real book prints the number of the **printed** page, which
        is one less than the PDF index (front matter).  The offset is
        derived from the standalone number block of the running head —
        page 61 prints "60" — so it is never assumed.
        """
        return [
            _block(61, 1, "LESSON 2"),
            _footer(61, 57, "60"),
            _footer(61, 58, "Unit 19 - Places of interest"),
        ]

    def test_a_running_head_without_the_page_number_names_the_unit(self) -> None:
        """``"Unit 19 - Places of interest"`` alone states the unit.

        The OCR of the real book put the page number in a *separate*
        block, so the running head did not start with a number.  The old
        rule demanded that and lost the unit of every such page.
        """
        _events, context = detect_headings_with_context(self._range_with_offset())
        self.assertEqual(
            context.get(61),
            19,
            "the running head of the page states the unit of the page",
        )

    def test_a_merged_running_head_still_names_the_unit(self) -> None:
        """``"62 Unit 19 - Places of interest"`` — the merged variant.

        The leading number is the **printed** number of the page, so it
        is the PDF index plus the document's offset.
        """
        blocks = self._range_with_offset() + [
            _block(63, 1, "LESSON 3"),
            _block(63, 6, "Track"),
            _footer(63, 20, "62 Unit 19 - Places of interest"),
        ]
        _events, context = detect_headings_with_context(blocks)
        self.assertEqual(context.get(63), 19)

    def test_a_running_head_naming_another_page_is_not_evidence(self) -> None:
        """A footer whose number is not the page's own number is refused."""
        blocks = self._range_with_offset() + [
            _block(63, 1, "LESSON 3"),
            _footer(63, 20, "70 Unit 19 - Places of interest"),
        ]
        _events, context = detect_headings_with_context(blocks)
        self.assertIsNone(
            context.get(63),
            "a running head that names another page states nothing",
        )

    def test_a_body_sentence_mentioning_a_unit_is_not_evidence(self) -> None:
        """Body text is not a running head — the unit stays unknown."""
        blocks = [
            _block(63, 1, "LESSON 3"),
            _block(63, 5, "Look at Unit 19 on page 12."),
        ]
        _events, context = detect_headings_with_context(blocks)
        self.assertIsNone(context.get(63))


class SplitUnitBannerTest(unittest.TestCase):
    """H2 — a banner whose number is not adjacent to its marker."""

    def test_the_marker_and_its_number_form_one_heading(self) -> None:
        """``UNIT`` / ``our summer`` / ``20`` / ``holidays`` is one banner.

        The title of the unit comes *between* the marker and its number,
        so the positional join missed it and the unit of the last page
        stayed unknown.
        """
        blocks = [
            _header(65, 1, "UNIT", x0=50.0, x1=120.0),
            _header(65, 2, "our summer", x0=200.0, x1=400.0),
            _header(65, 3, "20", x0=50.0, x1=120.0),
            _header(65, 4, "holidays", x0=200.0, x1=400.0),
            _block(65, 5, "LESSON 1"),
        ]
        events = detect_headings(blocks)
        units = [e for e in events if e.classification == "unit"]
        self.assertEqual(len(units), 1, "the banner must yield one Unit node")
        self.assertEqual(units[0].canonical_label_en, "Unit 20")
        self.assertEqual(units[0].stable_key, "GS-UNIT-20")

    def test_an_adjacent_marker_and_number_still_form_one_heading(self) -> None:
        """The one-line banner (``UNIT`` then ``10``) keeps working."""
        blocks = [
            _header(9, 1, "UNIT", x0=50.0, x1=120.0),
            _header(9, 2, "10", x0=50.0, x1=120.0),
        ]
        events = detect_headings(blocks)
        units = [e for e in events if e.classification == "unit"]
        self.assertEqual(len(units), 1)
        self.assertEqual(units[0].canonical_label_en, "Unit 10")

    def test_a_number_far_below_the_marker_is_not_its_number(self) -> None:
        """A numbered item further down the page is not the unit number."""
        blocks = [
            _header(9, 1, "UNIT", x0=50.0, x1=120.0),
            # 200px below the marker: outside the banner gap.
            _block(9, 2, "7", x0=50.0, x1=120.0, y=220.0),
        ]
        events = detect_headings(blocks)
        units = [e for e in events if e.classification == "unit"]
        self.assertEqual(units, [], "no unit may be invented from a stray number")


class NoInventedParentTest(unittest.TestCase):
    """H3 — a missing unit must stay missing."""

    def test_a_page_without_unit_evidence_keeps_no_unit(self) -> None:
        blocks = [
            _block(70, 1, "Track"),
        ]
        _events, context = detect_headings_with_context(blocks)
        self.assertIsNone(context.get(70))

    def test_a_heading_without_a_unit_is_dropped_not_reparented(self) -> None:
        """No unit evidence ⇒ the heading has no container ⇒ it is dropped."""
        blocks = [
            _block(70, 1, "Track"),
        ]
        events = detect_headings(blocks)
        nodes, stats = route_headings_with_stats(events)
        self.assertEqual(nodes, [])
        self.assertEqual(stats["dropped_orphans"], 1)
        self.assertEqual(
            stats["unplaced_reasons"][
                "https://alphamini.edu.vn/resource/GS-TRACK-P0070-R0001"
            ],
            ["partOfUnit", "belongsTo"],
        )


class FinitePageRangeTest(unittest.TestCase):
    """H4 — the hierarchy works on a *finite* range of pages."""

    @staticmethod
    def _tap2_range() -> list[dict]:
        """The real shape of pages 60-65 of the Tap-2 book."""
        return [
            # p60: a Track, the running head names Lesson 1.
            _block(60, 3, "Track"),
            _footer(60, 46, "Lesson 1 59"),
            # p61: the Lesson 2 banner, the running head names the unit.
            _block(61, 1, "LESSON 2"),
            _block(61, 16, "Track"),
            _block(61, 40, "Let's talk."),
            _footer(61, 57, "60"),
            _footer(61, 58, "Unit 19 - Places of interest"),
            # p62: a Track, the running head names Lesson 2.
            _block(62, 2, "Track"),
            _footer(62, 52, "Lesson 261"),
            # p63: the Lesson 3 banner.
            _block(63, 1, "LESSON 3"),
            _block(63, 6, "Track"),
            _footer(63, 20, "62 Unit 19 - Places of interest"),
            # p64: body text only.
            _block(64, 3, "Sentosa Island is a famous place in Singapore."),
            # p65: the banner of the next unit.
            _header(65, 1, "UNIT", x0=50.0, x1=120.0),
            _header(65, 2, "our summer", x0=200.0, x1=400.0),
            _header(65, 3, "20", x0=50.0, x1=120.0),
            _header(65, 4, "holidays", x0=200.0, x1=400.0),
            _block(65, 5, "LESSON 1"),
            _block(65, 22, "Track"),
            _block(65, 29, "Let's talk."),
        ]

    def test_no_heading_of_the_range_is_dropped(self) -> None:
        """The whole range resolves — the nine lost headings are back."""
        events = detect_headings(self._tap2_range())
        nodes, stats = route_headings_with_stats(events)
        self.assertEqual(
            stats["dropped_orphans"],
            0,
            "no heading may be lost: "
            f"{stats.get('orphan_instances')} / "
            f"{stats.get('unplaced_reasons')}",
        )
        self.assertTrue(nodes)

    def test_the_unit_context_covers_the_whole_range(self) -> None:
        _events, context = detect_headings_with_context(self._tap2_range())
        self.assertEqual(context.get(60), 19)
        self.assertEqual(context.get(61), 19)
        self.assertEqual(context.get(62), 19)
        self.assertEqual(context.get(63), 19)
        self.assertEqual(context.get(64), 19)
        self.assertEqual(context.get(65), 20)

    def test_the_hierarchy_is_unit_lesson_track(self) -> None:
        """``Unit -> Lesson -> Track`` — the ontology order, not the PDF order."""
        events = detect_headings(self._tap2_range())
        nodes, _stats = route_headings_with_stats(events)
        by_uri = {n.instance_uri: n for n in nodes}

        unit19 = by_uri["https://alphamini.edu.vn/resource/GS-UNIT-19"]
        lesson1 = by_uri["https://alphamini.edu.vn/resource/GS-LESSON-U19-1"]
        track = by_uri[
            "https://alphamini.edu.vn/resource/GS-TRACK-P0060-R0003"
        ]
        self.assertEqual(unit19.class_uri, "https://alphamini.edu.vn/ontology#Unit")
        self.assertEqual(lesson1.class_uri, "https://alphamini.edu.vn/ontology#Lesson")
        self.assertEqual(track.class_uri, "https://alphamini.edu.vn/ontology#Track")
        # The Track is inside the Lesson, the Lesson inside the Unit.
        self.assertEqual(track.parent_uri, lesson1.instance_uri)
        self.assertEqual(lesson1.parent_uri, unit19.instance_uri)

    def test_the_lessons_of_two_units_are_distinct_instances(self) -> None:
        """"Lesson 1" of unit 19 and of unit 20 are two different lessons."""
        events = detect_headings(self._tap2_range())
        nodes, _stats = route_headings_with_stats(events)
        uris = {n.instance_uri for n in nodes}
        self.assertIn("https://alphamini.edu.vn/resource/GS-LESSON-U19-1", uris)
        self.assertIn("https://alphamini.edu.vn/resource/GS-LESSON-U20-1", uris)

    def test_the_two_units_do_not_contain_each_other(self) -> None:
        """No ``Unit belongsTo Unit`` — the units are siblings."""
        events = detect_headings(self._tap2_range())
        nodes, _stats = route_headings_with_stats(events)
        units = [n for n in nodes if n.class_uri.endswith("#Unit")]
        self.assertEqual(len(units), 2)
        for unit in units:
            self.assertIsNone(
                unit.parent_uri,
                "a Unit must not be contained by another Unit",
            )


class RealDatasetRegressionTest(unittest.TestCase):
    """The real Dataset of the job, when it is on disk."""

    DATASET = "ds-1d6dbee9a76bcd48"

    def test_the_real_dataset_loses_no_heading(self) -> None:
        from pathlib import Path

        from src.kb.dataset_loader import load_dataset

        root = Path(__file__).resolve().parents[1]
        dataset_dir = root / "data" / "datasets" / self.DATASET
        if not (dataset_dir / "dataset.json").exists():
            raise unittest.SkipTest(
                f"dataset {self.DATASET} is not on disk"
            )
        _data, blocks, _report = load_dataset(dataset_dir)
        events = detect_headings(blocks)
        nodes, stats = route_headings_with_stats(events)
        # FOREWORD is front matter outside a Unit/Lesson, so dropping its
        # orphan Section is correct under SHACL containment rules. Never
        # permit other Unit/Lesson/Track orphans to be silently lost.
        unexpected = [uri for uri in stats.get("orphan_instances", [])
                      if not uri.endswith("GS-SEC-FOREWORD")]
        self.assertEqual(
            unexpected,
            [],
            "unexpected in-lesson heading loss in the real Dataset: "
            f"{unexpected}",
        )
        self.assertTrue(nodes, "the real Dataset must produce nodes")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
