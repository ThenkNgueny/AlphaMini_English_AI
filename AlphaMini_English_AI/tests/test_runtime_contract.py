"""One authoritative runtime config, no second Web, no stale hash default."""
from dataclasses import replace
from pathlib import Path

import pytest

from scripts import start_web
from scripts.check_runtime_contract import check_contract
from src.runtime_contract import RUNTIME, load_runtime_contract
from src.rag.embedding_config import DEFAULT_BACKEND, active_embedder_name
from src.web import app as web_app


def test_runtime_contract_is_single_source_of_truth():
    assert load_runtime_contract() == RUNTIME
    assert RUNTIME.port == start_web.DEFAULT_PORT == 8000
    assert RUNTIME.host == start_web.HOST == "127.0.0.1"
    assert RUNTIME.version == web_app.APP_VERSION == web_app.app.version
    assert RUNTIME.fuseki_dataset == "AlphaminiEnglishAi"
    assert RUNTIME.fuseki_url == "http://127.0.0.1:3030"
    assert DEFAULT_BACKEND == active_embedder_name() == RUNTIME.embedding_backend == "e5"
    assert RUNTIME.embedding_dim == 384
    assert check_contract()["status"] == "PASS"


def test_health_runtime_version_and_fuseki_contract():
    from fastapi.testclient import TestClient
    with TestClient(web_app.app) as client:
        response = client.get("/health")
        assert response.status_code == 200
        obj = response.json()
        assert obj["version"] == RUNTIME.version
        assert obj["fuseki_url"] == RUNTIME.fuseki_url
        assert obj["fuseki_dataset"] == RUNTIME.fuseki_dataset


def test_invalid_embedding_env_rejected(monkeypatch):
    monkeypatch.setenv("ALPHAMINI_RAG_EMBEDDER", "unknown-vendor")
    with pytest.raises(ValueError):
        active_embedder_name()


def test_qwen_launcher_must_use_single_foreground_web():
    root = Path(__file__).resolve().parents[1]
    qwen = (root / "scripts/start_alpha_qwen3.ps1").read_text("utf8")
    assert "scripts.start_web --restart" in qwen
    assert "activate_e5_local.ps1" in qwen
    assert "Stop-Process" not in qwen
    assert "Start-Process -FilePath $python" not in qwen
    assert "uvicorn" not in qwen


def test_docs_describe_runtime_e5_not_legacy_hash():
    root = Path(__file__).resolve().parents[1]
    web_readme = (root / "src/web/README.md").read_text("utf8")
    assert "config/app.yaml" in web_readme
    assert "config/rag.yaml" in web_readme
    assert "dev_web.ps1" in web_readme
    assert "HashBag" in web_readme
