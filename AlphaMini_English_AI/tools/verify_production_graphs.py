"""Verify the three Dataset graphs in production (read-only).

Reads the live named graphs back with SPARQL and reports the facts that
matter for the KB contract: triple count, vocabulary coverage, the
hierarchy, the ordering and the absence of self-loops.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.kb.fuseki_client import FusekiClient  # noqa: E402

EX = "https://alphamini.edu.vn/ontology#"

#: Dataset ids that have a published graph in production.  The graph URI is
#: *resolved* from the live named-graph list instead of being hard-coded:
#: a hard-coded URI silently reports "graph exists=False" after a
#: republish, even though the graph is right there under a newer
#: ``kb-vNN`` / fingerprint / timestamp.
DATASET_IDS = {
    "ds-0d20233d637d6d93": "Tap-1",
    "ds-16c56ba97ee9c2a2": "Global 1",
    "ds-8181c9225c20091d": "Tap-2",
    "ds-9d116addc2d7f578": "Global 2",
    "ds-1d6dbee9a76bcd48": "Global 5 Tap-2",
}

#: ``urn:alphamini:kb:<dataset>:<kb-version>:<fingerprint>:<timestamp>``
GRAPH_URI_RE = re.compile(
    r"^urn:alphamini:kb:(?P<dataset>ds-[0-9a-f]+):"
    r"kb-v(?P<build>\d+):(?P<fingerprint>[0-9a-f]+):"
    r"(?P<stamp>\d{8}T\d{6}Z)$"
)


def resolve_graphs(dataset_ids: dict[str, str], live: set[str]) -> dict[str, str]:
    """Pick the newest live graph of every requested dataset.

    Args:
        dataset_ids: mapping ``dataset id`` -> human label.
        live: the live named-graph URIs.

    Returns:
        mapping ``human label`` -> graph URI.  A dataset without any
        live graph is omitted, so the caller can report it as missing
        instead of querying a stale URI.
    """
    best: dict[str, tuple[tuple[int, str], str]] = {}
    for uri in live:
        match = GRAPH_URI_RE.match(uri)
        if match is None or match.group("dataset") not in dataset_ids:
            continue
        key = (int(match.group("build")), match.group("stamp"))
        current = best.get(match.group("dataset"))
        if current is None or key > current[0]:
            best[match.group("dataset")] = (key, uri)
    return {
        f"{dataset_ids[ds]} ({ds})": uri for ds, (_, uri) in best.items()
    }

QUERIES = [
    ("total triples", "SELECT (COUNT(*) AS ?n) WHERE {{ GRAPH <{g}> {{ ?s ?p ?o }} }}"),
    ("VocabularyItem", "SELECT (COUNT(*) AS ?n) WHERE {{ GRAPH <{g}> {{ ?s a <{ex}VocabularyItem> }} }}"),
    ("Unit", "SELECT (COUNT(*) AS ?n) WHERE {{ GRAPH <{g}> {{ ?s a <{ex}Unit> }} }}"),
    ("Lesson", "SELECT (COUNT(*) AS ?n) WHERE {{ GRAPH <{g}> {{ ?s a <{ex}Lesson> }} }}"),
    ("partOfUnit", "SELECT (COUNT(*) AS ?n) WHERE {{ GRAPH <{g}> {{ ?s <{ex}partOfUnit> ?o }} }}"),
    ("partOfBook", "SELECT (COUNT(*) AS ?n) WHERE {{ GRAPH <{g}> {{ ?s <{ex}partOfBook> ?o }} }}"),
    ("orderInBook", "SELECT (COUNT(*) AS ?n) WHERE {{ GRAPH <{g}> {{ ?s <{ex}orderInBook> ?o }} }}"),
    ("orderInUnit", "SELECT (COUNT(*) AS ?n) WHERE {{ GRAPH <{g}> {{ ?s <{ex}orderInUnit> ?o }} }}"),
    ("derivedFromBlock", "SELECT (COUNT(*) AS ?n) WHERE {{ GRAPH <{g}> {{ ?s <{ex}derivedFromBlock> ?o }} }}"),
    ("sourcePage", "SELECT (COUNT(*) AS ?n) WHERE {{ GRAPH <{g}> {{ ?s <{ex}sourcePage> ?o }} }}"),
    ("self-loops", "SELECT (COUNT(*) AS ?n) WHERE {{ GRAPH <{g}> {{ ?s ?p ?s }} }}"),
]

def main() -> int:
    """Print the production graph audit (read-only).

    Returns:
        the process exit code.
    """
    client = FusekiClient()
    live = set(client.list_graphs())
    graphs = resolve_graphs(DATASET_IDS, live)

    for dataset_id, label in DATASET_IDS.items():
        if not any(f"({dataset_id})" in key for key in graphs):
            print(f"\n=== {label} ({dataset_id}) ===")
            print("  graph exists : False — no live graph for this dataset")

    for label, graph in graphs.items():
        print(f"\n=== {label} ===")
        print(f"  graph exists : {graph in live}")
        for name, template in QUERIES:
            q = template.format(g=graph, ex=EX)
            try:
                rows = client.query(q)["results"]["bindings"]
                value = rows[0]["n"]["value"] if rows else "0"
            except Exception as exc:  # noqa: BLE001
                value = f"ERR {type(exc).__name__}"
            print(f"  {name:18}: {value}")

        for pred in ("orderInBook", "unitNumber", "orderInUnit"):
            q = (
                "SELECT ?s ?o WHERE { GRAPH <" + graph + "> { ?s <" + EX + pred + "> ?o } }"
                " ORDER BY ?o"
            )
            try:
                rows = client.query(q)["results"]["bindings"]
            except Exception:  # noqa: BLE001
                continue
            if not rows:
                continue
            items = [
                f"{r['s']['value'].rsplit('/', 1)[-1]}={r['o']['value']}" for r in rows[:8]
            ]
            print(f"  {pred:18}: {', '.join(items)}{' …' if len(rows) > 8 else ''}")

    print("\n=== production totals ===")
    all_graphs = client.list_graphs()
    total = 0
    for g in all_graphs:
        n = client.count_triples(g)
        total += n
        print(f"  {n:>7}  {g}")
    print(f"  ----  {len(all_graphs)} graphs / {total} triples")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
