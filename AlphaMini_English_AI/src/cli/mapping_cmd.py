"""``python -m src.cli.main mapping`` — inspect the ontology mapping of a Dataset.

The command is **read-only**: it rebuilds the mapping of a Dataset in
memory through the real pipeline (``src.kb.pipeline.run_pipeline`` with
``dry_run=True``) and reports what the graph contains — the entity
classes, the stage counters and the SHACL verdict.

It never publishes and never writes into a named graph.  Publishing is
the job of ``kb sync`` / the ingest runner, which own the SHACL gate
and the Fuseki read-back.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from src.ingestion.dataset_identity import is_artifact_dir_name
from src.kb.dataset_loader import load_dataset
from src.kb.pipeline import run_pipeline
from src.ontology.loader import ONTOLOGY_NS

#: The classes the mapping pipeline can produce, in the order the report
#: prints them.  A class that is absent is simply reported as ``0`` —
#: the list is a *reading order*, not a whitelist of expected classes.
_REPORT_CLASSES = (
    "CurriculumSeries",
    "Grade",
    "Book",
    "Unit",
    "Lesson",
    "Section",
    "Track",
    "Activity",
    "VocabularyItem",
    "SentencePattern",
    "PhonicsLetter",
    "GrammarPoint",
    "Topic",
)


def register(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "dataset",
        nargs="?",
        default=None,
        help="Dataset directory or Dataset id (vd: ds-0d20233d637d6d93).",
    )
    parser.add_argument(
        "--datasets-root",
        type=Path,
        default=Path("data/datasets"),
        help="Root chứa các Dataset (default: data/datasets).",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Map tất cả Dataset trong --datasets-root.",
    )
    parser.add_argument(
        "--no-shacl",
        action="store_true",
        help="Bỏ qua bước validate SHACL (mặc định: có validate).",
    )
    parser.add_argument(
        "--json",
        dest="json_out",
        type=Path,
        default=None,
        help="Ghi kết quả ra file JSON.",
    )


def _resolve_dataset_dir(
    target: str, datasets_root: Path
) -> Path | None:
    """Resolve a Dataset id or a path to the Dataset directory."""
    candidate = Path(target)
    if candidate.is_dir():
        return candidate
    for d in sorted(datasets_root.iterdir()) if datasets_root.is_dir() else []:
        if d.is_dir() and d.name == target:
            return d
    return None


def _class_counts(graph) -> dict[str, int]:
    """Count the instances per ontology class in the built graph."""
    from rdflib import RDF, URIRef

    counts: dict[str, int] = {}
    for s, _p, o in graph.triples((None, RDF.type, None)):
        if not isinstance(o, URIRef):
            continue
        if not str(o).startswith(ONTOLOGY_NS):
            continue
        name = str(o)[len(ONTOLOGY_NS):]
        counts[name] = counts.get(name, 0) + 1
    return counts


def _map_one(dataset_dir: Path, *, run_shacl: bool) -> dict:
    """Build the mapping of one Dataset in memory and describe it."""
    dataset_json, blocks, load_report = load_dataset(dataset_dir)
    result = run_pipeline(
        blocks,
        dry_run=True,
        run_shacl=run_shacl,
        pdf_filename=dataset_json.get("source_filename"),
    )
    graph = result.get("graph")
    shacl_report = result.get("shacl_report") or {}
    counts = _class_counts(graph) if graph is not None else {}
    return {
        "dataset": dataset_dir.name,
        "source_filename": dataset_json.get("source_filename"),
        "blocks": len(blocks),
        "pages_loaded": len(load_report.pages_seen),
        "triples": len(graph) if graph is not None else 0,
        "entities": len(result.get("entities") or []),
        "nodes": len(result.get("nodes") or []),
        "class_counts": counts,
        "stage_counts": result.get("stage_counts") or {},
        "shacl_conforms": shacl_report.get("conforms"),
        "shacl_violations": len(shacl_report.get("violations") or []),
    }


def _print_report(report: dict) -> None:
    print(f"Dataset:          {report['dataset']}")
    print(f"Source:           {report['source_filename']}")
    print(
        f"Blocks / pages:   {report['blocks']} / {report['pages_loaded']}"
    )
    print(
        f"Nodes / entities: {report['nodes']} / {report['entities']}"
    )
    print(f"Triples:          {report['triples']}")
    counts = report["class_counts"]
    print("Classes:")
    for name in _REPORT_CLASSES:
        if counts.get(name):
            print(f"  {name:<18} {counts[name]}")
    others = sorted(set(counts) - set(_REPORT_CLASSES))
    for name in others:
        print(f"  {name:<18} {counts[name]}")
    mapping = (report["stage_counts"] or {}).get("mapping") or {}
    if mapping:
        print(
            "Mapping counters: "
            f"input={mapping.get('input')} output={mapping.get('output')} "
            f"extracted={mapping.get('extracted')} "
            f"deduplicated={mapping.get('deduplicated')} "
            f"skipped={mapping.get('skipped')}"
        )
        reasons = mapping.get("skip_reasons") or {}
        for reason, count in sorted(reasons.items()):
            print(f"  skip {reason}: {count}")
    if report["shacl_conforms"] is not None:
        print(
            "SHACL:            "
            f"{'PASS' if report['shacl_conforms'] else 'FAIL'} "
            f"({report['shacl_violations']} violation(s))"
        )


def run(args: argparse.Namespace) -> int:
    run_shacl = not args.no_shacl

    if args.all:
        targets = [
            d
            for d in sorted(args.datasets_root.iterdir())
            if d.is_dir()
            and (d / "dataset.json").is_file()
            and not is_artifact_dir_name(d.name)
        ] if args.datasets_root.is_dir() else []
        if not targets:
            print(
                f"[FAIL] Không có Dataset nào trong {args.datasets_root}.",
                file=sys.stderr,
            )
            return 4
    else:
        if not args.dataset:
            print(
                "[FAIL] Phải cung cấp Dataset hoặc dùng --all.",
                file=sys.stderr,
            )
            return 2
        resolved = _resolve_dataset_dir(args.dataset, args.datasets_root)
        if resolved is None:
            print(
                f"[FAIL] Không tìm thấy Dataset: {args.dataset!r}",
                file=sys.stderr,
            )
            return 4
        targets = [resolved]

    reports: list[dict] = []
    rc = 0
    for d in targets:
        try:
            report = _map_one(d, run_shacl=run_shacl)
        except Exception as exc:  # noqa: BLE001
            print(f"[FAIL] {d.name}: {type(exc).__name__}: {exc}",
                  file=sys.stderr)
            rc = 1
            continue
        reports.append(report)
        _print_report(report)
        if report["shacl_conforms"] is False:
            rc = 1
        print("")

    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(reports, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"json_report={args.json_out}")

    return rc
