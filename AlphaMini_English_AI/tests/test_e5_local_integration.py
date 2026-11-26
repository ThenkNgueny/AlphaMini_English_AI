"""E5 setup regression tests; no weights required to run these tests."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from src.rag.e5_embedder import configured_embedder
from src.rag.embedder import HashBagEmbedder
from src.rag.pipeline_adapter import KBRagProvider


def test_e5_is_single_default_without_env(monkeypatch):
    monkeypatch.delenv("ALPHAMINI_RAG_EMBEDDER", raising=False)
    sentinel = object()
    with patch("src.rag.pipeline_adapter.configured_embedder", return_value=sentinel) as factory:
        provider = KBRagProvider()
    assert provider.service.embedder is sentinel
    factory.assert_called_once_with("e5")


def test_chat_provider_uses_configured_embedder(monkeypatch):
    sentinel = object()
    monkeypatch.setenv("ALPHAMINI_RAG_EMBEDDER", "e5")
    with patch("src.rag.pipeline_adapter.configured_embedder", return_value=sentinel) as factory:
        provider = KBRagProvider()
    assert provider.service.embedder is sentinel
    factory.assert_called_once_with("e5")


def test_missing_e5_does_not_fallback_to_hash(tmp_path, monkeypatch):
    monkeypatch.setenv("ALPHAMINI_E5_MODEL_PATH", str(tmp_path / "missing"))
    with pytest.raises(RuntimeError, match="E5"):
        configured_embedder("e5")


def test_local_install_scripts_are_in_project():
    root = Path(__file__).resolve().parents[1]
    for rel in ("scripts/setup_e5_local.ps1", "scripts/activate_e5_local.ps1",
                "docs/embedding-e5-local.md"):
        assert (root / rel).is_file()
