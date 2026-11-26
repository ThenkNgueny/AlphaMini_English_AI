"""Tests for the per-page OCR cache.

The cache exists so that a page which was already recognised is not
recognised again when the requested page range changes.  The tests
below check the three properties that matter:

* a hit returns exactly the words that were stored,
* a miss never calls the recognition function,
* the key depends on every input that can change the result.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from src.ingestion.ocr_backend import OcrResult, OcrWord
from src.ingestion.page_cache import (
    CachedOcr,
    PageOcrCache,
    page_cache_key,
    words_from_payload,
    words_to_payload,
)


def _words():
    return [
        OcrWord(text="It's", bbox=[1.0, 2.0, 3.0, 4.0], confidence=0.97, reading_order=1),
        OcrWord(text="break", bbox=None, confidence=0.91, reading_order=2),
    ]


class PageCacheKeyTests(unittest.TestCase):
    def test_key_is_stable_for_the_same_inputs(self):
        first = page_cache_key(
            source_sha256="a" * 64,
            page_number=17,
            render_scale=1.5,
            ocr_fingerprint={"model": "x"},
        )
        second = page_cache_key(
            source_sha256="a" * 64,
            page_number=17,
            render_scale=1.5,
            ocr_fingerprint={"model": "x"},
        )
        self.assertEqual(first, second)

    def test_key_changes_with_page_number(self):
        base = dict(
            source_sha256="a" * 64,
            render_scale=1.5,
            ocr_fingerprint={"model": "x"},
        )
        self.assertNotEqual(
            page_cache_key(page_number=17, **base),
            page_cache_key(page_number=18, **base),
        )

    def test_key_changes_with_render_scale(self):
        base = dict(
            source_sha256="a" * 64,
            page_number=17,
            ocr_fingerprint={"model": "x"},
        )
        self.assertNotEqual(
            page_cache_key(render_scale=1.5, **base),
            page_cache_key(render_scale=2.0, **base),
        )

    def test_key_changes_with_ocr_fingerprint(self):
        base = dict(
            source_sha256="a" * 64,
            page_number=17,
            render_scale=1.5,
        )
        self.assertNotEqual(
            page_cache_key(ocr_fingerprint={"model": "x"}, **base),
            page_cache_key(ocr_fingerprint={"model": "y"}, **base),
        )

    def test_key_changes_with_source(self):
        base = dict(page_number=17, render_scale=1.5, ocr_fingerprint={"model": "x"})
        self.assertNotEqual(
            page_cache_key(source_sha256="a" * 64, **base),
            page_cache_key(source_sha256="b" * 64, **base),
        )


class PageOcrCacheTests(unittest.TestCase):
    def test_miss_then_hit(self):
        with TemporaryDirectory() as tmp:
            cache = PageOcrCache(Path(tmp))
            key = "k" * 64
            self.assertIsNone(cache.get(source_sha256="a" * 64, key=key))
            cache.put(
                source_sha256="a" * 64,
                key=key,
                words=words_to_payload(_words()),
                model="paddleocr::x/y",
            )
            entry = cache.get(source_sha256="a" * 64, key=key)
            self.assertIsNotNone(entry)
            self.assertEqual("paddleocr::x/y", entry["model"])
            self.assertEqual(2, len(entry["words"]))

    def test_entry_of_another_source_is_not_returned(self):
        with TemporaryDirectory() as tmp:
            cache = PageOcrCache(Path(tmp))
            key = "k" * 64
            cache.put(
                source_sha256="a" * 64,
                key=key,
                words=words_to_payload(_words()),
                model="m",
            )
            self.assertIsNone(cache.get(source_sha256="b" * 64, key=key))

    def test_damaged_entry_is_a_miss_not_an_error(self):
        with TemporaryDirectory() as tmp:
            cache = PageOcrCache(Path(tmp))
            key = "k" * 64
            path = cache._entry_path("a" * 64, key)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("{not json", encoding="utf-8")
            self.assertIsNone(cache.get(source_sha256="a" * 64, key=key))

    def test_entry_with_foreign_key_is_ignored(self):
        with TemporaryDirectory() as tmp:
            cache = PageOcrCache(Path(tmp))
            path = cache._entry_path("a" * 64, "k" * 64)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(
                    {"cache_version": 1, "key": "other", "words": [], "model": "m"}
                ),
                encoding="utf-8",
            )
            self.assertIsNone(cache.get(source_sha256="a" * 64, key="k" * 64))


class CachedOcrTests(unittest.TestCase):
    def test_miss_calls_recognition_and_fills_the_cache(self):
        with TemporaryDirectory() as tmp:
            cache = PageOcrCache(Path(tmp))
            resolver = CachedOcr(cache, source_sha256="a" * 64)
            calls = []

            def recognize():
                calls.append(1)
                return OcrResult(words=_words(), model="m")

            result = resolver.resolve(
                page_number=3,
                render_scale=1.5,
                ocr_fingerprint={"model": "x"},
                recognize=recognize,
            )
            self.assertEqual(1, len(calls))
            self.assertEqual(2, len(result.words))
            self.assertEqual(1, resolver.misses)
            self.assertEqual(0, resolver.hits)

    def test_hit_does_not_call_recognition(self):
        with TemporaryDirectory() as tmp:
            cache = PageOcrCache(Path(tmp))
            resolver = CachedOcr(cache, source_sha256="a" * 64)
            calls = []

            def recognize():
                calls.append(1)
                return OcrResult(words=_words(), model="m")

            kwargs = dict(
                page_number=3,
                render_scale=1.5,
                ocr_fingerprint={"model": "x"},
            )
            first = resolver.resolve(recognize=recognize, **kwargs)
            second = resolver.resolve(recognize=recognize, **kwargs)
            self.assertEqual(1, len(calls))
            self.assertEqual(1, resolver.hits)
            self.assertEqual(
                [w.text for w in first.words], [w.text for w in second.words]
            )

    def test_different_render_scale_is_a_different_entry(self):
        with TemporaryDirectory() as tmp:
            cache = PageOcrCache(Path(tmp))
            resolver = CachedOcr(cache, source_sha256="a" * 64)
            calls = []

            def recognize():
                calls.append(1)
                return OcrResult(words=_words(), model="m")

            resolver.resolve(
                page_number=3,
                render_scale=1.5,
                ocr_fingerprint={"model": "x"},
                recognize=recognize,
            )
            resolver.resolve(
                page_number=3,
                render_scale=2.0,
                ocr_fingerprint={"model": "x"},
                recognize=recognize,
            )
            self.assertEqual(2, len(calls))


class WordPayloadTests(unittest.TestCase):
    def test_round_trip_keeps_text_bbox_and_confidence(self):
        original = _words()
        restored = words_from_payload(words_to_payload(original))
        self.assertEqual(2, len(restored))
        self.assertEqual("It's", restored[0].text)
        self.assertEqual([1.0, 2.0, 3.0, 4.0], restored[0].bbox)
        self.assertAlmostEqual(0.97, restored[0].confidence)
        self.assertEqual(1, restored[0].reading_order)
        self.assertIsNone(restored[1].bbox)


if __name__ == "__main__":
    unittest.main()
