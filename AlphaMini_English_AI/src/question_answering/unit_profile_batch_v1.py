"""Batch-build derived Unit Understanding profiles from the verified Fuseki KB.

Example:
  python -m src.question_answering.unit_profile_batch_v1 --grade 3 --volume 2 --unit 16
  python -m src.question_answering.unit_profile_batch_v1 --grade 5 --limit 3
  python -m src.question_answering.unit_profile_batch_v1 --all --limit 10

This is NOT an ingestion of images and DOES NOT modify source RDF.
"""
from __future__ import annotations

import argparse
import json
import sys

from .service import ConversationContext
from .source_typed_listing_v3 import _source_ranges
from .source_unit_keyword_v3 import _SOURCE, _unit_sections


def discover_unit_targets(service, *, grade=None, volume=None, unit=None):
    index = service._graph_index()
    books = {
        g: index.dataset_books[g][0]
        for g in index.dataset_graphs
        if _SOURCE.fullmatch(g) and index.dataset_books.get(g)
        and (grade is None or index.dataset_books[g][0].grade == grade)
        and (volume is None or index.dataset_books[g][0].volume == volume)
    }
    graphs = sorted(books)
    if not graphs:
        return []
    sections = _unit_sections(service, graphs, _source_ranges(service, graphs))
    targets = []
    for graph, data in sections.items():
        if graph not in books:
            continue
        book = books[graph]
        for start, kind, number, title in data["sections"]:
            if kind != "unit" or (unit is not None and number != unit):
                continue
            targets.append({
                "grade": book.grade, "volume": book.volume,
                "unit": number, "title": title, "page": start, "graph": graph,
            })
    # A Unit is identified by both grade and volume, not number alone.
    return sorted(targets, key=lambda t: (t["grade"], t["volume"], t["unit"]))


def build_unit_profiles(service, targets, *, dry_run=False):
    results = []
    for target in targets:
        if dry_run:
            results.append({**target, "status": "would_build"})
            continue
        question = (f"Unit {target['unit']} lớp {target['grade']} "
                    f"tập {target['volume']} dạy về gì?")
        try:
            answer = service.ask(question)
            ok = answer.error is None and answer.intent.intent == "GET_UNIT_INFO"
            results.append({
                **target, "status": "ok" if ok else "failed",
                "error": answer.error if not ok else None,
                "source_count": len(answer.rows),
            })
        except Exception as exc:
            results.append({**target, "status": "error",
                            "error": type(exc).__name__})
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Build verified, text-only Unit Understanding JSON profiles",
    )
    parser.add_argument("--grade", type=int, choices=range(1, 13))
    parser.add_argument("--volume", type=int, choices=(1, 2))
    parser.add_argument("--unit", type=int, choices=range(1, 21))
    parser.add_argument("--all", action="store_true",
                        help="Explicitly allow cross-grade indexing")
    parser.add_argument("--limit", type=int, default=120)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if args.grade is None and not args.all:
        parser.error("Specify --grade or explicitly opt in with --all")
    if not 1 <= args.limit <= 120:
        parser.error("--limit must be between 1 and 120")
    # Delayed import prevents loading web runtime when testing target indexing.
    from src.web.qa_backend_v3 import create_web_qa

    service = create_web_qa(ConversationContext()).service
    service.analysis_mode = "kb_only"
    targets = discover_unit_targets(
        service, grade=args.grade, volume=args.volume, unit=args.unit,
    )
    results = build_unit_profiles(service, targets[:args.limit],
                                  dry_run=args.dry_run)
    summary = {
        "units_detected": len(targets),
        "units_processed": len(results),
        "successful": sum(r["status"] == "ok" for r in results),
        "failed": sum(r["status"] in ("failed", "error") for r in results),
        "dry_run": args.dry_run, "results": results,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 1 if summary["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
