"""Snapshot a named graph to Turtle before a production mutation.

Read-only against Fuseki: reads the named graph and writes it to a local
``.ttl`` file so a rollback is possible if the replacement turns out to be
wrong.  Never mutates any graph.

Usage:
    .venv/Scripts/python.exe tools/snapshot_graph.py <graph_uri> <out.ttl>
"""
from __future__ import annotations

import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rdflib import Graph  # noqa: E402

from src.kb.fuseki_client import FusekiClient  # noqa: E402


def main() -> int:
    if len(sys.argv) < 3:
        print("usage: snapshot_graph.py <graph_uri> <out.ttl>", file=sys.stderr)
        return 2
    graph_uri = sys.argv[1]
    out = Path(sys.argv[2])
    out.parent.mkdir(parents=True, exist_ok=True)

    fc = FusekiClient()
    n = fc.count_triples(graph_uri)
    if n <= 0:
        print(f"refusing to snapshot empty graph: {graph_uri}", file=sys.stderr)
        return 1

    # CONSTRUCT the whole graph back as Turtle.  The SPARQL endpoint of
    # Fuseki accepts an Accept header that decides the serialisation, so
    # the same query that reads the triples also yields the file.
    construct = (
        "CONSTRUCT { ?s ?p ?o } "
        f"WHERE {{ GRAPH <{graph_uri}> {{ ?s ?p ?o }} }}"
    )
    from src.kb.fuseki_client import DEFAULT_ENDPOINT

    url = f"{DEFAULT_ENDPOINT}/{fc.dataset}/query"
    req = urllib.request.Request(
        url,
        data=construct.encode("utf-8"),
        headers={"Accept": "text/turtle", "Content-Type": "application/sparql-query"},
    )
    with urllib.request.urlopen(req, timeout=fc.timeout) as resp:
        data = resp.read().decode("utf-8")
    out.write_text(data, encoding="utf-8")
    reparsed = Graph().parse(data=data, format="turtle")
    print(f"snapshot: {graph_uri}")
    print(f"  triples reported : {n}")
    print(f"  triples reparsed : {len(reparsed)}")
    print(f"  bytes written    : {len(data.encode('utf-8'))}")
    print(f"  file             : {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
