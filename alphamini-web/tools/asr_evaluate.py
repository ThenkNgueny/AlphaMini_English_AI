#!/usr/bin/env python3
"""Evaluate AlphaMini speech recognition with labelled transcripts, offline.

Input JSONL rows:
  {"reference": "What color is it?", "prediction": "what colour is it", "language": "en"}
  {"reference": "Màu đỏ", "prediction": "màu đó", "language": "vi"}

Each row corresponds to an actual recorded speech utterance, compared with the
ASR result from that *same* recording. Never compare separate recordings.
No audio or individual transcript is copied to the output.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import sys
import unicodedata


def normalize(text: str) -> str:
    value = unicodedata.normalize("NFKC", str(text or "")).casefold()
    return " ".join("".join(
        c if c.isalnum() or c.isspace() else " " for c in value
    ).split())


def edit_distance(a: list[str], b: list[str]) -> int:
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        curr = [i]
        for j, y in enumerate(b, 1):
            curr.append(min(curr[-1] + 1, prev[j] + 1, prev[j - 1] + int(x != y)))
        prev = curr
    return prev[-1]


def summary(rows: list[dict]) -> dict:
    count = word_errors = word_total = char_errors = char_total = exact = misses = 0
    for row in rows:
        ref = normalize(row["reference"])
        hyp = normalize(row["prediction"])
        if not ref:
            continue
        count += 1
        ref_words, hyp_words = ref.split(), hyp.split()
        word_errors += edit_distance(ref_words, hyp_words)
        word_total += len(ref_words)
        char_errors += edit_distance(list(ref.replace(" ", "")), list(hyp.replace(" ", "")))
        char_total += len(ref.replace(" ", ""))
        exact += int(ref == hyp)
        misses += int(not hyp)
    return {
        "utterances": count,
        "word_error_rate": round(word_errors / word_total, 4) if word_total else None,
        "character_error_rate": round(char_errors / char_total, 4) if char_total else None,
        "sentence_accuracy": round(exact / count, 4) if count else None,
        "empty_prediction_rate": round(misses / count, 4) if count else None,
        "word_errors": word_errors,
        "reference_words": word_total,
        "character_errors": char_errors,
        "reference_characters": char_total,
    }


def evaluate(path: Path) -> dict:
    rows = []
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid JSON on line {number}: {exc.msg}") from exc
        if not isinstance(row, dict):
            raise ValueError(f"line {number} must be an object")
        if not isinstance(row.get("reference"), str) or not isinstance(row.get("prediction"), str):
            raise ValueError(f"line {number} requires string reference and prediction")
        if not normalize(row["reference"]):
            raise ValueError(f"line {number}: reference cannot be empty")
        language = str(row.get("language") or "unknown").strip().lower()
        if language not in {"en", "vi", "mixed", "unknown"}:
            raise ValueError(f"line {number}: language must be en, vi, mixed or unknown")
        rows.append({**row, "language": language})
    by_language = defaultdict(list)
    for row in rows:
        by_language[row["language"]].append(row)
    return {
        "input_rows": len(rows),
        "all": summary(rows),
        "languages": {lang: summary(items) for lang, items in sorted(by_language.items())},
        "note": "Metrics are descriptive only; use the same labelled audio clips for before/after.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path, help="JSONL with reference, prediction, language")
    parser.add_argument("--output", type=Path, help="Optional JSON summary file")
    args = parser.parse_args()
    try:
        results = evaluate(args.dataset)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    text = json.dumps(results, ensure_ascii=False, indent=2)
    print(text)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
