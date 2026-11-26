"""Regression tests for the PHASE 21 cache-invalidation holes.

Two independent cache layers can hand back a result that was produced
under *older* rules.  Both were open when PHASE 21 was verified:

**H1 — the web upload dedup.**  The dedup fingerprint is the SHA-256 of
the module versions in :data:`src.web.pipeline_fingerprint.PIPELINE_MODULES`.
The page classifier was not in that tuple, so retuning its thresholds
left the fingerprint unchanged: an upload of the same PDF over the same
page range was deduplicated against a job that had run with the old
classifier, and the old canonical snapshot was reused as-is.

**H2 — the canonical run cache.**  Its key is the SHA-256 of
``InputCanonicalPipeline.configuration()``.  The configuration listed the
pipeline version and the OCR backend, but never the classifier's
thresholds, so the same thing happened one layer down.

Both tests below fail against the pre-fix code and pass against the
fixed code.  They assert the *behaviour* (the key changes) rather than
the shape of the implementation.
"""

from __future__ import annotations

import hashlib
import json
import unittest


def _canonical_configuration():
    """Return the canonical cache configuration without touching the disk."""

    from src.ingestion.canonical_pipeline import InputCanonicalPipeline

    pipe = InputCanonicalPipeline.__new__(InputCanonicalPipeline)
    pipe.render_scale = 2.0
    pipe.adaptive_scale = True
    pipe.confidence_threshold = 0.85
    pipe.watermarks = ()
    pipe.ocr_backend = None
    return pipe.configuration(".pdf", [1, 2, 3])


