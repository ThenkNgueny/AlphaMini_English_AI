#!/usr/bin/env python
"""PHASE 31 — đo bằng chứng thật cho M03.4 (coreference) và M05.2 (relation).

Không giả định: mọi con số đếm từ dữ liệu trên đĩa.

M05.2 : đếm triple ``ex:exampleSentence`` trong union của 5 graph — bằng
        chứng rằng quan hệ "vocabulary → example" thực sự được publish.
M03.4 : chạy resolver trên block/dialogue THẬT của corpus, đếm bao nhiêu
        bản ghi có đại từ và bao nhiêu được giải quyết (có căn cứ).

Usage:
    .venv/Scripts/python.exe tools/phase31_m03_m05_audit.py
"""
from __future__ import annotations

import contextlib
import io
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from rdflib import Graph, URIRef  # noqa: E402

from src.kb.dataset_loader import load_dataset  # noqa: E402
from src.kb.pipeline import run_pipeline  # noqa: E402
from src.mapping.coreference import resolve_coreference_in_block  # noqa: E402
from src.mapping.coreference import resolve_coreference_in_dialogue  # noqa: E402

EX = "https://alphamini.edu.vn/ontology#"


def main() -> int:
    datasets_root = ROOT / "data" / "datasets"
    union: set[tuple] = set()
    example_sentences: set[tuple] = set()
    vocab_entities: set[str] = set()

    # --- M05.2: quan hệ được publish thật không? ----------------------
    for directory in sorted(datasets_root.iterdir()):
        if not (directory / "dataset.json").is_file():
            continue
        meta, blocks, _ = load_dataset(directory)
        buffer = io.StringIO()
        with contextlib.redirect_stderr(buffer), contextlib.redirect_stdout(buffer):
            result = run_pipeline(
                blocks,
                pdf_filename=meta.get("source_filename"),
                total_pages=int(meta.get("total_pages") or 0) or None,
            )
        for triple in result["graph"]:
            union.add(triple)
            if str(triple[1]) == EX + "exampleSentence":
                example_sentences.add(triple)
            if str(triple[1]) == EX + "labelEn":
                vocab_entities.add(str(triple[0]))

    print("=== M05.2 — relation extraction (vocabulary -> example) ===")
    print(f"triple ex:exampleSentence (union) : {len(example_sentences)}")
    print(f"subject vocabulary co labelEn     : {len(vocab_entities)}")
    subjects = {str(t[0]) for t in example_sentences}
    print(f"subject co exampleSentence        : {len(subjects)}")

    # --- M03.4: coreference trên bản ghi thật -------------------------
    print()
    print("=== M03.4 — coreference (rule-based, phạm vi hẹp) ===")
    blocks_total = 0
    blocks_with_pronoun = 0
    blocks_resolved = 0
    dialogues_total = 0
    dialogues_with_pronoun = 0
    dialogues_resolved = 0
    samples: list[str] = []

    for directory in sorted(datasets_root.iterdir()):
        if not (directory / "dataset.json").is_file():
            continue
        meta, blocks, _ = load_dataset(directory)

        # The Dataset stores each dialogue turn as its own block; the
        # turns of one conversation share the ``parent_block_id``.
        turns_by_parent: dict[str, list[str]] = defaultdict(list)
        for block in blocks:
            if str(block.get("content_type") or "") != "dialogue":
                continue
            parent = str(
                block.get("parent_block_id") or block.get("assembled_block_id") or ""
            )
            turns_by_parent[parent].append(str(block.get("text") or ""))

        for turns in turns_by_parent.values():
            dialogues_total += 1
            resolution = resolve_coreference_in_dialogue(list(turns))
            if resolution is None:
                continue
            dialogues_with_pronoun += 1
            if resolution.resolved:
                dialogues_resolved += 1
                if len(samples) < 5:
                    samples.append(
                        f"dialogue: '{resolution.pronoun}' -> "
                        f"'{resolution.antecedent}' ({resolution.evidence})"
                    )

        for block in blocks:
            if str(block.get("content_type") or "") == "dialogue":
                continue
            text = str(block.get("text") or "")
            if not text.strip():
                continue
            blocks_total += 1
            resolution = resolve_coreference_in_block(text)
            if resolution is not None:
                blocks_with_pronoun += 1
                if resolution.resolved:
                    blocks_resolved += 1
                    if len(samples) < 5:
                        samples.append(
                            f"block: '{resolution.pronoun}' -> "
                            f"'{resolution.antecedent}' ({resolution.evidence})"
                        )

    print(f"block co noi dung               : {blocks_total}")
    print(f"block co dai tu                 : {blocks_with_pronoun}")
    print(f"block giai quyet duoc            : {blocks_resolved}")
    print(f"dialogue                        : {dialogues_total}")
    print(f"dialogue co dai tu              : {dialogues_with_pronoun}")
    print(f"dialogue giai quyet duoc        : {dialogues_resolved}")
    print("vi du (ngau nhiien, khong hard-code):")
    for sample in samples:
        print(f"  - {sample}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
