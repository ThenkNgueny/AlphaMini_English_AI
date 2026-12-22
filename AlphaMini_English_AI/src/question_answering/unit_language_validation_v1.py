"""Conservative QA gate for optional local-model lexical translations.

The model may only *annotate* verified source items, not change their identity.
Unverifiable IPA is withheld pending checked PDF/dictionary evidence.
"""
from __future__ import annotations
import re
import unicodedata
from difflib import SequenceMatcher
import json
from pathlib import Path


def fold_vi(text: str) -> str:
    stripped = unicodedata.normalize("NFD", text.casefold())
    return re.sub(r"\s+", " ", "".join(
        "d" if c == "đ" else c
        for c in stripped if unicodedata.category(c) != "Mn"
    )).strip()


def accepted_word_meaning(raw_wordlist_vi: str | None,
                          suggested_vi: str | None) -> str | None:
    """Require literal equivalence to SAME Wordlist's OCR gloss.

    Allows restoring Vietnamese accents, not changing the meaning (e.g. source
    'trao doi' must NOT become 'thay doi').
    """
    source = fold_vi(raw_wordlist_vi or "")
    proposal = (suggested_vi or "").strip()
    if (not source or not proposal or len(proposal) > 70
            or not re.fullmatch(r"[\wÀ-ỹ ,;()/-]+", proposal, re.U)):
        return None
    folded = fold_vi(proposal).strip(" .,;")
    raw = source.strip(" .,;")
    if folded == raw:
        return proposal
    # A model may repair a small number of OCR-dropped letters in Vietnamese,
    # but it cannot replace the meaning with a semantically different phrase.
    # Compare unaccented strings, matching their original word order.
    if (len(raw) >= 6 and abs(len(folded) - len(raw)) <= 2
            and raw[0] == folded[0]
            and SequenceMatcher(None, raw, folded).ratio() >= 0.88):
        return proposal
    return None


def accepted_ai_word_meaning(english: str, proposed_vi: str | None) -> str | None:
    """Unverified AI hint, never published as a verified textbook gloss."""
    value = str(proposed_vi or "").strip()
    if (not 2 <= len(value) <= 65
            or not re.fullmatch(r"[A-Za-zÀ-ỹđĐ ,;()/-]+", value)
            or not re.search(r"[À-ỹđĐ]", value)
            or fold_vi(value) == fold_vi(english)
            or any(term in value.casefold() for term in
                   ("json", "no_think", "không biết", "tôi không", "tiếng anh"))):
        return None
    return value


# General English-language calendar semantics for ALL books and Units.
# This is a linguistic constraint (not a Unit/grade-specific answer table).
# Models must not turn Sunday into Saturday, etc., even if no Wordlist row is
# available for the named weekday in the source textbook.
_WEEKDAY_GLOSSES = {
    "monday": "thứ hai", "tuesday": "thứ ba",
    "wednesday": "thứ tư", "thursday": "thứ năm",
    "friday": "thứ sáu", "saturday": "thứ bảy",
    "sunday": "chủ nhật",
}


# Source-owned bilingual terms, not a per-sentence phrase whitelist.
# Only independently checked/approved Wordlist entries may guard meaning.
def protected_translation_terms(
    english: str, book_lexicon: dict[str, dict] | None = None,
) -> dict[str, str]:
    sentence = str(english or "").casefold()
    protected = {}
    for word, row in (book_lexicon or {}).items():
        if not isinstance(row, dict) or row.get("status") not in (
            "pdf_image_checked", "INDEPENDENT_HUMAN_PDF_APPROVED",
            "APPROVED_INDEPENDENT_PDF_CHECK",
        ):
            continue
        meaning = str(row.get("meaning_vi") or "").strip()
        term = str(word).casefold().strip()
        if (term and meaning and len(term) <= 70
                and re.search(r"(?<![a-z])" + re.escape(term) + r"(?![a-z])", sentence)):
            protected[term] = meaning
    return protected


def accepted_sentence_translation(
    english: str, proposed_vi: str | None,
    *, book_lexicon: dict[str, dict] | None = None,
) -> str | None:
    """Fail closed when observable core meaning is contradicted/omitted."""
    value = str(proposed_vi or "").strip()
    if not 6 <= len(value) <= 240 or not re.search(r"[À-ỹđĐ]", value):
        return None
    folded = fold_vi(value)
    en = english.casefold()
    source_days = {
        name for name in _WEEKDAY_GLOSSES
        if re.search(r"(?<![a-z])" + re.escape(name) + r"s?(?![a-z])", en)
    }
    for name in source_days:
        if fold_vi(_WEEKDAY_GLOSSES[name]) not in folded:
            return None
    for name, term in (_WEEKDAY_GLOSSES.items() if source_days else ()):
        if name not in source_days and re.search(
                r"(?<![a-z])" + re.escape(fold_vi(term)) + r"(?![a-z])", folded):
            return None
    # Prevent the observed Qwen3:0.6b error of translating "Saturdays"
    # into Friday. The expected Vietnamese weekday is NOT a hardcoded
    # per-Unit map: it is read from the same physical book Wordlist.
    for source_word, wordlist in (book_lexicon or {}).items():
        canonical = str(source_word).casefold()
        expected = str(wordlist.get("meaning_vi") or "")
        meaning = fold_vi(expected)
        if (not meaning.startswith(("thu ", "chu nhat"))
                or not re.search(r"(?<![a-z])"+re.escape(canonical)+r"(?![a-z])", en)):
            continue
        if meaning not in folded:
            return None
    # Generic source-bound lexical consistency. Unreviewed OCR may not impose
    # mandatory Vietnamese wording; other sentence candidates are checked by
    # the independent blind reverse-translation gate at display time.
    for term in protected_translation_terms(english, book_lexicon).values():
        if fold_vi(term) not in folded:
            return None
    return value


def checked_unit_translations(profile: dict, *,
                              path: Path = Path("data/reviewed/unit_example_translation_checks_v1.json")) -> dict[str, str]:
    """Allow translations only for same-SHA, same-Block, unchanged source EN."""
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf8"))
    except (OSError, ValueError):
        return {}
    sha = str(profile.get("source_graph") or "").rsplit(":", 1)[-1]
    evidence = {
        (str(e.get("block") or ""), int(e.get("page") or 0), str(ex["text"]))
        for ex in profile.get("language_examples") or []
        for e in ex.get("evidence") or []
        if e.get("graph") == profile.get("source_graph")
    }
    result = {}
    for item in payload.get("items", []):
        key = (item.get("block_id"), int(item.get("page") or 0), item.get("raw_english"))
        if (item.get("source_sha256") == sha and key in evidence
                and 5 <= len(str(item.get("translation_vi") or "")) <= 240):
            result[key[2]] = str(item["translation_vi"])
    return result
