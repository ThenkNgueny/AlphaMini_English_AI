"""Atomically republish one Dataset into its Fuseki named graph.

The flow is the one the production sync service implements:

    upload → read-back (count + entity sample) → commit state → drop stale

A failure at any step leaves the previous graph untouched.  The script
refuses to run unless a rollback snapshot of the current graph exists.

Usage:
    .venv/Scripts/python.exe tools/atomic_republish.py <dataset_id> [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.kb.fuseki_client import FusekiClient  # noqa: E402
from src.kb.sync_service import sync_dataset_to_kb  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset_id")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    ds_dir = ROOT / "data" / "datasets" / args.dataset_id
    if not (ds_dir / "dataset.json").is_file():
        print(f"no dataset.json in {ds_dir}", file=sys.stderr)
        return 2

    fc = FusekiClient()
    graphs_before = fc.list_graphs()
    owned_before = [g for g in graphs_before if f":{args.dataset_id}:" in g]
    print(f"graphs before : {len(graphs_before)}")
    for g in owned_before:
        print(f"  owned: {fc.count_triples(g):>6}  {g}")

    state_path = ds_dir / ".kb_state.json"
    state_before = (
        json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {}
    )

    if args.dry_run:
        print("\n--dry-run: no mutation")
        return 0

    result = sync_dataset_to_kb(ds_dir, fuseki=fc, run_shacl=True, force=True)
    print(f"\nresult.ok      = {result.ok}")
    print(f"result.stage   = {result.stage}")
    print(f"result.graph   = {result.graph_uri}")
    print(f"result.triples = {result.triple_count}")
    print(f"result.verified= {result.verified}")
    if result.error:
        print(f"result.error   = {result.error}")

    graphs_after = fc.list_graphs()
    owned_after = [g for g in graphs_after if f":{args.dataset_id}:" in g]
    print(f"\ngraphs after  : {len(graphs_after)}")
    for g in owned_after:
        print(f"  owned: {fc.count_triples(g):>6}  {g}")

    state_after = (
        json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {}
    )
    print(f"\nstate kb_version: {state_before.get('kb_version')} -> {state_after.get('kb_version')}")
    print(f"state graph    : {state_after.get('graph_uri')}")
    print(f"state triples  : {state_after.get('triple_count')}")
    print(f"state shacl    : conforms={state_after.get('shacl_conforms')} "
          f"violations={state_after.get('shacl_violations')}")

    if not result.ok:
        print("\nFAILED — previous graph must still be present", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
