"""``python -m src.cli.main status`` — sanity check Fuseki + working/canonical dirs."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from src.kb.fuseki_client import FusekiClient


def register(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--canonical-root", type=Path, default=Path("data/canonical"),
        help="Canonical store root to inspect (default: data/canonical)",
    )
    parser.add_argument(
        "--working-root", type=Path, default=Path("data/working"),
        help="Working-run root to inspect (default: data/working)",
    )
    parser.add_argument(
        "--json", dest="json_out", type=Path, default=None,
        help="Write structured status to JSON",
    )


def run(args: argparse.Namespace, *, fuseki_url: str, fuseki_dataset: str) -> int:
    fc = FusekiClient(endpoint=fuseki_url, dataset=fuseki_dataset)
    fuseki_ok = fc.ping()

    canonical_ok = args.canonical_root.exists()
    working_ok = args.working_root.exists()

    canonical_runs: list[Path] = []
    if canonical_ok:
        canonical_runs = sorted(args.canonical_root.rglob("payload.json"))

    status = {
        "fuseki": {
            "endpoint": fc.endpoint,
            "dataset": fc.dataset,
            "ping": fuseki_ok,
        },
        "canonical_root": {
            "path": str(args.canonical_root),
            "exists": canonical_ok,
            "runs": len(canonical_runs),
        },
        "working_root": {
            "path": str(args.working_root),
            "exists": working_ok,
        },
    }

    print(f"Fuseki:           {fuseki_ok and 'OK' or 'DOWN'}  {fc.base}")
    print(f"Canonical root:   {canonical_ok and 'OK' or 'MISSING'}  "
          f"{args.canonical_root}  ({len(canonical_runs)} runs)")
    print(f"Working root:     {working_ok and 'OK' or 'MISSING'}  {args.working_root}")

    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"json_report={args.json_out}")

    return 0 if fuseki_ok else 1
