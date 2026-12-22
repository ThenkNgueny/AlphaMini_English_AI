"""Small verified textbook lexicon used only as a Whisper decoder bias."""
from __future__ import annotations

import json
import re

_HEADWORD = re.compile(r"[a-z]+(?:[ '-][a-z]+){0,3}")


def scoped_asr_hotwords(scope: dict) -> str:
    grade, unit = scope.get("grade_scope"), scope.get("unit_scope")
    if (type(grade) is not int or not 1 <= grade <= 12
            or type(unit) is not int or not 1 <= unit <= 30
            or scope.get("all_grades") or scope.get("library_source")):
        return ""
    from src.rag.kb_adapter import KBDataReader
    from src.question_answering.unit_lexical_facets_v1 import unit_wordlist_terms
    reader = KBDataReader()
    seen = {}
    for volume in (1, 2):
        try:
            source = reader.registered_source(grade, volume)
            path = reader.profiles_root / source.source_sha256 / f"unit-{unit:02d}.json"
            profile = json.loads(path.read_text(encoding="utf-8"))
            identity = (profile["grade"], profile["volume"], profile["unit"], profile["source_graph"])
            if identity != (grade, volume, unit, "urn:alphamini:kb-v3:source:" + source.source_sha256):
                continue
            rows = unit_wordlist_terms(profile, root=reader.datasets_root, maximum=32)
            for row in rows:
                word = str(row.get("word") or "").strip().lower()
                if len(word) <= 35 and _HEADWORD.fullmatch(word):
                    seen.setdefault(word, None)
        except (OSError, TypeError, ValueError, KeyError):
            continue
    result = []
    for word in seen:
        if len(", ".join((*result, word))) > 240:
            break
        result.append(word)
    return ", ".join(result)
