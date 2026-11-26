"""Staging sync must fail closed for every production endpoint and dataset."""
import pytest
from scripts.sync_v3_isolated import require_isolated


@pytest.mark.parametrize(("endpoint","dataset"),[
    ("http://127.0.0.1:3030","AlphaminiEnglishAi"),
    ("http://127.0.0.1:3033","AlphaminiTestV3"),
    ("http://127.0.0.1:3033","AlphaminiEnglishAi"),
    ("http://localhost:3032","AlphaminiTestV3"),
    ("http://otherhost:3033","AlphaminiTestV3"),
    ("https://127.0.0.1:3033","AlphaminiTestV3"),
    ("http://127.0.0.1:3033/other","AlphaminiTestV3"),
])
def test_sync_refuses_nonisolated_fuseki(endpoint,dataset):
    with pytest.raises(PermissionError):
        require_isolated(endpoint,dataset)


def test_sync_accepts_only_disposable_staging_pair():
    require_isolated("http://127.0.0.1:3030","AlphaminiTestV3")
    require_isolated("http://localhost:3030","AlphaminiTestV3")


def test_retired_staging_writer_fails_closed_without_network():
    from scripts.sync_v3_isolated import sync_isolated
    with pytest.raises(PermissionError, match="retired"):
        sync_isolated(execute=True)
    with pytest.raises(PermissionError, match="retired"):
        sync_isolated(execute=False)
