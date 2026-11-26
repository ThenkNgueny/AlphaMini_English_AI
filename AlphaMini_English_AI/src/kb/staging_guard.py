"""Fail-closed preflight for a future isolated staging integration run.

Pure checks: no network or writes. An operator must separately verify the
actual endpoint and graph inventory; this function is not write approval.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from .sync_state import KB_BUILD_VERSION

_FINGERPRINT_PREFIX = re.compile(r"[0-9a-f]{16}\Z")


class StagingPreflightError(ValueError):
    """Isolation/version/rollback condition has not been demonstrated."""


def require_isolated_staging(
    *,
    endpoint: str,
    dataset: str,
    production_endpoint: str,
    production_dataset: str,
    graph_uri: str,
    existing_graphs: list[str],
    kb_version: str,
    rollback_ready: bool,
    shacl_conforms: bool,
    semantic_validated: bool,
) -> None:
    """Validate an *empty*, dedicated test Fuseki dataset before upload.

    Require both a different server endpoint and dataset: a named graph in
    the production dataset is NOT isolation. The caller must obtain the graph
    inventory via a strict query (not ``list_graphs`` which masks errors),
    verify rollback backup/process, and run semantic/SHACL validation first.
    This guard never performs PUT, DROP or promotion.
    """
    def address(value: str) -> tuple[str, str]:
        parsed = urlsplit(value.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise StagingPreflightError("explicit HTTP(S) endpoint required")
        host = parsed.hostname.lower()
        if host in {"localhost", "127.0.0.1", "::1"}:
            host = "loopback"
        return parsed.scheme, f"{host}:{parsed.port or (443 if parsed.scheme == 'https' else 80)}"

    if address(endpoint) == address(production_endpoint):
        raise StagingPreflightError("test server must differ from production server")
    if not dataset or dataset == production_dataset or not dataset.startswith("AlphaminiTest"):
        raise StagingPreflightError("dedicated AlphaminiTest dataset required")
    if not isinstance(existing_graphs, list) or any(not isinstance(uri, str) for uri in existing_graphs):
        raise StagingPreflightError("verified graph inventory list required")
    if existing_graphs:
        raise StagingPreflightError("test dataset must be empty, not just the staging graph")
    if not graph_uri.startswith("urn:alphamini:test:staging:") or " " in graph_uri:
        raise StagingPreflightError("dedicated test staging URI required")
    prefix = f"{KB_BUILD_VERSION}:"
    if not kb_version.startswith(prefix) or not _FINGERPRINT_PREFIX.fullmatch(kb_version[len(prefix):]):
        raise StagingPreflightError("current KB build and dataset fingerprint required")
    if not rollback_ready or not semantic_validated or not shacl_conforms:
        raise StagingPreflightError("rollback, semantic validation and SHACL must pass")
