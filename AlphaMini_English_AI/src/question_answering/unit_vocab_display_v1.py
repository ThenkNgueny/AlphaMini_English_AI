"""Generic student-facing Wordlist presentation without per-Unit dictionaries.

Source rows are already locked to the registered book SHA. Never present
unreviewed OCR phonetics as reliable IPA; salvage independent Vietnamese
Wordlist meaning cells instead of hiding them behind 'unverified' placeholders.
"""
from __future__ import annotations

import re
import unicodedata

_VI_CHARS = re.compile(r"[À-ỹĐđ]")
_BAD_CELL = re.compile(r"(?i)(?:https?://|sourceblock|json|(?:unit|lesson)\s+\d+)")
_RAW_VI = re.compile(r"^[A-Za-zÀ-ỹĐđ\s,;()\-]{2,85}$")
_EN_WORD = re.compile(r"^[a-z][a-z '-]{1,55}$", re.I)
_IPA = re.compile(r"^/[^/\r\n\d]{2,85}/$")


def _fold(text: str) -> str:
    normalized = unicodedata.normalize("NFD", str(text).lower().replace("đ", "d"))
    return "".join(c for c in normalized if unicodedata.category(c) != "Mn")


def extract_source_meaning(item: dict) -> str | None:
    """Display genuine Vietnamese gloss cells even when the OCR lost accents.

    A direct, separate Vietnamese cell can be used as textbook OCR evidence,
    provided it does not contain an English IPA column or extraction markup.
    """
    meaning = str(item.get("meaning_vi") or "").strip()
    if meaning:
        return meaning
    raw = str(item.get("wordlist_meaning_ocr") or "").strip(" ,;.")
    if not raw:
        # Some OCR layouts merge the gloss into the *IPA* cell. Only
        # recover plain words outside a complete slash-delimited IPA span.
        combined = str(item.get("wordlist_ipa_ocr") or "").strip()
        if combined and combined.count('/') >= 2:
            raw = re.sub(r"/[^/]{1,85}/", " ", combined).strip(" ,;.")
        elif combined and '/' not in combined:
            raw = combined.strip(" ,;.")
    word = str(item.get("word") or "").strip()
    if not _RAW_VI.fullmatch(raw) or _BAD_CELL.search(raw):
        return None
    if _fold(raw) == _fold(word):
        return None
    # OCR can mistake an English headword or IPA for a Vietnamese meaning.
    if "/" in raw or "\\" in raw or any(ch.isdigit() for ch in raw):
        return None
    return raw


def valid_ipa(value: str | None) -> str | None:
    """Accept only already checked native Unicode phonetic strings."""
    raw = str(value or "").strip()
    return raw if _IPA.fullmatch(raw) and len(raw) <= 87 else None


def corrupted_headword(word: str, item: dict, all_items: list[dict]) -> bool:
    """Detect a Vietnamese meaning fragment misread as a Wordlist headword.

    Compare against OTHER printed gloss cells of this same source/Unit.
    Do not use a fixed blacklist or a hardcoded mapping of English words.
    """
    text = _fold(word).strip()
    # Short English headwords (van, dog, red, pen) are valid; reject only
    # malformed lexical shape, not arbitrary minimum word length.
    if not _EN_WORD.fullmatch(word) or len(text) < 2:
        return True
    if len(text.split()) < 2:
        return False
    for other in all_items:
        if other is item:
            continue
        gloss = _fold(str(other.get("wordlist_meaning_ocr") or ""))
        if gloss and re.search(r"(?<![a-z])" + re.escape(text) + r"(?![a-z])", gloss):
            # A collision with a multiword Vietnamese meaning is strong
            # negative evidence for the alleged English headword.
            return True
    return False


def format_word(word: str, meaning: str | None, ipa: str | None,
                *, ai_meaning: bool = False, ai_ipa: bool = False) -> str:
    parts = [f"**{word}**"]
    if ipa:
        parts.append(ipa)
    if meaning:
        parts.append(meaning)
    rendered = " — ".join(parts)
    if ai_meaning or ai_ipa:
        rendered += " *(AI hỗ trợ diễn giải)*"
    return "- " + rendered
