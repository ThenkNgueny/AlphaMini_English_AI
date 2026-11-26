"""Fail-closed configuration audit; read-only, safe on a running production machine."""
from __future__ import annotations

import json
from dataclasses import asdict

from src.runtime_contract import RUNTIME
from src.rag.embedding_config import DEFAULT_BACKEND


def check_contract() -> dict:
    if DEFAULT_BACKEND != RUNTIME.embedding_backend:
        raise ValueError("Embedding runtime differs from config/app + config/rag contract")
    from scripts import start_web
    from src.web import app as web_app
    if (start_web.DEFAULT_PORT != RUNTIME.port or start_web.HOST != RUNTIME.host
            or web_app.APP_VERSION != RUNTIME.version):
        raise ValueError("Web version, host or port differ from the config/app.yaml contract")
    return {"status": "PASS", "runtime": asdict(RUNTIME),
            "notes": "Config only; no network, ingestion or Fuseki mutation"}


if __name__ == "__main__":
    print(json.dumps(check_contract(), ensure_ascii=False, indent=2))
