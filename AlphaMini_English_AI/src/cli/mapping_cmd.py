"""``python -m src.cli.main mapping`` — Mapping stub (Phase 2+, ontology mapping)."""
from __future__ import annotations

import argparse
import sys


def register(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("graph", nargs="?", default=None,
                        help="Named graph cần map (Phase 2+: ontology alignment).")
    parser.add_argument("--source-ontology", default=None)
    parser.add_argument("--target-ontology", default=None)


def run(args: argparse.Namespace) -> int:
    print("Mapping chưa được implement trong Phase 1 (cần Phase 2+ — ontology alignment).",
          file=sys.stderr)
    if args.graph:
        print(f"Graph: {args.graph!r}", file=sys.stderr)
    return 5
