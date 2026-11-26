"""Regression tests for the page decision inside ``process_page``.

The bug this guards against is the one that silently *lost content*:
a scanned page whose native text layer holds only a watermark was
classified as a text page and never sent to OCR, so the lesson on that
page was never extracted.

The tests below drive ``process_page`` with a fake page and a fake OCR
backend, so they assert the *decision*, not the rendering.
"""

from __future__ import annotations

import io
import unittest

from PIL import Image

from src.ingestion.page_processing import process_page
from src.ingestion.readers import InputImage, InputPage


def png_bytes() -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (20, 20), "white").save(output, format="PNG")
    return output.getvalue()


class FakeOcrWord:
    def __init__(self, text: str, confidence: float = 0.99):
        self.text = text
        self.bbox = [0.0, 0.0, 10.0, 0.0, 10.0, 10.0, 0.0, 10.0]
        self.confidence = confidence
        self.reading_order = 0


class FakeOcrResult:
    def __init__(self, words, model: str = "paddleocr::fake"):
        self.words = words
        self.model = model


class RecordingOcrBackend:
    """Records the calls and answers with a fixed word list."""

    fingerprint = {"backend": "fake", "version": 1}

    def __init__(self, words=None):
        self.calls = []
        self._words = words if words is not None else [FakeOcrWord("It's break time.")]

    def recognize(self, image_bytes: bytes, *, page_number: int):
        self.calls.append(page_number)
        return FakeOcrResult(self._words)


