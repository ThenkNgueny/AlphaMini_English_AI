"""Conservative Vietnamese spoken-number normalization for ASR education slots.

This module only converts numbers audibly present in a transcript.
It never guesses missing numeric targets and never modifies ordinary prose.
"""
from __future__ import annotations

import re
import unicodedata

_ONES = {
    "khong": 0, "mot": 1, "hai": 2, "ba": 3, "bon": 4,
    "nam": 5, "sau": 6, "bay": 7, "tam": 8, "chin": 9,
}
_VARIANTS = {"tu": 4, "mot": 1, "lam": 5, "bay": 7}
_ENGLISH = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4,
    "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19,
    "twenty": 20,
}
_SLOT = re.compile(
    r"(?<!\w)(?P<slot>lớp|khối|unit|lesson|trang|page|tập|bài\s+tập|"
    r"câu|bài|số)\b(?P<modifier>\s+(?:số|thứ))?\s*[:#]?\s+",
    re.IGNORECASE,
)
_SLOT_UNACCENTED_SCOPE = re.compile(
    _SLOT.pattern.replace('lớp|khối|unit', 'lớp|lop|khối|khoi|unit').replace('tập|bài', 'tập|tap|bài', 1),
    re.IGNORECASE,
)
_TOKEN = re.compile(r"[^\W_]+", re.UNICODE)


def _fold(word: str) -> str:
    word = unicodedata.normalize("NFD", str(word).lower()).replace("đ", "d")
    return "".join(ch for ch in word if unicodedata.category(ch) != "Mn")


def _parse_small(words: list[str]) -> int | None:
    """Parse a complete Vietnamese cardinal sequence with no inferred syllables."""
    if not words:
        return None
    if len(words) == 1 and words[0] != "muoi":
        return _ONES.get(words[0])
    if words[0] == "muoi":
        if len(words) == 1:
            return 10
        if len(words) == 2 and words[1] in {**_ONES, **_VARIANTS}:
            return 10 + {**_ONES, **_VARIANTS}[words[1]]
        return None
    if len(words) >= 2 and words[0] in _ONES and 2 <= _ONES[words[0]] <= 9 and words[1] == "muoi":
        base = _ONES[words[0]] * 10
        if len(words) == 2:
            return base
        if len(words) == 3 and words[2] in {**_ONES, **_VARIANTS}:
            return base + {**_ONES, **_VARIANTS}[words[2]]
        return None
    if len(words) >= 2 and words[0] in _ONES and words[1] == "tram":
        base = _ONES[words[0]] * 100
        if len(words) == 2:
            return base
        rest = words[2:]
        if rest and rest[0] in {"linh", "le"}:
            if len(rest) == 2 and rest[1] in _ONES and _ONES[rest[1]] > 0:
                return base + _ONES[rest[1]]
            return None
        small = _parse_small(rest)
        return base + small if small is not None and small >= 10 else None
    return None


def _number_value(words: list[str], english: bool) -> int | None:
    if len(words) == 1 and words[0].isdigit():
        return int(words[0])
    if english and len(words) == 1 and words[0] in _ENGLISH:
        return _ENGLISH[words[0]]
    return _parse_small(words)


def _consume(text: str, pos: int, english: bool) -> tuple[int, int] | None:
    words: list[str] = []
    end_positions: list[int] = []
    cursor = pos
    for _ in range(7):
        m = _TOKEN.match(text, cursor)
        if not m:
            break
        words.append(_fold(m.group()))
        end_positions.append(m.end())
        gap = re.match(r"\s+", text[m.end():])
        if not gap:
            break
        cursor = m.end() + gap.end()
    # Longest *valid* phrase wins: "hai mươi lăm" -> 25, not 2.
    for length in range(len(words), 0, -1):
        value = _number_value(words[:length], english)
        if value is not None and 0 <= value <= 9999:
            return value, end_positions[length - 1]
    return None


def has_incomplete_number_reference(text: str) -> bool:
    """Require correction if a concrete textbook numeric label has no number."""
    return bool(re.search(
        r"(?i)(?<!\w)(?:unit|lesson|lớp|khối|trang|page)\b"
        r"(?:\s+(?:số|thứ))?"
        r"(?=\s+(?:unit|lesson|lớp|khối|trang|page)\b|\s*[.!?,;]?$)",
        str(text or ""),
    ))


def normalize_education_numbers(
    transcript: str, *, allow_unaccented_scope: bool = False
) -> tuple[str, list[dict]]:
    """Return (normalized text, auditable conversions); never invent a digit."""
    raw = str(transcript or "")
    if not raw:
        return raw, []
    changes = []
    replacements = []
    consumed_until = 0
    # Only accept unaccented grade/volume labels alongside an explicit Unit/lesson.
    matcher = (_SLOT_UNACCENTED_SCOPE if allow_unaccented_scope
               and re.search(r'(?i)\b(?:unit|lesson)\b', raw) else _SLOT)
    for match in matcher.finditer(raw):
        if match.start() < consumed_until:
            continue
        slot = match.group("slot")
        parsed = _consume(raw, match.end(), _fold(slot) in {"unit", "lesson", "page"})
        if parsed is None:
            continue
        number, end = parsed
        if end <= match.end():
            continue
        original = raw[match.end():end]
        if original.isdigit():
            continue
        replacements.append((match.end(), end, str(number)))
        changes.append({"slot": slot, "heard": original, "value": number})
        consumed_until = end
    for start, end, replacement in reversed(replacements):
        raw = raw[:start] + replacement + raw[end:]
    return raw, changes
