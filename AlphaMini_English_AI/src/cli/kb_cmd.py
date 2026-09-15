"""``python -m src.cli.main kb ...`` — SPARQL query + graph listing on Fuseki."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from src.kb.fuseki_client import FusekiClient


def _make_client(args: argparse.Namespace) -> FusekiClient:
    return FusekiClient(
        endpoint=args.fuseki_url,
        dataset=args.fuseki_dataset,
    )


def register_query(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("sparql", help="SPARQL SELECT/UPDATE/CONSTRUCT payload")
    parser.add_argument("--limit", type=int, default=100,
                        help="Cap rows in tabular output (does not mutate SPARQL)")


def register_list_graphs(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--json", dest="json_out", type=Path, default=None,
                        help="Write structured result to JSON file")


def run_query(args: argparse.Namespace) -> int:
    fc = _make_client(args)
    if not fc.ping():
        print(f"Fuseki chưa sẵn sàng tại {fc.base}", file=sys.stderr)
        return 3
    try:
        result = fc.query(args.sparql)
    except Exception as exc:
        print(f"QUERY FAILED: {exc}", file=sys.stderr)
        return 4
    bindings = result.get("results", {}).get("bindings", [])
    vars_ = result.get("head", {}).get("vars", [])
    if not bindings:
        print("(no rows)")
        return 0
    print(" | ".join(vars_))
    print("-" * (sum(len(v) + 3 for v in vars_)))
    for row in bindings[: args.limit]:
        print(" | ".join(str(row.get(v, {}).get("value", "")) for v in vars_))
    if len(bindings) > args.limit:
        print(f"... ({len(bindings) - args.limit} more rows truncated)")
    return 0


def run_list_graphs(args: argparse.Namespace) -> int:
    fc = _make_client(args)
    if not fc.ping():
        print(f"Fuseki chưa sẵn sàng tại {fc.base}", file=sys.stderr)
        return 3
    sparql = """
    SELECT ?g (COUNT(*) AS ?triples) WHERE {
      GRAPH ?g { ?s ?p ?o }
    } GROUP BY ?g ORDER BY DESC(?triples)
    """
    try:
        result = fc.query(sparql)
    except Exception as exc:
        print(f"LIST-GRAPHS FAILED: {exc}", file=sys.stderr)
        return 4
    bindings = result.get("results", {}).get("bindings", [])
    rows = [
        {"graph": b["g"]["value"], "triples": int(b["triples"]["value"])}
        for b in bindings
    ]
    print(f"{len(rows)} named graphs in {fc.base}:")
    for row in rows:
        print(f"  {row['triples']:>8}  {row['graph']}")
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"json_report={args.json_out}")
    return 0
