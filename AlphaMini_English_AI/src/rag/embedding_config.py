"""Single runtime embedding policy: config/rag.yaml -> env override -> API/Chat/CLI.

This centralizes the production default and avoids divergent embedding versions
between different entrypoints. Hash is explicit rollback/test mode only.
"""
from __future__ import annotations

from os import getenv
from pathlib import Path

import yaml

_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "rag.yaml"
SUPPORTED_BACKENDS = frozenset({"e5", "hash"})


def _read_default_backend() -> str:
    with _CONFIG_PATH.open(encoding="utf-8") as stream:
        config = yaml.safe_load(stream) or {}
    name = str((config.get("embedding") or {}).get("default_backend") or "").strip().lower()
    if name not in SUPPORTED_BACKENDS:
        raise ValueError(f"Invalid embedding.default_backend in {_CONFIG_PATH}: {name!r}")
    return name


DEFAULT_BACKEND = _read_default_backend()


def active_embedder_name() -> str:
    """Use one configured backend; explicit env override is for controlled rollback."""
    name = getenv("ALPHAMINI_RAG_EMBEDDER", DEFAULT_BACKEND).strip().lower()
    if name not in SUPPORTED_BACKENDS:
        raise ValueError(f"Unsupported ALPHAMINI_RAG_EMBEDDER: {name!r}")
    return name


__all__ = ["DEFAULT_BACKEND", "SUPPORTED_BACKENDS", "active_embedder_name"]
