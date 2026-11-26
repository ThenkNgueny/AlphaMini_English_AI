"""Verified, read-only runtime contract for the ONE AlphaMini application.

Authoritative configuration:
* config/app.yaml  — application version, web address, primary Fuseki.
* config/rag.yaml  — single production embedding backend/model.
* config/fuseki.yaml — RDF/SHACL settings; its endpoint and Dataset must
  agree with app.yaml.  Never infer alternative production services.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import yaml

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class RuntimeContract:
    name: str
    version: str
    host: str
    port: int
    fuseki_url: str
    fuseki_dataset: str
    embedding_backend: str
    embedding_dim: int


def _yaml(path: str) -> dict:
    with (ROOT / path).open(encoding="utf-8") as handle:
        value = yaml.safe_load(handle) or {}
    if not isinstance(value, dict):
        raise ValueError(f"Configuration must be a mapping: {path}")
    return value


def load_runtime_contract() -> RuntimeContract:
    app = _yaml("config/app.yaml")
    kb = _yaml("config/fuseki.yaml")
    rag = _yaml("config/rag.yaml")
    project, web, fuseki = (
        app.get("project") or {}, app.get("web") or {}, app.get("fuseki") or {}
    )
    embedding = rag.get("embedding") or {}
    name = str(project.get("name") or "")
    version = str(project.get("version") or "")
    host = str(web.get("host") or "")
    port = int(web.get("port") or 0)
    primary_url = str(fuseki.get("endpoint_default") or "").rstrip("/")
    primary_dataset = str(fuseki.get("dataset_default") or "")
    backend = str(embedding.get("default_backend") or "").lower()
    dim = int(embedding.get("default_dim") or 0)
    if not name or not version:
        raise ValueError("config/app.yaml must contain project name and version")
    if host != "127.0.0.1" or port != 8000:
        raise ValueError("AlphaMini Web MUST use 127.0.0.1:8000")
    parsed = urlsplit(primary_url)
    if (parsed.scheme != "http" or parsed.hostname not in ("localhost", "127.0.0.1")
            or parsed.port != 3030 or parsed.path):
        raise ValueError("Primary Fuseki MUST use local port 3030")
    if primary_dataset != "AlphaminiEnglishAi":
        raise ValueError("Only the primary AlphaminiEnglishAi Dataset is supported")
    other = urlsplit(str((kb.get("endpoint") or {}).get("base") or ""))
    if (other.scheme != parsed.scheme or other.port != parsed.port or
            other.hostname not in ("localhost", "127.0.0.1")):
        raise ValueError("config/fuseki.yaml endpoint disagrees with config/app.yaml")
    if str((kb.get("dataset") or {}).get("name") or "") != primary_dataset:
        raise ValueError("config/fuseki.yaml Dataset disagrees with config/app.yaml")
    if backend != "e5" or dim != 384:
        raise ValueError("Production RAG requires multilingual-e5-small 384 dimensions")
    if bool((rag.get("source") or {}).get("pdf_ingestion_in_rag", True)):
        raise ValueError("A second PDF ingestion pipeline in RAG is forbidden")
    return RuntimeContract(name, version, host, port, primary_url,
                           primary_dataset, backend, dim)


RUNTIME = load_runtime_contract()
