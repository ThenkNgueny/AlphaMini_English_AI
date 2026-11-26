"""All live QA scripts must use only the primary Fuseki Dataset, read-only."""
import inspect
import pytest

from scripts.primary_v3_readonly import (
    PRIMARY_DATASET, PRIMARY_ENDPOINT, require_primary_read_only,
)


def test_guard_accepts_existing_primary_fuseki():
    require_primary_read_only(PRIMARY_ENDPOINT, PRIMARY_DATASET)
    require_primary_read_only("http://localhost:3030", PRIMARY_DATASET)


@pytest.mark.parametrize("endpoint,dataset", [
    ("http://127.0.0.1:3030", "AlphaminiTestV3"),
    ("http://127.0.0.1:3033", "AlphaminiEnglishAi"),
    ("https://127.0.0.1:3030", "AlphaminiEnglishAi"),
    ("http://wronghost:3030", "AlphaminiEnglishAi"),
    ("http://127.0.0.1:3030/AlphaminiTestV3", "AlphaminiEnglishAi"),
])
def test_guard_refuses_secondary_dataset_or_server(endpoint, dataset):
    with pytest.raises(PermissionError):
        require_primary_read_only(endpoint, dataset)


def test_all_live_qa_default_parameters_use_primary():
    from scripts.qa_gold_acceptance_v3 import run as gold_run
    from scripts.qa_machine_regression_v3 import run as machine_run
    from scripts.qa_v3_full_corpus_smoke import run as smoke_run
    from scripts.qa_v3_bilingual_page_sweep import run as bilingual_run
    for run in (gold_run, machine_run, smoke_run, bilingual_run):
        defaults = inspect.signature(run).parameters
        assert defaults["dataset"].default == PRIMARY_DATASET
        assert defaults["endpoint"].default == PRIMARY_ENDPOINT


def test_finalizer_disallows_republishing_retired_stage():
    from scripts.finalize_v3_staging import run
    # The previous finalize flag is left as a fail-closed CLI compatibility
    # guard; do not execute the expensive full OCR/RDF pipeline here.
    import inspect
    source = inspect.getsource(run)
    assert "staging /AlphaminiTestV3 is retired" in source
    assert "sync_isolated(execute=True)" not in source
