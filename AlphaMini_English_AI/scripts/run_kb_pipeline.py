"""End-to-end CLI runner cho KB-First pipeline.

Usage:
    python -m scripts.run_kb_pipeline <blocks.jsonl> [options]

Options:
  --fuseki URL         Fuseki endpoint (default: http://localhost:3030)
  --dataset NAME       Dataset name (default: AlphaminiEnglishAi)
  --graph URI          Named graph URI (default: urn:alphamini:canonical:<timestamp>)
  --dry-run            Build graph but skip upload
  --no-shacl           Skip SHACL validation step
  --out PATH           Also save the Turtle serialization to PATH
  --reset              Drop target graph before upload (caution!)

Exit codes:
  0 = success (data uploaded)
  1 = invalid args
  2 = pipeline runtime error
  3 = SHACL conform violation (when --strict)
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

# Add repo root to sys.path when run as a script.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.kb.fuseki_client import FusekiClient
from src.kb.pipeline import run_pipeline


def _build_argparser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("blocks_jsonl", type=Path, help="blocks.jsonl from canonical run")
    p.add_argument("--fuseki", default="http://localhost:3030", help="Fuseki endpoint")
    p.add_argument("--dataset", default="AlphaminiEnglishAi", help="Fuseki dataset name")
    p.add_argument("--graph", help="Named graph URI (default: auto)")
    p.add_argument("--dry-run", action="store_true", help="skip Fuseki upload")
    p.add_argument("--no-shacl", dest="run_shacl", action="store_false", help="skip SHACL")
    p.add_argument("--strict", action="store_true", help="exit 3 if SHACL not conforms")
    p.add_argument("--out", type=Path, help="also save Turtle to PATH")
    p.add_argument("--reset", action="store_true", help="drop target graph before upload")
    p.add_argument("--verbose", "-v", action="store_true", help="verbose logging")
    return p


def main(argv: list[str] | None = None) -> int:
    ap = _build_argparser()
    args = ap.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    blocks = args.blocks_jsonl
    if not blocks.exists():
        print(f"ERROR: blocks.jsonl not found: {blocks}", file=sys.stderr)
        return 1

    fc: FusekiClient | None = None
    if not args.dry_run:
        fc = FusekiClient(endpoint=args.fuseki, dataset=args.dataset)
        try:
            fc.ping()
        except Exception as exc:
            print(f"ERROR: cannot reach Fuseki at {args.fuseki} ({exc})", file=sys.stderr)
            return 1

    if args.reset and fc is not None and args.graph:
        try:
            fc.drop_named_graph(args.graph)
        except Exception as exc:
            print(f"WARN: failed to drop graph {args.graph}: {exc}", file=sys.stderr)

    try:
        out = run_pipeline(
            blocks_jsonl=blocks,
            fuseki=fc,
            graph_uri=args.graph,
            dry_run=args.dry_run,
            run_shacl=args.run_shacl,
        )
    except Exception as exc:
        print(f"ERROR: pipeline failed: {exc}", file=sys.stderr)
        return 2

    graph = out["graph"]
    summary = {
        "triples": len(graph),
        "events": out["event_count"],
        "nodes": len(out["nodes"]),
        "entities": len(out["entities"]),
        "graph_uri": out["graph_uri"],
        "shacl_conforms": (out["shacl_report"] or {}).get("conforms"),
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))

    if args.out:
        turtle = graph.serialize(format="turtle")
        args.out.write_text(turtle, encoding="utf-8")
        print(f"turtle saved to {args.out}")

    if args.strict and summary["shacl_conforms"] is False:
        return 3

    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
