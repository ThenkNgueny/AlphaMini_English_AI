from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from src.ingestion.canonical_pipeline import InputCanonicalPipeline
from src.ingestion.page_processing import process_page
from src.ingestion.readers import InputImage, InputPage


class NoOcrBackend:
    fingerprint = {"backend": "no-ocr-test", "version": 1}

    def recognize(self, image_bytes: bytes, *, page_number: int):  # pragma: no cover
        raise AssertionError("OCR must not run for plain text input")


class FailingOcrBackend:
    def recognize(self, image_bytes: bytes, *, page_number: int):
        raise RuntimeError("test OCR unavailable")


def png_bytes() -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (20, 20), "white").save(output, format="PNG")
    return output.getvalue()


class IngestionRuntimeTests(unittest.TestCase):
    def test_text_pipeline_normalizes_and_reuses_verified_canonical(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "lesson.txt"
            source.write_text("  Hello\r\n\r\n\r\nWorld  ", encoding="utf-8")
            canonical = root / "canonical"
            pipeline = InputCanonicalPipeline(ocr_backend=NoOcrBackend())

            first = pipeline.process(source, output_root=canonical)
            second = pipeline.process(source, output_root=canonical)

            self.assertEqual("SUCCESS", first.book["status"])
            self.assertEqual("Hello\n\nWorld", first.blocks[0]["normalized_text"])
            self.assertFalse(first.cache_hit)
            self.assertTrue(second.cache_hit)
            self.assertEqual("COMPLETE", second.validation["status"])

if __name__ == "__main__":
    unittest.main()
