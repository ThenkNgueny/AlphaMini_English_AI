"""Fail-closed guard for local production Fuseki graph writes.

All software paths that publish into the AlphaMini production Fuseki must
check this explicit approval. Read/query operations are not restricted.
Disjoint disposable server instances are unaffected.
"""
from __future__ import annotations

import os
from urllib.parse import urlsplit

PRODUCTION_DATASET = "AlphaminiEnglishAi"
APPROVAL_ENV = "ALPHAMINI_PRODUCTION_PUBLISH_APPROVED"


class ProductionPublishBlocked(PermissionError):
    pass


def is_local_production_fuseki(client: object) -> bool:
    if getattr(client, "dataset", None) != PRODUCTION_DATASET:
        return False
    endpoint = str(getattr(client, "endpoint", "") or "")
    parsed = urlsplit(endpoint)
    return (
        parsed.hostname in ("localhost", "127.0.0.1", "::1")
        and (parsed.port or (443 if parsed.scheme == "https" else 80)) == 3030
    )


def require_production_publish_approval(client: object) -> None:
    if is_local_production_fuseki(client) and os.getenv(APPROVAL_ENV) != "1":
        raise ProductionPublishBlocked(
            f"Production Fuseki publish blocked. Set {APPROVAL_ENV}=1 only after"
            " explicit graph migration/promotion authorization."
        )
