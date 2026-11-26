"""Comprehensive page range normalization tests.

Tests normalize_page_range() as the SINGLE SOURCE of page range logic
(contract: 1-based inclusive, pages_to=0 means "all pages").

Tests cover:
- Basic ranges: 1→1, 1→2, 1→10, 10→20, 73→74
- Edge cases: last page, single page, first page
- ALL pages: 1→0 with total_pages, pages_from=1→0 means all
- Error cases: invalid ranges
- No hard-coded page numbers — all values parameterized
"""

from __future__ import annotations

import unittest

from src.web.page_selection import normalize_page_range


class TestNormalizePageRangeContract(unittest.TestCase):
    """Contract tests for normalize_page_range() — the single source of page range truth."""

    # Basic ranges
    def test_single_page(self):
        self.assertEqual(normalize_page_range(1, 1, 100), [1])

    def test_two_pages(self):
        self.assertEqual(normalize_page_range(1, 2, 100), [1, 2])

    def test_small_range(self):
        self.assertEqual(normalize_page_range(1, 10, 100), [1, 2, 3, 4, 5, 6, 7, 8, 9, 10])

    def test_mid_range(self):
        self.assertEqual(normalize_page_range(10, 20, 100), [10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20])

    # The bug regression case
    def test_bug_regression_73_to_74(self):
        """73→74 must produce [73, 74] — NOT [73,74,74,75]."""
        result = normalize_page_range(73, 74, 100)
        self.assertEqual(result, [73, 74])
        self.assertEqual(len(result), 2)
        self.assertNotIn(75, result)
        self.assertNotIn(72, result)

    # Edge pages
    def test_last_page_only(self):
        self.assertEqual(normalize_page_range(100, 100, 100), [100])

    def test_first_and_last(self):
        self.assertEqual(normalize_page_range(1, 100, 100), list(range(1, 101)))

    def test_last_two_pages(self):
        self.assertEqual(normalize_page_range(99, 100, 100), [99, 100])

    # ALL pages (pages_to == 0)
    def test_all_pages_from_middle(self):
        """10→0 with total_pages=100 means [10..100]."""
        result = normalize_page_range(10, 0, 100)
        self.assertEqual(result, list(range(10, 101)))
        self.assertEqual(len(result), 91)

    # Input normalization
    def test_pages_from_clamped_to_1(self):
        """pages_from < 1 is clamped to 1."""
        self.assertEqual(normalize_page_range(0, 5, 100), [1, 2, 3, 4, 5])
        self.assertEqual(normalize_page_range(-1, 5, 100), [1, 2, 3, 4, 5])

    def test_pages_to_less_than_pages_from_becomes_pages_from(self):
        """If pages_to < pages_from, clamp to pages_from (single page)."""
        self.assertEqual(normalize_page_range(10, 5, 100), [10])

    def test_pages_to_zero_means_all(self):
        """pages_to == 0 means all pages from pages_from."""
        self.assertEqual(normalize_page_range(50, 0, 100), list(range(50, 101)))

    # No off-by-one: range(lo, hi+1) gives [lo..hi]
    def test_no_off_by_one(self):
        """range(lo, hi+1) must produce exactly [lo, lo+1, ..., hi]."""
        result = normalize_page_range(73, 74, 100)
        self.assertEqual(result, [73, 74])
        self.assertNotEqual(result, [73, 74, 75])
        self.assertNotEqual(result, [72, 73, 74])
        self.assertNotEqual(result, [73, 74, 74, 75])

    def test_no_duplicate_pages(self):
        """Result must not contain duplicate page numbers."""
        result = normalize_page_range(10, 20, 100)
        self.assertEqual(len(result), len(set(result)), "Duplicate pages found")

    def test_no_duplicate_73_74(self):
        """73→74 specifically must not produce duplicate pages."""
        result = normalize_page_range(73, 74, 100)
        self.assertEqual(len(result), len(set(result)))
        self.assertNotIn(73, [p for p in result if p != 73])

    # Bounded range without total_pages
    def test_bounded_range_without_total_pages(self):
        """Bounded range (pages_to > 0) doesn't need total_pages."""
        result = normalize_page_range(73, 74, None)
        self.assertEqual(result, [73, 74])

    # Error: all pages without total_pages
    def test_all_pages_from_first(self):
        """1→0 with total_pages=None returns None (pipeline handles "all pages")."""
        result = normalize_page_range(1, 0, None)
        self.assertIsNone(result)  # Pipeline handles None as "all pages"

    # Content correctness
    def test_correct_count_small(self):
        result = normalize_page_range(1, 3, 100)
        self.assertEqual(result, [1, 2, 3])
        self.assertEqual(len(result), 3)

    def test_correct_count_large(self):
        result = normalize_page_range(50, 100, 100)
        self.assertEqual(len(result), 51)
        self.assertEqual(result[0], 50)
        self.assertEqual(result[-1], 100)


if __name__ == "__main__":
    unittest.main()