def _canonical_fingerprint():
    config = _canonical_configuration()
    digest = hashlib.sha256(
        json.dumps(
            config,
            sort_keys=True,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    return digest, config


class UploadDedupFingerprintTests(unittest.TestCase):
    """H1 — the dedup fingerprint must see the classifier."""

    def test_classifier_is_part_of_the_fingerprint_modules(self):
        from src.web.pipeline_fingerprint import PIPELINE_MODULES

        for module in (
            "src.ingestion.page_classification",
            "src.ingestion.page_processing",
            "src.ingestion.readers",
            "src.ingestion.ocr_backend",
            "src.ingestion.canonical_pipeline",
            "src.ingestion.models",
        ):
            self.assertIn(module, PIPELINE_MODULES)

    def test_fingerprint_changes_when_the_classifier_changes(self):
        from src.ingestion import page_classification as pc
        from src.web import pipeline_fingerprint as pf

        original = pc.__version__
        try:
            before = pf.compute_pipeline_fingerprint()
            pc.__version__ = "999.999.999"
            after = pf.compute_pipeline_fingerprint()
        finally:
            pc.__version__ = original
        self.assertNotEqual(before, after)

    def test_fingerprint_changes_when_the_pipeline_version_changes(self):
        from src.ingestion import models
        from src.web import pipeline_fingerprint as pf

        original = models.PIPELINE_VERSION
        try:
            before = pf.compute_pipeline_fingerprint()
            models.PIPELINE_VERSION = "input-canonical-999.999"
            after = pf.compute_pipeline_fingerprint()
        finally:
            models.PIPELINE_VERSION = original
        self.assertNotEqual(before, after)

    def test_fingerprint_changes_when_only_a_threshold_changes(self):
        """H3 — a retuned threshold must move the fingerprint on its own.

        ``__version__`` only moves when a developer remembers to bump it.
        A threshold can be retuned without touching it, and then the
        canonical cache invalidates (the thresholds are part of the
        canonical configuration) while the web dedup fingerprint would
        stay put — leaving the web layer free to reuse a job whose
        canonical was produced under the old rule.
        """
        from src.ingestion import page_classification as pc
        from src.web import pipeline_fingerprint as pf

        original = pc.MIN_NATIVE_COVERAGE
        try:
            before = pf.compute_pipeline_fingerprint()
            pc.MIN_NATIVE_COVERAGE = original + 0.01
            after = pf.compute_pipeline_fingerprint()
        finally:
            pc.MIN_NATIVE_COVERAGE = original
        self.assertNotEqual(before, after)

    def test_fingerprint_is_stable_for_an_unchanged_pipeline(self):
        from src.web import pipeline_fingerprint as pf

        self.assertEqual(
            pf.compute_pipeline_fingerprint(), pf.compute_pipeline_fingerprint()
        )


class CanonicalCacheKeyTests(unittest.TestCase):
    """H2 — the canonical cache key must see the classifier's thresholds."""

    def test_configuration_carries_the_classifier_identity(self):
        config = _canonical_configuration()
        self.assertIn("page_classifier", config)
        classifier = config["page_classifier"]
        self.assertIn("min_native_coverage", classifier)
        self.assertIn("min_native_chars", classifier)
        self.assertIn("min_ocr_chars", classifier)
        self.assertIn("version", classifier)

    def test_canonical_fingerprint_changes_when_a_threshold_changes(self):
        from src.ingestion import page_classification as pc

        original = pc.MIN_NATIVE_COVERAGE
        try:
            before, _ = _canonical_fingerprint()
            pc.MIN_NATIVE_COVERAGE = original + 0.01
            after, _ = _canonical_fingerprint()
        finally:
            pc.MIN_NATIVE_COVERAGE = original
        self.assertNotEqual(before, after)

    def test_canonical_fingerprint_is_stable_for_unchanged_thresholds(self):
        first, _ = _canonical_fingerprint()
        second, _ = _canonical_fingerprint()
        self.assertEqual(first, second)


class PipelineModuleCoverageTests(unittest.TestCase):
    """Every module in the fingerprint must declare a version explicitly.

    The fingerprint falls back to ``file:mtime:size`` when a module has no
    ``__version__``.  That fallback is a trap: it makes the fingerprint
    depend on *when the file was saved* rather than on the rules it
    encodes, so an unrelated edit (or a checkout) silently invalidates
    every cached upload.  A module whose *content* decides what ends up
    in the dataset must therefore carry an explicit version.
    """

    #: Modules that decide what content is produced from a page.
    CONTENT_DECIDING_MODULES = (
        "src.ingestion.readers",
        "src.ingestion.page_classification",
        "src.ingestion.page_cache",
        "src.ingestion.page_processing",
        "src.ingestion.layout_regions",
        "src.ingestion.content_taxonomy",
        "src.ingestion.english_filter",
        "src.ingestion.ocr_backend",
        "src.ingestion.canonical_pipeline",
        "src.ingestion.cleaning",
        "src.ingestion.models",
        "src.ingestion.dataset_identity",
    )

    def test_every_fingerprint_module_declares_a_version(self):
        import importlib

        from src.web.pipeline_fingerprint import PIPELINE_MODULES

        missing = []
        for name in PIPELINE_MODULES:
            module = importlib.import_module(name)
            if not getattr(module, "__version__", None):
                missing.append(name)
        self.assertEqual(
            missing, [], f"modules without an explicit __version__: {missing}"
        )

    def test_content_deciding_modules_are_all_in_the_fingerprint(self):
        from src.web.pipeline_fingerprint import PIPELINE_MODULES

        for name in self.CONTENT_DECIDING_MODULES:
            self.assertIn(name, PIPELINE_MODULES)


class ClassifierIdentityTests(unittest.TestCase):
    """The identity helper itself must be a faithful summary."""

    def test_identity_reports_the_shipped_thresholds(self):
        from src.ingestion import page_classification as pc

        identity = pc.classifier_identity()
        self.assertEqual(identity["min_native_chars"], pc.MIN_NATIVE_CHARS)
        self.assertEqual(identity["min_ocr_chars"], pc.MIN_OCR_CHARS)
        self.assertAlmostEqual(
            identity["min_native_coverage"], pc.MIN_NATIVE_COVERAGE, places=6
        )
        self.assertEqual(identity["version"], pc.__version__)

    def test_identity_is_json_serialisable_and_stable(self):
        from src.ingestion import page_classification as pc

        first = pc.classifier_identity()
        second = pc.classifier_identity()
        self.assertEqual(first, second)
        json.dumps(first, sort_keys=True)


if __name__ == "__main__":
    unittest.main()
