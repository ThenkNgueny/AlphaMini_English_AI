"""Corpus-wide read-only bilingual response coverage audit for all built Unit profiles.

This script uses the SAME learner-facing renderer as chat, without a language
model. Sources are actual SHA-backed book/unit profiles and Wordlists.
No Gold accuracy is inferred from machine-OCR coverage counts.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
import re

from src.question_answering.unit_understanding_v1 import render_unit_profile_compact

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data/working/unit_profiles_v1"
OUTPUT = ROOT / "data/reports/qa/unit_bilingual_corpus_coverage_v3.json"

WORD_BULLET = re.compile(r"^- \*\*(.*?)\*\*(?:\s+—\s+(.+))?$", re.M)
EXAMPLE_TRANSLATION = re.compile(r"^  - Dịch", re.M)


def collect() -> dict:
    files = sorted(SOURCE.glob("*/unit-*.json"))
    if not files:
        raise RuntimeError("No source-backed Unit profiles found")
    groups: dict[int, dict] = {}
    all_units: list[dict] = []

    for filename in files:
        profile = json.loads(filename.read_text(encoding="utf8"))
        answer, evidence = render_unit_profile_compact(profile, use_model=False)
        grade = int(profile["grade"])
        summary = groups.setdefault(grade, {
            "units": 0, "words": 0, "word_meanings_present": 0,
            "words_missing_meaning": 0, "ocr_unreviewed": 0,
            "examples": 0, "examples_translated": 0,
        })
        word_section = answer.split("**Từ vựng trong Unit:**\n", 1)
        word_section = word_section[1].split("**Mẫu câu trong Unit:**", 1)[0] if len(word_section) == 2 else ""
        words = WORD_BULLET.findall(word_section)
        examples = answer.split("**Mẫu câu trong Unit:**\n", 1)
        example_section = examples[1].split("**Kỹ năng thực hành:**",1)[0] if len(examples)==2 else ""
        example_en = [line for line in example_section.splitlines() if
                      line.startswith("- ") and not line.startswith("- Dịch")]
        translated = len(EXAMPLE_TRANSLATION.findall(example_section))
        count = len(words)
        missing = sum("chưa xác minh được nghĩa" in line for _,line in words)
        ocr = sum("OCR Wordlist, cần kiểm tra" in line for _,line in words)
        present = count - missing
        summary["units"] += 1
        summary["words"] += count
        summary["word_meanings_present"] += present
        summary["words_missing_meaning"] += missing
        summary["ocr_unreviewed"] += ocr
        summary["examples"] += len(example_en)
        summary["examples_translated"] += translated
        all_units.append({
            "grade": grade, "volume": profile["volume"], "unit": profile["unit"],
            "title": profile["title"], "source_graph": profile["source_graph"],
            "word_count": count, "glossed": present, "meaning_missing": missing,
            "unreviewed_ocr": ocr, "examples": len(example_en),
            "translated_examples": translated,
            "has_evidence": bool(evidence)
        })
    total = {
        key: sum(row[key] for row in groups.values())
        for key in ("units", "words", "word_meanings_present",
                    "words_missing_meaning", "ocr_unreviewed",
                    "examples", "examples_translated")
    }
    total["meaning_display_coverage"] = round(
        total["word_meanings_present"] / total["words"], 4) if total["words"] else None
    total["example_translation_coverage"] = round(
        total["examples_translated"] / total["examples"], 4) if total["examples"] else None
    return {
        "schema_version": 3,
        "audited_utc": datetime.now(timezone.utc).isoformat(),
        "source": "source_sha_bounded_unit_profiles_renderer_no_live_model",
        "count_is_not_accuracy": True,
        "no_independent_human_gold": True,
        "translation_quality_human_review": None,
        "source_pdf_dataset_fuseki_writes": False,
        "coverage_by_grade": {str(k): v for k,v in sorted(groups.items())},
        "totals": total,
        "units": all_units,
    }


if __name__ == "__main__":
    result = collect()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n",encoding="utf8")
    print("REPORT", OUTPUT)
    print("TOTALS", json.dumps(result["totals"],ensure_ascii=False))
    for g,row in result["coverage_by_grade"].items():
        print("GRADE",g,json.dumps(row,ensure_ascii=False))
