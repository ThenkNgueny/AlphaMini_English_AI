"""Read-only Fuseki Dataset/Named Graph picker for the Chat workspace.

A Dataset is selected ONLY by name from Fuseki's local admin inventory at
127.0.0.1:3030; never accept a user URL, port or arbitrary SPARQL. Graphs
are validated against the selected Dataset's live named-graph inventory.
This module does not modify RDF, catalogue, Dataset, or Fuseki configuration.
"""
from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass
from urllib.request import Request, urlopen

from src.kb.fuseki_client import FusekiClient
from src.kb.publication_guard import PRODUCTION_DATASET

FUSEKI_URL = "http://127.0.0.1:3030"
DEFAULT_DATASET = PRODUCTION_DATASET
_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{0,63}$")
_GRAPH_QUERY = "SELECT ?g WHERE { GRAPH ?g {} } LIMIT 400"
_ANY_QUERY = "ASK { { ?s ?p ?o } UNION { GRAPH ?g { ?s ?p ?o } } }"
_COUNT_QUERY = """SELECT (COUNT(*) AS ?n) WHERE {
  { ?s ?p ?o } UNION { GRAPH ?g { ?s ?p ?o } }
}"""
_CACHE_TTL = 12.0
# Cache the expensive accurate count independently from fast readiness checks.
# Exact SPARQL COUNT is ONLY used in the Dataset picker, never in /chat/source.
_TRIPLE_COUNT_TTL = 120.0
_count_lock = threading.Lock()
_triple_count_cache: dict[str, tuple[float, int]] = {}
_catalogue_lock = threading.Lock()
_catalogue_cached: tuple[float, tuple[str, ...]] = (0.0, ())


class DatasetSelectionError(ValueError):
    """Unknown or malformed Fuseki selection; no implicit fallback."""


@dataclass(frozen=True)
class DatasetInfo:
    name: str
    graph_uris: tuple[str, ...]
    triples: int | None
    has_data: bool | None = None

    @property
    def ready(self) -> bool:
        return self.has_data if self.has_data is not None else bool(self.triples)

    @property
    def v3_source_graphs(self) -> tuple[str, ...]:
        return tuple(g for g in self.graph_uris
                     if re.fullmatch(r"urn:alphamini:kb-v3:source:[0-9a-f]{64}", g))

    def public(self) -> dict:
        return {
            "name": self.name, "triples": self.triples,
            "graphs": list(self.graph_uris),
            "graph_count": len(self.graph_uris),
            "source_graphs": len(self.v3_source_graphs),
            "qa_mode": ("v3-read-only" if self.name == DEFAULT_DATASET
                        and self.v3_source_graphs else
                        "rdf-read-only" if self.ready else "empty"),
            "connected": True,
            "read_only": True,
        }


def list_registered_datasets(*, refresh: bool = False) -> list[str]:
    """Only one local Fuseki server, no remote host or free-form endpoint."""
    global _catalogue_cached
    now = time.monotonic()
    with _catalogue_lock:
        if not refresh and _catalogue_cached[1] and now - _catalogue_cached[0] < _CACHE_TTL:
            return list(_catalogue_cached[1])
    request = Request(FUSEKI_URL + "/$/datasets", headers={"Accept": "application/json"})
    with urlopen(request, timeout=5) as response:
        payload = json.load(response)
    found: set[str] = set()
    for item in payload.get("datasets", [])[:128]:
        name = str(item.get("ds.name") or "").removeprefix("/")
        if _NAME.fullmatch(name) and ".." not in name and not name.endswith("."):
            found.add(name)
    names = tuple(sorted(found, key=lambda name: (
        name != DEFAULT_DATASET, name.casefold()
    )))
    with _catalogue_lock:
        _catalogue_cached = (time.monotonic(), names)
    return list(names)


