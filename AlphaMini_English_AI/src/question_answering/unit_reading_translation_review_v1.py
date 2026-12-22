"""Optional bilingual explanation of verified reading source sentences.

A translation is displayed only if its exact English sentence is present in
the physically source-linked text and the locally reviewed original PDF image
matches the source-SHA-scoped ledger. Missing translations are omitted; never
pretend that a Vietnamese AI sentence is printed in an English textbook.
"""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import re

from .unit_source_glossary_v2 import ROOT, _cached_verified_pdf

_SHA = re.compile(r"urn:alphamini:kb-v3:source:([0-9a-f]{64})\Z")


def _letters(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value or "").casefold())


def reviewed_sentence_translations(profile: dict, *, page: int,
                                   original: str,
                                   sentences: list[str]) -> list[str]:
    """Return one Vietnamese translation for each aligned sentence or [].

    Fails closed for incomplete/stale image evidence, mismatched book, missing
    review rows, or an English sentence absent from the source blocks.
    """
    match = _SHA.fullmatch(str(profile.get("source_graph") or ""))
    if not match or not sentences or not _letters(original):
        return []
    sha = match.group(1)
    directory = ROOT / "data/reviewed/unit_reading_image_translations" / sha
    try:
        unit = int(profile["unit"])
        grade = int(profile["grade"])
        volume = int(profile["volume"])
        ledger_file = directory / f"unit-{unit:02d}.json"
        doc = json.loads(ledger_file.read_text(encoding="utf8"))
        if not (doc.get("source_sha256") == sha
                and doc.get("grade") == grade
                and doc.get("volume") == volume
                and doc.get("unit") == unit
                and doc.get("pdf_page") == page
                and doc.get("human_gold") is False
                and doc.get("review_method") == "MODEL_VISUAL_TRANSLATION_FROM_ORIGINAL_PDF"):
            return []
        basename = doc.get("evidence_image")
        if not isinstance(basename, str) or Path(basename).name != basename:
            return []
        evidence = directory / basename
        if (not evidence.is_file()
                or sha256(evidence.read_bytes()).hexdigest()
                   != doc.get("evidence_sha256")):
            return []
        pdf = ROOT / "data/canonical" / ("s-" + sha[:32]) / "sources/original.pdf"
        stat = pdf.stat()
        if _cached_verified_pdf(str(pdf), stat.st_size, stat.st_mtime_ns) != sha:
            return []
    except (OSError, ValueError, TypeError, KeyError):
        return []
    by_sentence = {}
    for record in doc.get("items", []):
        if not isinstance(record, dict):
            return []
        english = str(record.get("en") or "").strip()
        vietnamese = str(record.get("vi") or "").strip()
        if (not english or not vietnamese or len(vietnamese) > 350
                or _letters(english) not in _letters(original)):
            return []
        by_sentence[english] = vietnamese
    return [by_sentence.get(sentence, "") for sentence in sentences]
