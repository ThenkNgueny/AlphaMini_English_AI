"""Safe E2E harness contracts; full JVM acceptance is a separate opt-in CLI."""
from hashlib import sha256
import json
from pathlib import Path

import pytest
from pypdf import PdfReader

from scripts.acceptance_e2e_isolated import (
    DATASET_NAME, REPORT, _assert_source_readback, make_fixture_pdf,
)
from src.kb.staging_guard import require_isolated_staging, StagingPreflightError
from src.kb.sync_state import KB_BUILD_VERSION


def test_synthetic_pdf_is_valid_selectable_text(tmp_path):
    path = tmp_path / "small.pdf"
    make_fixture_pdf(path)
    assert path.stat().st_size < 20000
    content = PdfReader(str(path)).pages[0].extract_text()
    assert "red pencil" in content
    assert "Unit 1" in content


def test_source_readback_uses_exact_iri_not_invented_literal():
    class FakeClient:
        def count_triples(self, graph):
            assert graph == "urn:alphamini:test:staging:abc"
            return 33

        def query(self, sparql):
            assert "ex:SourceBlock" in sparql
            assert "<urn:alphamini:test:source:block-1>" in sparql
            assert "ex:sourceBlockId" not in sparql
            return {"boolean": True}

    assert _assert_source_readback(
        FakeClient(), "urn:alphamini:test:staging:abc",
        {"block-1": "urn:alphamini:test:source:block-1"},
    ) == 33


def test_write_preflight_rejects_production_even_with_approval_flags():
    with pytest.raises(StagingPreflightError):
        require_isolated_staging(
            endpoint="http://127.0.0.1:3030",
            dataset="AlphaminiEnglishAi",
            production_endpoint="http://127.0.0.1:3030",
            production_dataset="AlphaminiEnglishAi",
            graph_uri="urn:alphamini:test:staging:abc",
            existing_graphs=[],
            kb_version=f"{KB_BUILD_VERSION}:" + "0"*16,
            rollback_ready=True, shacl_conforms=True,
            semantic_validated=True,
        )


def test_script_is_not_tied_to_main_service_and_has_no_second_ingestion_pipeline():
    script = (Path(__file__).resolve().parents[1] /
              "scripts/acceptance_e2e_isolated.py").read_text("utf8")
    assert "TemporaryDirectory" in script
    assert "--mem" in script
    assert "fuseki-runtime" in script
    assert "src.web.routes_upload.ingest_runner.schedule" in script
    assert "AlphaminiTestAcceptance" in script
    assert "original_sha" in script
    assert "E5SmallEmbedder" in script
    assert "localhost:3030" not in script
