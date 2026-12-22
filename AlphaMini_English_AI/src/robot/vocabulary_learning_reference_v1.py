"""Optional, explicitly non-textbook English–Vietnamese teaching reference.

This file is NOT authoritative for what the PDF says. The robot only uses a
reference when the Core has independently proved that the English headword
belongs to the selected book, grade, and volume. Sense and IPA are supplemental,
editorial learning aids and must remain labeled as not teacher-Gold.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import json
import re

_REFERENCE = Path(__file__).with_name("reference") / "vocabulary_learning_reference_v1.json"
_POLICY = "AI_EDITORIAL_REFERENCE_NOT_TEXTBOOK_NOT_TEACHER_APPROVED"
_HEADWORD = re.compile(r"^[a-z][a-z '\-]{0,79}$", re.I)


@lru_cache(maxsize=1)
def _reference_index() -> dict[tuple[int, int, str], dict]:
    payload = json.loads(_REFERENCE.read_text(encoding="utf-8"))
    if (payload.get("schema") != "alphamini.robot_vocabulary_learning_reference.v1"
            or payload.get("policy") != _POLICY):
        raise ValueError("Supplementary vocabulary reference policy mismatch")
    entries = payload.get("entries")
    if not isinstance(entries, list) or payload.get("entry_count") != len(entries):
        raise ValueError("Supplementary vocabulary reference count mismatch")
    index = {}
    for item in entries:
        if not isinstance(item, dict):
            raise ValueError("Invalid vocabulary reference row")
        word = " ".join(str(item.get("word") or "").casefold().split())
        meaning = str(item.get("meaning_vi") or "").strip()
        ipa = str(item.get("ipa_en_us") or "").strip()
        grade, volume = item.get("grade"), item.get("volume")
        key = (grade, volume, word)
        if (type(grade) is not int or not 1 <= grade <= 12
                or volume not in (1, 2)
                or not _HEADWORD.fullmatch(word)
                or not 2 <= len(meaning) <= 100
                or any(ch in meaning for ch in ("/", "\\", "<", ">", "{", "}"))
                or not re.fullmatch(r"/[^/\r\n\d]{2,85}/", ipa)
                or key in index):
            raise ValueError("Invalid or duplicate vocabulary reference")
        index[key] = {"meaning_vi": meaning, "ipa_en_us": ipa}
    return index


def reference_for(word: str, grade: int, volume: int) -> dict:
    """Only exact spelling AND selected grade/volume; never a guessed sense."""
    key = (int(grade), int(volume), " ".join(str(word).casefold().split()))
    return dict(_reference_index().get(key) or {})
