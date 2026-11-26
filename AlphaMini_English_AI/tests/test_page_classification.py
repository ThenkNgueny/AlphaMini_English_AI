"""Tests for the page classifier.

The classifier decides whether a page needs OCR.  Its rules are calibrated
against the real corpus, so the tests below use the *measured* numbers:

* a scanned page whose native layer holds only a watermark
  (``SACHHOC.COM`` → 10 content characters, 1.26 % page coverage);
* a born-digital text page (thousands of characters, 30 % coverage);
* a heading-only page (29 characters, 0.64 % coverage);
* a mixed page (real text + a raster illustration).

The bug this module fixes: a watermark-only page was classified as a
*text* page and never sent to OCR — the whole scanned lesson was lost.
"""

from __future__ import annotations

import unittest

from src.ingestion.page_classification import (
    CLASSIFICATIONS,
    MIN_NATIVE_CHARS,
    MIN_NATIVE_COVERAGE,
    MIN_OCR_CHARS,
    PageSignals,
    classify_page,
    coverage_ratio,
    native_text_quality,
    ocr_text_quality,
)


class PageSignalTests(unittest.TestCase):
    def test_only_content_characters_count(self):
        # Punctuation is decoration: a page covered in dots must not look
        # like a text page.
        self.assertEqual(native_text_quality(".........."), 0)
        self.assertEqual(native_text_quality("Hello world"), 10)
        self.assertEqual(native_text_quality(""), 0)

    def test_watermark_is_not_content(self):
        self.assertLess(native_text_quality("SACHHOC.COM"), MIN_NATIVE_CHARS)

    def test_ocr_quality_counts_content_characters(self):
        # "It's break time." → Its(3) + break(5) + time(4) = 12; the
        # apostrophe, the space and the full stop are decoration.
        self.assertEqual(ocr_text_quality("It's break time."), 12)
        self.assertEqual(ocr_text_quality("..."), 0)

    def test_coverage_ratio_of_empty_is_zero(self):
        self.assertEqual(coverage_ratio([], 1000.0), 0.0)
        self.assertEqual(coverage_ratio([(0, 0, 10, 10)], 0.0), 0.0)

    def test_coverage_ratio_of_known_boxes(self):
        # One box covering a quarter of the page.
        self.assertAlmostEqual(coverage_ratio([(0, 0, 50, 50)], 10000.0), 0.25)

    def test_coverage_ratio_does_not_double_count_overlap(self):
        boxes = [(0, 0, 50, 50), (0, 0, 50, 50)]
        self.assertAlmostEqual(coverage_ratio(boxes, 10000.0), 0.25)


class ClassifyPageTests(unittest.TestCase):
    def test_born_digital_text_page_needs_no_ocr(self):
        verdict = classify_page(
            PageSignals(native_chars=2390, native_coverage=0.303, has_artwork=False)
        )
        self.assertEqual(verdict.classification, "TEXT_PAGE")
        self.assertFalse(verdict.needs_ocr)
        self.assertTrue(verdict.native_authoritative)

    def test_watermark_only_page_still_needs_ocr(self):
        """The regression: this page used to be treated as a text page.

        The coverage below is the *measured* value of the real page
        (1.2649 % of the sheet, read through the production reader),
        not a placeholder.  Using the measured number is what makes
        this test meaningful: a threshold of 1 % would let the
        watermark pass as a text page, and this test would fail.
        """

        verdict = classify_page(
            PageSignals(native_chars=10, native_coverage=0.01264901, has_artwork=False)
        )
        self.assertNotEqual(verdict.classification, "TEXT_PAGE")
        self.assertTrue(verdict.needs_ocr)

    def test_scanned_page_with_ocr_output_is_image_page(self):
        verdict = classify_page(
            PageSignals(
                native_chars=0,
                native_coverage=0.0,
                has_artwork=True,
                ocr_chars=334,
                ocr_ran=True,
            )
        )
        self.assertEqual(verdict.classification, "IMAGE_PAGE")
        self.assertTrue(verdict.needs_ocr)
        self.assertFalse(verdict.native_authoritative)

    def test_page_with_text_and_artwork_is_mixed(self):
        verdict = classify_page(
            PageSignals(native_chars=156, native_coverage=0.022, has_artwork=True)
        )
        self.assertEqual(verdict.classification, "MIXED_PAGE")
        self.assertTrue(verdict.needs_ocr)
        self.assertFalse(verdict.native_authoritative)

    def test_page_with_nothing_usable_is_low_quality(self):
        verdict = classify_page(
            PageSignals(native_chars=0, native_coverage=0.0, has_artwork=True, ocr_chars=0, ocr_ran=True)
        )
        self.assertEqual(verdict.classification, "LOW_QUALITY_PAGE")
        self.assertTrue(verdict.needs_ocr)

    def test_ocr_failure_is_low_quality_not_silent_success(self):
        verdict = classify_page(
            PageSignals(native_chars=0, native_coverage=0.0, has_artwork=True, ocr_chars=0, ocr_ran=False)
        )
        self.assertEqual(verdict.classification, "LOW_QUALITY_PAGE")

    def test_ocr_below_threshold_is_low_quality(self):
        verdict = classify_page(
            PageSignals(
                native_chars=0,
                native_coverage=0.0,
                has_artwork=True,
                ocr_chars=MIN_OCR_CHARS - 1,
                ocr_ran=True,
            )
        )
        self.assertEqual(verdict.classification, "LOW_QUALITY_PAGE")

    def test_every_verdict_uses_a_known_class(self):
        samples = [
            PageSignals(native_chars=0, has_artwork=True, ocr_chars=500, ocr_ran=True),
            PageSignals(native_chars=500, native_coverage=0.5),
            PageSignals(native_chars=500, native_coverage=0.5, has_artwork=True),
            PageSignals(),
        ]
        for signals in samples:
            self.assertIn(classify_page(signals).classification, CLASSIFICATIONS)

    def test_verdict_carries_its_reason(self):
        verdict = classify_page(PageSignals(native_chars=0, has_artwork=True, ocr_chars=300, ocr_ran=True))
        self.assertTrue(verdict.reason)
        self.assertIn("ocr_chars", verdict.signals)

    def test_thresholds_separate_the_measured_populations(self):
        # The watermark page must fall below both bounds; the smallest
        # real text page must clear the character bound.
        self.assertLess(native_text_quality("SACHHOC.COM"), MIN_NATIVE_CHARS)
        # The watermark's measured coverage (1.2649 %) must stay below
        # the bound, and a real text page (30.32 %) above it.
        self.assertLess(0.01264901, MIN_NATIVE_COVERAGE)
        self.assertGreater(0.01264901, 0.01)
        self.assertGreaterEqual(29, MIN_NATIVE_CHARS)


if __name__ == "__main__":
    unittest.main()
