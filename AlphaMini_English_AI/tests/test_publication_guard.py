"""Production publication is forbidden until explicit approval."""
from types import SimpleNamespace

import pytest

from src.kb.publication_guard import (
    ProductionPublishBlocked, is_local_production_fuseki,
    require_production_publish_approval,
)
from src.kb.sync_service import KbSyncBlocked, sync_dataset_to_kb
from src.kb.pipeline import run_pipeline


class NoWriteClient:
    endpoint = "http://127.0.0.1:3030"
    dataset = "AlphaminiEnglishAi"
    def upload_turtle(self, *args, **kwargs):
        raise AssertionError("production write must never be called")


def test_default_guard_refuses_production(monkeypatch):
    monkeypatch.delenv("ALPHAMINI_PRODUCTION_PUBLISH_APPROVED", raising=False)
    with pytest.raises(ProductionPublishBlocked):
        require_production_publish_approval(NoWriteClient())


def test_guard_allows_disposable_dataset_without_prod_approval(monkeypatch):
    monkeypatch.delenv("ALPHAMINI_PRODUCTION_PUBLISH_APPROVED", raising=False)
    client=SimpleNamespace(endpoint="http://127.0.0.1:3031",dataset="AlphaminiTestNov10")
    assert is_local_production_fuseki(client) is False
    require_production_publish_approval(client)


def test_sync_blocks_before_dataset_or_live_graph_mutation(monkeypatch,tmp_path):
    monkeypatch.delenv("ALPHAMINI_PRODUCTION_PUBLISH_APPROVED", raising=False)
    with pytest.raises(KbSyncBlocked, match="Production Fuseki publish blocked"):
        sync_dataset_to_kb(tmp_path/"missing-dataset",fuseki=NoWriteClient())
    assert not (tmp_path/"missing-dataset").exists()


def test_direct_pipeline_blocks_production_upload(monkeypatch):
    monkeypatch.delenv("ALPHAMINI_PRODUCTION_PUBLISH_APPROVED", raising=False)
    with pytest.raises(ProductionPublishBlocked):
        run_pipeline([],fuseki=NoWriteClient(),dry_run=False,run_shacl=False)
