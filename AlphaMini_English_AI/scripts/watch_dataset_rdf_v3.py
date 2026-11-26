"""Automatic incremental RDF generation when any SHA Dataset JSON changes.

Runs as a dedicated local worker. It watches content hashes, never PDF files.
Each successful rewrite is published atomically to data/rdf/v3/sources
and is validated via PK/FK + OWL/SHACL. Fuseki production is not touched.

One-shot:
 python -m scripts.watch_dataset_rdf_v3 --once
Continuous:
 python -m scripts.watch_dataset_rdf_v3 --interval 30
"""
from __future__ import annotations

import argparse
import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path

from src.kb.incremental_v3 import build_source_rdf
from src.mapping.refresh_lexical_v3 import refresh_lexical_graph

log=logging.getLogger(__name__)


def process_changed_sources(
    datasets_root: Path,
    rdf_root: Path,
    shapes: Path,
    *,
    per_cycle_limit: int | None = None,
) -> dict:
    """One cycle of the event loop, idempotent and safe to rerun."""
    if per_cycle_limit is not None and per_cycle_limit < 1:
        raise ValueError("per_cycle_limit must be >= 1")
    output={"datasets_seen":0,"updated":[],"cache_hits":0,"errors":[]}
    for path in sorted(datasets_root.glob("ds-*/dataset.json")):
        output["datasets_seen"] += 1
        if per_cycle_limit is not None and len(output["updated"]) >= per_cycle_limit:
            break
        try:
            result=build_source_rdf(path.parent,output_root=rdf_root,shapes_path=shapes)
            if result["cache_hit"]:
                output["cache_hits"] += 1
            else:
                output["updated"].append({
                    "dataset_id":result["dataset_id"],
                    "pages":result["processed_pages"],
                    "triples":result["rdf_triples"],
                    "complete":result["complete_source"],
                    "graph_uri":result["graph_uri"],
                })
        except Exception as exc:
            output["errors"].append({
                "dataset_id":path.parent.name,
                "error":f"{type(exc).__name__}: {exc}",
            })
    if not output["errors"]:
        try:
            linked=refresh_lexical_graph(datasets_root=datasets_root,rdf_root=rdf_root)
            output["lexical_linking"]={
                "cache_hit":linked["cache_hit"],
                "distinct_forms":linked["distinct_lexical_forms"],
                "evidence_occurrences":linked["lexical_evidence_occurrences"],
                "cross_dataset_shared_forms":linked["cross_dataset_shared_forms"],
                "unresolved_word_senses":linked["semantic_sense_unresolved"],
            }
        except Exception as exc:
            output["errors"].append({
                "dataset_id":"CORPUS_SEMANTICS",
                "error":f"{type(exc).__name__}: {exc}",
            })
    return output


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once",action="store_true")
    parser.add_argument("--interval",type=float,default=30)
    parser.add_argument("--datasets-root",type=Path,default=Path("data/datasets"))
    parser.add_argument("--rdf-root",type=Path,default=Path("data/rdf/v3/sources"))
    parser.add_argument("--shapes",type=Path,default=Path("ontology/education_shapes.ttl"))
    parser.add_argument("--max-updates-per-cycle",type=int,default=8)
    parser.add_argument("--max-cycles",type=int,default=None,
                        help="For supervised periodic jobs; omit to keep listening")
    args=parser.parse_args()
    if args.interval < 5 or args.max_updates_per_cycle < 1:
        parser.error("interval >= 5 seconds, max updates >= 1")
    cycles=0
    while True:
        cycles+=1
        t=time.monotonic()
        report=process_changed_sources(args.datasets_root,args.rdf_root,args.shapes,
                                       per_cycle_limit=args.max_updates_per_cycle)
        # Log only changes and errors, or first/one-shot run.
        if cycles==1 or report["updated"] or report["errors"]:
            print(json.dumps({
                "at":datetime.now(timezone.utc).isoformat(),
                "cycle":cycles,**report,
            },ensure_ascii=False),flush=True)
        if args.once or (args.max_cycles and cycles>=args.max_cycles):
            return 2 if report["errors"] else 0
        time.sleep(max(args.interval-(time.monotonic()-t),5))


if __name__=="__main__":
    raise SystemExit(main())
