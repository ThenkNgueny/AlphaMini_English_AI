"""Regression: an invalid graph must never reach Fuseki.

Two defects are locked down here:

1. ``src.kb.pipeline.run_pipeline()`` uploaded the graph even when the
   SHACL validation reported a violation.  The upload succeeded, the
   read-back count matched, and the contract violation only surfaced
   in a downstream query.

2. ``scripts/ingest_book.py`` uploaded *before* it validated, so a
   non-conforming graph was already in the store when the caller was
   told ``shacl_conforms=False``.

The tests use a fake Fuseki client: no real Fuseki is contacted.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import src.kb.pipeline as pipeline_mod  # noqa: E402
from src.kb.pipeline import ShaclValidationError, run_pipeline  # noqa: E402


class RecordingFuseki:
    """Records the uploads instead of performing them."""

    def __init__(self) -> None:
        self.uploaded: list[tuple[str | None, int]] = []

    def upload_turtle(self, turtle, graph=None, **kwargs):
        self.uploaded.append((graph, len(turtle)))
        return 200

    def ping(self) -> bool:
        return True


BLOCKS = [
    {
        "page_number": 1,
        "block_id": "p1-b1",
        "text": "Unit 1",
        "block_type": "heading",
        "bbox": [10, 10, 300, 60],
        "confidence": 0.99,
    },
]


@pytest.fixture()
def forced_violation(monkeypatch):
    """Make the SHACL validator report a violation."""
    monkeypatch.setattr(
        pipeline_mod,
        "_run_shacl",
        lambda graph: {
            "conforms": False,
            "violation_count": 3,
            "report_text": "synthetic violation",
            "violations": [
                {
                    "focusNode": "urn:alphamini:test:ex:Exercise-1",
                    "resultPath": "ex:partOfUnit",
                    "sourceConstraintComponent": "sh:MinCountConstraintComponent",
                }
            ],
        },
    )


class TestPipelineShaclGate:
    """``run_pipeline`` must refuse to upload a non-conforming graph."""

    def test_non_conforming_graph_is_not_uploaded(self, forced_violation):
        fuseki = RecordingFuseki()
        with pytest.raises(ShaclValidationError) as excinfo:
            run_pipeline(
                BLOCKS,
                fuseki=fuseki,
                graph_uri="urn:alphamini:test:gate",
                dry_run=False,
                run_shacl=True,
            )
        assert fuseki.uploaded == [], "the invalid graph was uploaded"
        assert excinfo.value.report.get("conforms") is False
        assert excinfo.value.report.get("violation_count") == 3

    def test_unknown_validation_result_also_blocks(self, monkeypatch):
        """``conforms=None`` means the validator itself failed.

        That is *not* a pass — an unknown result must not unlock an
        upload.
        """
        monkeypatch.setattr(
            pipeline_mod,
            "_run_shacl",
            lambda graph: {"conforms": None, "error": "validator crashed"},
        )
        fuseki = RecordingFuseki()
        with pytest.raises(ShaclValidationError):
            run_pipeline(
                BLOCKS,
                fuseki=fuseki,
                graph_uri="urn:alphamini:test:gate-none",
                dry_run=False,
                run_shacl=True,
            )
        assert fuseki.uploaded == []

    def test_conforming_graph_is_uploaded(self, monkeypatch):
        """The gate must not block a valid graph (no false positive)."""
        monkeypatch.setattr(
            pipeline_mod,
            "_run_shacl",
            lambda graph: {"conforms": True, "violation_count": 0, "violations": []},
        )
        fuseki = RecordingFuseki()
        out = run_pipeline(
            BLOCKS,
            fuseki=fuseki,
            graph_uri="urn:alphamini:test:gate-ok",
            dry_run=False,
            run_shacl=True,
        )
        assert len(fuseki.uploaded) == 1
        assert out["graph_uri"] == "urn:alphamini:test:gate-ok"

    def test_dry_run_does_not_raise_on_violation(self, forced_violation):
        """A dry run is a diagnostic mode.

        It must report the violation instead of raising — the operator
        asked for exactly that information.  Nothing is uploaded, so
        the gate has nothing to protect.
        """
        out = run_pipeline(
            BLOCKS,
            fuseki=RecordingFuseki(),
            graph_uri="urn:alphamini:test:gate-dry",
            dry_run=True,
            run_shacl=True,
        )
        report = out.get("shacl_report") or {}
        assert report.get("conforms") is False
        assert report.get("violation_count") == 3

    def test_shacl_skipped_still_uploads(self):
        """``run_shacl=False`` is an explicit opt-out — it must work."""
        fuseki = RecordingFuseki()
        run_pipeline(
            BLOCKS,
            fuseki=fuseki,
            graph_uri="urn:alphamini:test:gate-off",
            dry_run=False,
            run_shacl=False,
        )
        assert len(fuseki.uploaded) == 1


class TestIngestBookValidatesBeforeUpload:
    """``scripts/ingest_book.py`` must validate the payload *first*."""

    def test_invalid_turtle_is_detected_before_upload(self, tmp_path):
        from scripts.ingest_book import validate_turtle_shacl

        shapes = ROOT / "ontology" / "education_shapes.ttl"
        assert shapes.is_file(), "the shape file must exist"

        # A Turtle payload that violates the shapes: a VocabularyItem
        # without the label its shape requires (``ex:labelEn`` minCount 1).
        bad_ttl = (
            "@prefix ex: <https://alphamini.edu.vn/ontology#> .\n"
            "<urn:alphamini:test:ex:VocabularyItem-nolabel> a ex:VocabularyItem .\n"
        )
        conforms, report = validate_turtle_shacl(bad_ttl, shapes)
        assert conforms is False, "the invalid payload was accepted"
        assert report, "a failing validation must carry a report"

    def test_valid_turtle_passes(self, tmp_path):
        from scripts.ingest_book import validate_turtle_shacl

        shapes = ROOT / "ontology" / "education_shapes.ttl"
        ok_ttl = (
            "@prefix ex: <https://alphamini.edu.vn/ontology#> .\n"
            "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n"
            "<urn:alphamini:test:ex:VocabularyItem-ok> a ex:VocabularyItem ;\n"
            '    ex:slug "abcdef12" ;\n'
            '    ex:labelEn "apple" .\n'
        )
        conforms, report = validate_turtle_shacl(ok_ttl, shapes)
        assert conforms is True, report

    def test_unparsable_payload_is_rejected(self, tmp_path):
        from scripts.ingest_book import validate_turtle_shacl

        shapes = ROOT / "ontology" / "education_shapes.ttl"
        conforms, report = validate_turtle_shacl("this is not turtle <<<", shapes)
        assert conforms is False
        assert "parse failed" in report.lower()


class TestIngestBookExitCode:
    """A failed validation must not report success to the caller."""

    def test_cli_returns_nonzero_when_shacl_fails(self, monkeypatch):
        import scripts.ingest_book as ingest_book

        def fake_ingest(*args, **kwargs):
            return ingest_book.IngestResult(
                book_id="test",
                pdf_hash=None,
                cache_hit=False,
                canonical_path=None,
                graph_uri="urn:alphamini:test:exiting",
                triples_uploaded=0,
                entities_created=0,
                entities_merged=0,
                shacl_conforms=False,
                cross_links_added=0,
                duration_sec=0.1,
            )

        monkeypatch.setattr(ingest_book, "ingest", fake_ingest)
        monkeypatch.setattr(
            sys, "argv", ["ingest_book", "--mock", "--book-id", "test"]
        )
        assert ingest_book.main() == 3, "a failed gate must not exit 0"

    def test_cli_returns_zero_on_success(self, monkeypatch):
        import scripts.ingest_book as ingest_book

        def fake_ingest(*args, **kwargs):
            return ingest_book.IngestResult(
                book_id="test",
                pdf_hash=None,
                cache_hit=False,
                canonical_path=None,
                graph_uri="urn:alphamini:test:exiting-ok",
                triples_uploaded=10,
                entities_created=1,
                entities_merged=0,
                shacl_conforms=True,
                cross_links_added=0,
                duration_sec=0.1,
            )

        monkeypatch.setattr(ingest_book, "ingest", fake_ingest)
        monkeypatch.setattr(
            sys, "argv", ["ingest_book", "--mock", "--book-id", "test"]
        )
        assert ingest_book.main() == 0
