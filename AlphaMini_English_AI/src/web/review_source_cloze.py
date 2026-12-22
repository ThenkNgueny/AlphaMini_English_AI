"""Source-anchored sentence-cloze review questions, without generated answer keys.

Extract ONLY unit-profile source_verbatim quotes, re-check the exact quote in
the published SHA dataset SourceBlock, and hide one literal English word.
This is a literal-text recall exercise, not a claim about a word's meaning.
All options are source-observed words. OCR is *not* teacher-gold content.
"""
from __future__ import annotations

from collections import Counter
from functools import lru_cache
import json
from pathlib import Path
import random
import re
from typing import Any

from src.data_source import datasets_root
from .review_sources import selected_book

ROOT = Path(__file__).resolve().parents[2]
_WORD = re.compile(r"\b[A-Za-z]+(?:['’][A-Za-z]+)?\b")
_IGNORE = {
    "about", "after", "again", "always", "because", "before", "could",
    "does", "doing", "don't", "every", "first", "from", "going",
    "their", "there", "these", "those", "what", "when", "where",
    "which", "while", "would", "your", "should", "please",
}
_NOISE = re.compile(r"https?://|www\.|\b(?:unit|page|exercise)\s*\d", re.I)


def _signature(profile_dir: Path) -> tuple:
    return tuple(
        (p.name, p.stat().st_mtime_ns, p.stat().st_size)
        for p in sorted(profile_dir.glob("unit-*.json"))
        if p.is_file() and p.stat().st_size < 500000
    )


@lru_cache(maxsize=24)
def _verified_quotes(sha: str, filepath: str, stat_ns: int,
                     stat_size: int, signatures: tuple):
    dataset = json.loads(Path(filepath).read_text(encoding="utf8"))
    if (dataset.get("source_sha256") != sha
            or dataset.get("dataset_id") != "ds-" + sha[:16]):
        return tuple()
    blocks = {
        b["block_id"]: (b, int(page["page_number"]))
        for page in dataset.get("pages", [])
        for b in page.get("blocks", [])
        if b.get("block_id")
    }
    root = ROOT / "data/working/unit_profiles_v1" / sha
    result: dict[tuple[int, str], dict] = {}
    for filename, _, _ in signatures:
        try:
            profile = json.loads((root / filename).read_text(encoding="utf8"))
        except (OSError, ValueError):
            continue
        unit = profile.get("unit")
        graph = "urn:alphamini:kb-v3:source:" + sha
        if (profile.get("source_graph") != graph
                or not isinstance(unit, int)
                or not 1 <= unit <= 30
                or not filename.startswith("unit-" + str(unit).zfill(2))):
            continue
        for example in profile.get("language_examples") or []:
            if example.get("status") != "source_verbatim":
                continue
            original = str(example.get("text") or "").strip()
            evidence = example.get("evidence") or []
            if len(evidence) != 1 or not isinstance(evidence[0], dict):
                continue
            source = evidence[0]
            if source.get("graph") != graph:
                continue
            entry = blocks.get(source.get("block"))
            if not entry:
                continue
            block, page = entry
            if source.get("page") != page:
                continue
            printed = str(block.get("text") or block.get("normalized_text") or "").strip()
            if (float(block.get("confidence") or 0) < .8
                    or not original or original not in printed
                    or len(original) > 230 or not original.endswith((".", "?", "!"))
                    or _NOISE.search(original)):
                continue
            words = list(_WORD.finditer(original))
            if not 5 <= len(words) <= 28:
                continue
            if sum(ch.isalpha() for ch in original) < len(original) * .65:
                continue
            targets = [
                m for m in words
                if 5 <= len(m.group()) <= 13
                and m.group().casefold() not in _IGNORE
                and sum(1 for w in words if w.group().casefold() == m.group().casefold()) == 1
            ]
            if not targets:
                continue
            # Prefer one meaningful content word, deterministically tied to
            # this exact source quote (we later shuffle all questions).
            target = max(targets, key=lambda m: (len(m.group()), -m.start()))
            answer = target.group()
            masked = original[:target.start()] + "_____" + original[target.end():]
            if masked == original:
                continue
            key = (unit, original.casefold())
            result.setdefault(key, {
                "unit": unit,
                "word": masked,
                "answer": answer,
                "prompt": "Theo câu trích nguyên văn trong sách, từ bị khuyết là gì?",
                "kind": "source_cloze",
                "source_page": page,
                "source_block_id": source["block"],
                "source_sha256": sha,
                "policy": "source_verbatim_ocr_not_teacher_gold",
            })
    return tuple(result.values())


def candidates(grade: int, volume: int, subject: str,
               source_id: str) -> list[dict]:
    book = selected_book(subject, grade, volume, source_id)
    sha = book["source_sha256"]
    filename = datasets_root() / book["dataset_id"] / "dataset.json"
    stat = filename.stat()
    root = ROOT / "data/working/unit_profiles_v1" / sha
    if not root.is_dir():
        return []
    return list(_verified_quotes(
        sha, str(filename.resolve()), stat.st_mtime_ns, stat.st_size,
        _signature(root),
    ))


def source_question_bank(grade: int, volume: int, subject: str,
                         source_id: str, unit: int | None,
                         count: int) -> list[dict]:
    all_rows = candidates(grade, volume, subject, source_id)
    pool = [r for r in all_rows if unit is None or r["unit"] == unit]
    # Prefer other literal answer words from the SAME Unit, then the book.
    # Picking arbitrary OCR tokens as distractors can surface concatenated
    # artifacts; the curated source-cloze targets are a safer candidate pool.
    unique_words = {r["answer"].casefold() for r in all_rows}
    if len(pool) < 3 or len(unique_words) < 4:
        return []
    rng = random.SystemRandom()
    rng.shuffle(pool)
    questions = []
    for row in pool:
        correct = row["answer"]
        invalid = {correct.casefold(), "_____"}
        unit_targets = [
            r["answer"].casefold()
            for r in all_rows
            if r["unit"] == row["unit"] and r["answer"].casefold() not in invalid
            and abs(len(r["answer"]) - len(correct)) <= 5
        ]
        candidates_wrong = list(dict.fromkeys(unit_targets))
        if len(candidates_wrong) < 3:
            candidates_wrong = [
                word for word in unique_words
                if word not in invalid and abs(len(word) - len(correct)) <= 5
            ]
        if len(candidates_wrong) < 3:
            candidates_wrong = [w for w in unique_words if w not in invalid]
        if len(candidates_wrong) < 3:
            continue
        others = rng.sample(candidates_wrong, 3)
        options = [correct, *others]
        rng.shuffle(options)
        questions.append({
            "word": row["word"],
            "prompt": row["prompt"], "kind": row["kind"],
            "options": options, "correct": options.index(correct),
            "source_sha256": row["source_sha256"],
            "source_block_id": row["source_block_id"],
            "page": row["source_page"], "unit": row["unit"],
            "policy": row["policy"],
        })
        if len(questions) >= count:
            break
    return questions if len(questions) >= 3 else []
