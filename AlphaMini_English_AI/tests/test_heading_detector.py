"""Unittest cho :mod:`src.structure.heading_detector`.

Target = 8 activity whitelist (Lớp 1) + section canonical + Unit/Lesson regex +
robustness trước OCR corruptions thực tế trên canonical run 3 trang.
"""
from __future__ import annotations

import json
import os
import unittest
from pathlib import Path

from src.structure.heading_detector import (
    ACTIVITY_NAMES,
    HeadingEvent,
    _slug,
    _strip_diacritics_keep_lookalike,
    detect_headings,
    group_by_classification,
)
from src.structure.heading_detector import detect_headings_from_jsonl

from tests.canonical_fixtures import canonical_blocks, canonical_stores

REPO = Path(__file__).resolve().parents[1]


def _bl(page: int, ro: int, text: str, conf: float = 0.95, needs_review: bool = False) -> dict:
    return {
        "block_id": f"p{page:04d}-r{ro:03d}",
        "page_number": page,
        "layout": {"reading_order": ro, "bbox": [0, 0, 100, 20]},
        "normalized_text": text,
        "raw_text": text,
        "quality": {"confidence": conf, "needs_review": needs_review},
    }


# -----------------------------------------------------------------------------
# 1. Unit-spec: 8 whitelist activities recognized
# -----------------------------------------------------------------------------

class WhitelistActivitiesTest(unittest.TestCase):
    def test_eight_canonical_activities_present(self):
        self.assertEqual(len(ACTIVITY_NAMES), 8)

    def test_each_canonical_is_detected(self):
        for name in ACTIVITY_NAMES:
            events = detect_headings([_bl(3, 1, name)])
            self.assertEqual(len(events), 1, f"failed for {name!r}")
            self.assertEqual(events[0].classification, "activity")
            self.assertEqual(events[0].canonical_label_en, name)

    def test_trailing_punctuation_tolerated(self):
        events = detect_headings([_bl(3, 1, "Listen and repeat.")])
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].canonical_label_en, "Listen and repeat")

    def test_lets_apostrophe_corruption(self):
        """OCR thường viết 'Leťs' thay 'Let's' — phải map về canonical."""
        for variant in ["Leťs talk", "Leťs sing!", "Let's talk", "Lets talk", "Let’s sing!"]:
            events = detect_headings([_bl(3, 5, variant, conf=0.30)])
            self.assertGreaterEqual(len(events), 1, f"missed {variant!r}")
            self.assertIn(events[0].canonical_label_en, {"Let's talk", "Let's sing"})

    def test_look_trace_and_write_drops_comma(self):
        events = detect_headings([_bl(3, 7, "Look, trace and write.")])
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].canonical_label_en, "Look, trace and write")

    def test_activity_stable_key_format(self):
        events = detect_headings([_bl(3, 1, "Listen and repeat")])
        self.assertEqual(events[0].stable_key, "GS-ACT-LISTEN-AND-REPEAT")


# -----------------------------------------------------------------------------
# 2. Section detection (canonical + VI)
# -----------------------------------------------------------------------------

class SectionDetectionTest(unittest.TestCase):
    def test_icons_section_en(self):
        evs = detect_headings([_bl(3, 1, "ICONS", conf=1.0)])
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0].classification, "section")
        self.assertEqual(evs[0].canonical_key, "sec-icons")
        self.assertEqual(evs[0].stable_key, "GS-SEC-ICONS")

    def test_foreword_section_vi(self):
        evs = detect_headings([_bl(2, 1, "LỜI NÓI ĐẦU", conf=1.0)])
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0].canonical_key, "sec-foreword")
        self.assertEqual(evs[0].canonical_label_vi, "LỜI NÓI ĐẦU")

    def test_foreword_section_vi_ocr_loss(self):
        """OCR làm mất dấu & khoảng trắng: 'LI NÓI ĐU' không còn canonical exact-match
        nhưng vẫn phải được fold-diacritics-match thành 'foreword'."""
        evs = detect_headings([_bl(2, 1, "LI NÓI ĐU", conf=0.92)])
        self.assertEqual(len(evs), 1, repr(evs))
        self.assertEqual(evs[0].canonical_key, "sec-foreword")
        self.assertTrue(evs[0].ocr_corrected, "must flag OCR correction")


# -----------------------------------------------------------------------------
# 3. Unit / Lesson / Fun time / Review regex
# -----------------------------------------------------------------------------

class HierarchicalHeadingsTest(unittest.TestCase):
    def test_unit_number(self):
        evs = detect_headings([_bl(5, 2, "Unit 3", conf=0.95)])
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0].classification, "unit")
        self.assertEqual(evs[0].canonical_label_en, "Unit 3")
        self.assertEqual(evs[0].stable_key, "GS-UNIT-3")

    def test_unit_vietnamese_label(self):
        evs = detect_headings([_bl(5, 2, "Bài học 5", conf=0.95)])
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0].classification, "unit")
        self.assertEqual(evs[0].canonical_label_vi, "Đơn vị 5")

    def test_lesson_number(self):
        evs = detect_headings([_bl(6, 3, "Lesson 2", conf=0.95)])
        self.assertEqual(evs[0].classification, "lesson")
        self.assertEqual(evs[0].canonical_label_en, "Lesson 2")

    def test_fun_time(self):
        evs = detect_headings([_bl(7, 1, "Fun time", conf=0.95)])
        self.assertEqual(evs[0].classification, "fun_time")
        self.assertEqual(evs[0].stable_key, "GS-FUN-TIME-FUN-TIME")

    def test_review(self):
        evs = detect_headings([_bl(8, 1, "Review 2", conf=0.95)])
        self.assertEqual(evs[0].classification, "review")


