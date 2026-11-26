"""Read-only Fuseki registry check: only /AlphaminiEnglishAi is the project KB.

This legacy-named helper CANNOT create /AlphaminiTestV3 or any other
Dataset. No automatic provisioning, deletion, or Fuseki process creation.
"""
from __future__ import annotations

import argparse
import json
import urllib.request
from urllib.parse import urlsplit

from src.kb.publication_guard import PRODUCTION_DATASET

DEFAULT_ENDPOINT = "http://127.0.0.1:3030"


def list_datasets(endpoint: str) -> set[str]:
    with urllib.request.urlopen(endpoint.rstrip("/") + "/$/datasets", timeout=10) as response:
        payload = json.load(response)
    if not isinstance(payload.get("datasets"), list):
        raise RuntimeError("Unexpected Fuseki dataset registry")
    return {
        item["ds.name"] for item in payload["datasets"]
        if isinstance(item, dict) and isinstance(item.get("ds.name"), str)
    }


def ensure_qa_dataset(
    *,
    endpoint: str = DEFAULT_ENDPOINT,
    dataset: str = PRODUCTION_DATASET,
    create: bool = False,
) -> dict:
    if create:
        raise PermissionError(
            "Creation of additional Fuseki datasets is disabled. "
            "Only the already-existing /AlphaminiEnglishAi may be used."
        )
    parts = urlsplit(endpoint)
    if (parts.scheme != "http" or parts.hostname not in
            ("localhost", "127.0.0.1") or parts.port != 3030 or
            parts.path not in ("", "/") or parts.query or parts.fragment or
            dataset != PRODUCTION_DATASET):
        raise PermissionError("Only localhost:3030 /AlphaminiEnglishAi is allowed")
    known = list_datasets(endpoint)
    if "/" + PRODUCTION_DATASET not in known:
        raise RuntimeError(
            "Primary /AlphaminiEnglishAi Dataset missing; refused to create it"
        )
    return {
        "endpoint": endpoint, "qa_dataset": PRODUCTION_DATASET,
        "status": "ALREADY_EXISTS", "production_dataset_present": True,
        "production_modified": False, "dataset_created": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--create", action="store_true")
    args = parser.parse_args()
    print(json.dumps(ensure_qa_dataset(create=args.create), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
