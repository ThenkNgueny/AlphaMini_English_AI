#!/usr/bin/env python
"""Count the ``ex:VocabularyItem`` the pipeline publishes, per Dataset.

Runs the **real** pipeline (``src.kb.pipeline.run_pipeline``) in dry-run
mode on every Dataset of the corpus and reports, per Dataset:

* how many ``ex:VocabularyItem`` the graph holds;
* how many of them carry a Vietnamese translation;
* how many carry a phonetic transcription;
* the labels of the items, so a change can be inspected.

Read-only: nothing is published, the production graphs are untouched.

Usage::

    .venv/Scripts/python.exe tools/count_published_vocabulary.py
"""
from __future__ import annotations

import collections
import contextlib
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rdflib import RDF, URIRef  # noqa: E402

from src.kb.dataset_loader import load_dataset  # noqa: E402
from src.kb.pipeline import run_pipeline  # noqa: E402

EX = "https://alphamini.edu.vn/ontology#"


def main() -> int:
    out_lines: list[str] = []
    total_items = 0
    total_translated = 0
    total_phonetic = 0
    all_labels: list[str] = []
    for directory in sorted((ROOT / "data" / "datasets").iterdir()):
        if not (directory / "dataset.json").is_file():
            continue
        dataset_json, blocks, _report = load_dataset(directory)
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf), contextlib.redirect_stdout(buf):
            result = run_pipeline(
                blocks,
                pdf_filename=dataset_json.get("source_filename"),
                total_pages=int(dataset_json.get("total_pages") or 0) or None,
            )
        graph = result["graph"]
        labels: list[str] = []
        translated = 0
        phonetic = 0
        for instance, cls in graph.subject_objects(RDF.type):
            if str(cls) != EX + "VocabularyItem":
                continue
            values = [
                str(o) for o in graph.objects(instance, URIRef(EX + "labelEn"))
            ]
            if values:
                labels.append(values[0])
            if list(graph.objects(instance, URIRef(EX + "translationVi"))):
                translated += 1
            if list(graph.objects(instance, URIRef(EX + "phonetic"))):
                phonetic += 1
        labels.sort()
        all_labels.extend(labels)
        total_items += len(labels)
        total_translated += translated
        total_phonetic += phonetic
        out_lines.append(
            f"  {directory.name}: items={len(labels)} translated={translated} "
            f"phonetic={phonetic}"
        )
        out_lines.append(f"      labels: {labels[:80]}")
    print("=== ex:VocabularyItem published per Dataset ===")
    for line in out_lines:
        print(line)
    print()
    print(f"TOTAL VocabularyItem : {total_items}")
    print(f"  with translationVi  : {total_translated}")
    print(f"  with phonetic       : {total_phonetic}")
    # A machine-readable dump for a diff against another run.
    dump = ROOT / "data" / "reports" / "published_vocabulary.json"
    dump.parent.mkdir(parents=True, exist_ok=True)
    dump.write_text(
        json.dumps(
            {"labels": sorted(all_labels), "total": total_items},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"labels dumped to      : {dump}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