def validate_dataset_name(value: str | None) -> str:
    name = (value or DEFAULT_DATASET).strip()
    if not _NAME.fullmatch(name) or ".." in name or name.endswith("."):
        raise DatasetSelectionError("Tên Dataset không hợp lệ.")
    if name not in list_registered_datasets():
        # Refresh once if the Dataset was just created in Fuseki.
        if name not in list_registered_datasets(refresh=True):
            raise DatasetSelectionError("Dataset chưa được đăng ký trong Fuseki :3030.")
    return name


def inspect_dataset(name: str, *, timeout: float = 12.0) -> DatasetInfo:
    name = validate_dataset_name(name)
    client = FusekiClient(
        endpoint=FUSEKI_URL, dataset=name, timeout=timeout, max_attempts=1
    )
    graph_result = client.query(_GRAPH_QUERY)
    graphs = tuple(
        row["g"]["value"] for row in graph_result.get("results", {}).get("bindings", [])
        if row.get("g", {}).get("value")
    )
    # This is a readiness probe, not a full census. Counting every triple in
    # a multi-million-triple KB on every UI poll causes intermittent 503s.
    # A quick ASK preserves accurate empty/non-empty semantics; unknown counts
    # are represented as None, never a fabricated triple total.
    has_data = bool(client.query(_ANY_QUERY).get("boolean", False))
    return DatasetInfo(name=name, graph_uris=graphs, triples=None, has_data=has_data)


def resolve_selection(dataset: str | None, graph: str | None = None) -> tuple[DatasetInfo, str | None]:
    """Verify the requested graph belongs to the exact selected Dataset."""
    info = inspect_dataset(validate_dataset_name(dataset))
    selected_graph = (graph or "").strip()
    if selected_graph and (re.search(r'[\x00-\x20<>{}"|^`\\]', selected_graph)
                           or not selected_graph.startswith(("urn:", "http://", "https://"))):
        raise DatasetSelectionError("Tên Named Graph không hợp lệ.")
    if selected_graph and selected_graph not in info.graph_uris:
        raise DatasetSelectionError("Named graph không tồn tại trong Dataset đã chọn.")
    return info, selected_graph or None



def cached_triple_count(name: str) -> int | None:
    """Read the last exact Fuseki count without starting a new SPARQL query."""
    with _count_lock:
        row = _triple_count_cache.get(name)
    return row[1] if row is not None else None


def _exact_triple_count(name: str, *, refresh: bool = False) -> int | None:
    """Read-only exact Fuseki count, cached by Dataset for 2 minutes.

    Timeout or server busy cannot make the entire Dataset selector unavailable.
    An unknown count stays None; it must never be rendered as zero.
    """
    now = time.monotonic()
    with _count_lock:
        cached = _triple_count_cache.get(name)
        if cached and not refresh and now - cached[0] < _TRIPLE_COUNT_TTL:
            return cached[1]
    try:
        client = FusekiClient(
            endpoint=FUSEKI_URL, dataset=name, timeout=8, max_attempts=1,
        )
        payload = client.query(_COUNT_QUERY)
        rows = payload.get("results", {}).get("bindings", [])
        if not rows:
            return None
        count = int(rows[0]["n"]["value"])
        if count < 0:
            return None
    except Exception:
        # Counts are optional display metadata, not a readiness gate.
        return cached[1] if cached is not None else None
    with _count_lock:
        _triple_count_cache[name] = (time.monotonic(), count)
    return count


def list_dataset_descriptions(*, refresh: bool = False) -> list[dict]:
    descriptions = []
    for name in list_registered_datasets(refresh=refresh):
        try:
            info = inspect_dataset(name)
            row = info.public()
            row["triples"] = _exact_triple_count(name, refresh=refresh) if info.ready else 0
            descriptions.append(row)
        except Exception as exc:
            # Keep a disconnected entry visible, but never mark it usable.
            descriptions.append({
                "name": name, "connected": False, "read_only": True,
                "qa_mode": "unavailable", "triples": 0, "graphs": [],
                "graph_count": 0, "source_graphs": 0,
                "error": f"{type(exc).__name__}: {exc}",
            })
    return descriptions