# -----------------------------------------------------------------------------
# 4. Reject non-heading blocks
# -----------------------------------------------------------------------------

class RejectionTest(unittest.TestCase):
    def test_body_text_rejected(self):
        evs = detect_headings([_bl(2, 10, "Ting Anh 1 Global Success Sách hc sinh", conf=0.96)])
        self.assertEqual(evs, [])

    def test_empty_text_rejected(self):
        evs = detect_headings([_bl(2, 10, "", conf=0.99)])
        self.assertEqual(evs, [])

    def test_low_confidence_unit_below_floor(self):
        evs = detect_headings([_bl(5, 2, "Unit 3", conf=0.50)])
        self.assertEqual(evs, [])


# -----------------------------------------------------------------------------
# 5. Real canonical store (regression on real data — layout ONE)
# -----------------------------------------------------------------------------
#
# The old fixture pointed at the legacy layout
# ``s-<sha32>/f-<fp>/<run_id>/blocks.jsonl``, which is gone from disk, so
# this test had been **skipping** for weeks: the coverage silently
# disappeared.  The canonical store now writes ONE directory per source
# (``s-<sha32>/canonical.json``), so the test reads that.

class RealCanonicalStoreRegressionTest(unittest.TestCase):
    """The heading detector must work on the canonical store that exists."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.stores = canonical_stores()
        if not cls.stores:
            raise unittest.SkipTest("no canonical store on disk")
        cls.events = {}
        for d in cls.stores:
            evs = detect_headings(canonical_blocks(d))
            evs.sort(key=lambda e: (e.page_number, e.reading_order))
            cls.events[d] = evs

    def test_every_store_yields_headings(self) -> None:
        """A canonical store with content must produce heading events."""
        for d, evs in self.events.items():
            with self.subTest(canonical=d.name):
                self.assertGreater(
                    len(evs), 0,
                    f"no heading detected in {d.name}",
                )

    def test_the_activity_whitelist_is_detected_in_the_real_store(self) -> None:
        """The 8 canonical activities are found in the real OCR text.

        The store is not required to contain all of them — a page range
        may cover only part of the book — but the union over the stores
        must cover the whole whitelist, otherwise the detector lost its
        ability to recognise a heading on real data.
        """
        found: set[str] = set()
        for evs in self.events.values():
            for e in evs:
                if e.classification == "activity":
                    found.add(e.canonical_label_en)
        self.assertEqual(
            set(ACTIVITY_NAMES) - found,
            set(),
            "some canonical activities are not detected in the real store",
        )

    def test_the_detected_events_are_deterministic(self) -> None:
        """Detecting twice on the same store yields the same events."""
        for d in self.stores:
            with self.subTest(canonical=d.name):
                again = detect_headings(canonical_blocks(d))
                again.sort(key=lambda e: (e.page_number, e.reading_order))
                self.assertEqual(
                    [
                        (e.page_number, e.reading_order, e.classification,
                         e.stable_key)
                        for e in again
                    ],
                    [
                        (e.page_number, e.reading_order, e.classification,
                         e.stable_key)
                        for e in self.events[d]
                    ],
                )

    def test_the_events_are_sorted_by_page_then_reading_order(self) -> None:
        for d, evs in self.events.items():
            with self.subTest(canonical=d.name):
                keys = [(e.page_number, e.reading_order) for e in evs]
                self.assertEqual(keys, sorted(keys))


# -----------------------------------------------------------------------------
# 6. Determinism + ordering
# -----------------------------------------------------------------------------

class DeterminismTest(unittest.TestCase):
    def test_events_sorted_by_page_then_ro(self):
        blocks = [
            _bl(3, 1, "ICONS"),
            _bl(2, 1, "LỜI NÓI ĐẦU"),
            _bl(3, 5, "Point and say"),
            _bl(2, 3, "FOREWORD TEXT"),
        ]
        evs = detect_headings(blocks)
        pages = [e.page_number for e in evs]
        self.assertEqual(pages, sorted(pages))


# -----------------------------------------------------------------------------
# 7. Helpers + group_by
# -----------------------------------------------------------------------------

class HelpersTest(unittest.TestCase):
    def test_slug_basic(self):
        self.assertEqual(_slug("Listen and repeat"), "listen-and-repeat")

    def test_group_by_classification(self):
        blocks = [
            _bl(3, 1, "ICONS"),
            _bl(3, 5, "Point and say"),
            _bl(5, 2, "Unit 3"),
        ]
        evs = detect_headings(blocks)
        grp = group_by_classification(evs)
        self.assertEqual(len(grp["section"]), 1)
        self.assertEqual(len(grp["activity"]), 1)
        self.assertEqual(len(grp["unit"]), 1)

    def test_strip_diacritics(self):
        self.assertEqual(_strip_diacritics_keep_lookalike("LỜI NÓI ĐẦU"), "loi noi dau")


if __name__ == "__main__":
    unittest.main(verbosity=2)
