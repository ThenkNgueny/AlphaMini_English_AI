"""Preflight regression; never touches any Fuseki graph."""
import pytest

from src.kb.staging_guard import StagingPreflightError, require_isolated_staging
from src.kb.sync_state import KB_BUILD_VERSION


@pytest.fixture
def safe():
    return dict(
        endpoint="http://127.0.0.1:3131", dataset="AlphaminiTestOnly",
        production_endpoint="http://localhost:3030", production_dataset="AlphaminiEnglishAi",
        graph_uri="urn:alphamini:test:staging:ds-sample",
        existing_graphs=[], kb_version=f"{KB_BUILD_VERSION}:" + "a" * 16,
        rollback_ready=True, shacl_conforms=True, semantic_validated=True,
    )


def test_explicit_isolation_and_validation_required(safe):
    require_isolated_staging(**safe)
    bad = [
        ("endpoint", "http://localhost:3030"),
        ("endpoint", "http://127.0.0.1:3030"),
        ("dataset", "AlphaminiEnglishAi"),
        ("dataset", "WrongTest"),
        ("graph_uri", "urn:alphamini:graph:staging"),
        ("existing_graphs", ["urn:live:unrelated"]),
        ("existing_graphs", None),
        ("existing_graphs", {"error": "inventory unavailable"}),
        ("existing_graphs", [None]),
        ("kb_version", "kb-v12:" + "a" * 16),
        ("kb_version", f"{KB_BUILD_VERSION}:" + "z" * 16),
        ("rollback_ready", False),
        ("shacl_conforms", False),
        ("semantic_validated", False),
    ]
    for key, value in bad:
        with pytest.raises(StagingPreflightError):
            require_isolated_staging(**(safe | {key: value}))