class PageDecisionTests(unittest.TestCase):
    def _page(self, **kwargs) -> InputPage:
        page = InputPage(
            page_number=kwargs.pop("page_number", 4),
            kind=kwargs.pop("kind", "pdf"),
            text_sources=kwargs.pop("text_sources", {"pypdf": ""}),
            images=kwargs.pop(
                "images", [InputImage(png_bytes(), "page-4.png", "page_render")]
            ),
            width=kwargs.pop("width", 842.0),
            height=kwargs.pop("height", 1190.0),
            dimension_unit=kwargs.pop("dimension_unit", "pdf_point"),
        )
        for key, value in kwargs.items():
            setattr(page, key, value)
        return page

    def _process(self, page, backend, **kwargs):
        return process_page(
            page,
            source_hash="a" * 64,
            source_file="book.pdf",
            ocr_backend=backend,
            **kwargs,
        )

    # -- the bug: a watermark-only layer must not silence OCR ---------------

    def test_watermark_only_page_is_ocr_ed_not_treated_as_text(self):
        """A page whose native layer holds only a watermark is a scan.

        This is the content-loss bug: the old rule ("use OCR when the
        native text is empty") saw a non-empty layer (``SACHHOC.COM``)
        and answered ``TEXT_LAYER`` — so the whole scanned page was
        never recognised.
        """

        backend = RecordingOcrBackend(
            [FakeOcrWord("It's break time."), FakeOcrWord("Let's play chess.")]
        )
        page = self._page(
            text_sources={"pypdf": "SACHHOC.COM"},
            native_chars=10,
            native_coverage=0.000011,
        )

        record, blocks = self._process(page, backend)

        self.assertEqual(backend.calls, [4], "the page must be sent to OCR")
        self.assertEqual(record["classification"], "IMAGE_PAGE")
        self.assertEqual(record["selected_source"], "ocr")
        self.assertEqual(len(blocks), 2)
        self.assertIn("It's break time.", [b["raw_text"] for b in blocks])

    def test_watermark_only_page_does_not_keep_the_watermark_as_content(self):
        """The watermark must not be presented as the page's text."""

        backend = RecordingOcrBackend([FakeOcrWord("Unit 10")])
        page = self._page(
            text_sources={"pypdf": "SACHHOC.COM"},
            native_chars=10,
            native_coverage=0.000011,
        )

        record, blocks = self._process(page, backend)

        texts = [b["raw_text"] for b in blocks]
        self.assertNotIn("SACHHOC.COM", texts)
        self.assertEqual(record["classification"], "IMAGE_PAGE")

    # -- the other classes -------------------------------------------------

    def test_scan_page_without_native_text_is_an_image_page(self):
        backend = RecordingOcrBackend()
        page = self._page(text_sources={"pypdf": ""}, native_chars=0)

        record, _blocks = self._process(page, backend)

        self.assertEqual(backend.calls, [4])
        self.assertEqual(record["classification"], "IMAGE_PAGE")

    def test_real_text_page_is_not_ocr_ed(self):
        """A born-digital page with a real text layer needs no OCR."""

        backend = RecordingOcrBackend()
        page = self._page(
            text_sources={"pypdf": "Unit 10 Break time activities" * 20},
            native_chars=560,
            native_coverage=0.30,
        )

        record, blocks = self._process(page, backend)

        self.assertEqual(backend.calls, [], "a real text page must not be OCR-ed")
        self.assertEqual(record["classification"], "TEXT_PAGE")
        self.assertEqual(record["selected_source"], "pypdf")
        self.assertTrue(blocks)

    def test_page_with_artwork_and_text_is_mixed(self):
        """Artwork may carry text of its own, so the native layer alone
        is not enough — the page is mixed and OCR adds the rest."""

        backend = RecordingOcrBackend([FakeOcrWord("window")])
        page = self._page(
            text_sources={"pypdf": "Unit 10" * 20},
            native_chars=140,
            native_coverage=0.05,
            has_artwork=True,
        )

        record, _blocks = self._process(page, backend)

        self.assertEqual(backend.calls, [4])
        self.assertEqual(record["classification"], "MIXED_PAGE")

    def test_page_with_nothing_readable_is_low_quality_not_success(self):
        """Nothing extracted => the page is flagged, never silently lost."""

        backend = RecordingOcrBackend(words=[])
        page = self._page(text_sources={"pypdf": ""}, native_chars=0)

        record, _blocks = self._process(page, backend)

        self.assertEqual(record["classification"], "LOW_QUALITY_PAGE")
        self.assertTrue(
            any(w.startswith("LOW_QUALITY_PAGE") for w in record["warnings"]),
            msg=record["warnings"],
        )

    def test_ocr_failure_marks_the_page_low_quality(self):
        class FailingBackend(RecordingOcrBackend):
            def recognize(self, image_bytes, *, page_number):
                self.calls.append(page_number)
                raise RuntimeError("OCR exploded")

        backend = FailingBackend()
        page = self._page(text_sources={"pypdf": ""}, native_chars=0)

        record, _blocks = self._process(page, backend)

        self.assertEqual(record["classification"], "LOW_QUALITY_PAGE")
        self.assertEqual(record["status"], "FAILED")

    def test_image_input_is_always_ocr_ed(self):
        backend = RecordingOcrBackend()
        page = InputPage(
            page_number=1,
            kind="image",
            text_sources={},
            images=[InputImage(png_bytes(), "scan.png", "input_image")],
            width=100.0,
            height=100.0,
            dimension_unit="pixel",
        )

        record, _blocks = self._process(page, backend)

        self.assertEqual(backend.calls, [1])
        self.assertEqual(record["classification"], "IMAGE_PAGE")

    def test_text_input_is_not_ocr_ed(self):
        backend = RecordingOcrBackend()
        page = InputPage(page_number=1, kind="text", text_sources={"utf8": "Hello world"})

        record, blocks = self._process(page, backend)

        self.assertEqual(backend.calls, [])
        self.assertEqual(record["classification"], "TEXT_PAGE")
        self.assertTrue(blocks)

    # -- the render scale travels with the page ----------------------------

    def test_page_records_the_scale_it_was_rendered_at(self):
        backend = RecordingOcrBackend()
        page = self._page(text_sources={"pypdf": ""}, native_chars=0, render_scale=1.5051)

        record, _blocks = self._process(page, backend)

        self.assertAlmostEqual(record["render_scale"], 1.5051, places=4)


if __name__ == "__main__":
    unittest.main()
