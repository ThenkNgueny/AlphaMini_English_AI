"""OCR-tolerant recognition of *structural* labels.

Why this module exists
----------------------
The heading detector matched structural labels with **exact** regular
expressions (``RE_LESSON``, ``RE_UNIT``, ``RE_TRACK`` …).  A real OCR
run corrupts them:

    "Lesson 1"   →  "Lcsson1"   /  "Lasson 3"  /  "Le s son 2"
    "Track"      →  "Trock"     /  "rack"

A corrupted label is not a heading any more, so the Lesson that owns
the Track and the Activity never exists: the Track becomes an orphan
and is dropped, and the content of the page is lost.  On the Grade-1
volume this happened on 18 pages.

The rule
--------
A structural label is recognised when **both** hold:

1. the text is within a small **edit distance** of a structural keyword
   (the OCR only mangled a couple of characters), and
2. the text carries **corroborating evidence** that it really is a
   structural label and not a vocabulary entry:

   * a Unit / Lesson banner always prints its **number** — the number
     is what the ontology stores (``ex:unitNumber``), so a corrupted
     banner without a number cannot be a banner;
   * a Track is printed **next to the activity it belongs to** (a song
     always comes with its "Listen and chant" / "Let's sing!" label),
     so a Track is accepted when it shares a visual row with a
     recognised activity label.

The vocabulary of the series is *not* hard-coded: the keywords are
the structural vocabulary of the ontology (Unit, Lesson, Track, Review,
Fun time, Self-check, Story, Project, Wordlist, Glossary), and a
corrupted word of the word list ("truck") is rejected because it
carries no number and stands next to no activity label.

Nothing here depends on a book, a grade, a volume or a page number.
"""
from __future__ import annotations

__version__ = "1.0.0"

import re
import unicodedata
from dataclasses import dataclass

#: The structural vocabulary of the ontology.  Every entry maps the
#: *canonical* label onto the keyword the OCR may have corrupted.
STRUCTURE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "unit": ("unit",),
    "lesson": ("lesson",),
    "track": ("track",),
    "review": ("review",),
    "fun_time": ("funtime",),
    "self_check": ("selfcheck",),
    "story": ("story",),
    "project": ("project",),
    "wordlist": ("wordlist",),
    "glossary": ("glossary",),
}

#: The maximum edit distance tolerated per keyword, derived from the
#: length of the keyword: a short word may not be mangled much, a long
#: one may lose a couple of characters ("LCSS0n" -> "lesson").
_MAX_DISTANCE = {"unit": 1, "lesson": 2, "track": 1, "review": 1,
                  "fun_time": 2, "self_check": 2, "story": 1,
                  "project": 1, "wordlist": 2, "glossary": 2}

#: A structural label is short: a sentence is never a banner.
_MAX_LABEL_LENGTH = 24


@dataclass(frozen=True)
class StructureLabel:
    """A recognised structural label."""

    #: The canonical classification (``"unit"``, ``"lesson"``, …).
    classification: str
    #: The number the label carries (``None`` when it carries none).
    number: int | None
    #: True when the text was not matched exactly (the OCR mangled it).
    ocr_corrected: bool


def fold(text: str) -> str:
    """Fold a text to the alphabet the matcher compares on.

    Diacritics are removed, the case is lowered and every character
    that is neither a letter nor a digit is dropped — so "Le s son 2"
    and "Lasson 3" both become ``"lesson3"`` / ``"lasson3"``.
    """
    decomposed = unicodedata.normalize("NFKD", (text or "").lower())
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return "".join(ch for ch in stripped if ch.isalnum())


def edit_distance(left: str, right: str) -> int:
    """Levenshtein distance between two short strings."""
    if left == right:
        return 0
    if not left:
        return len(right)
    if not right:
        return len(left)
    previous = list(range(len(right) + 1))
    for i, a in enumerate(left, start=1):
        current = [i]
        for j, b in enumerate(right, start=1):
            current.append(min(
                previous[j] + 1,
                current[j - 1] + 1,
                previous[j - 1] + (0 if a == b else 1),
            ))
        previous = current
    return previous[-1]


def _keyword_distance(folded: str, keyword: str) -> int:
    """Distance between the folded label and a keyword, ignoring digits.

    The digits carry the *number* of the label, not its identity, so
    they are removed before the comparison: "lcsson1" is compared as
    "lcsson" and not as "lcsson1".
    """
    without_digits = re.sub(r"\d", "", folded)
    if not without_digits:
        return 99
    return edit_distance(without_digits, keyword)


def match_structure_label(text: str) -> StructureLabel | None:
    """Return the structural label a (possibly corrupted) text carries.

    ``None`` when the text is not a structural label at all.  The
    number is read from the text, so "Lcsson1" yields the Lesson 1.
    """
    raw = (text or "").strip()
    if not raw or len(raw) > _MAX_LABEL_LENGTH:
        return None
    folded = fold(raw)
    if not folded:
        return None
    # The number the label carries (the last number in the text).
    numbers = re.findall(r"\d{1,3}", raw)
    number = int(numbers[-1]) if numbers else None

    best: tuple[int, str] | None = None
    for classification, keywords in STRUCTURE_KEYWORDS.items():
        limit = _MAX_DISTANCE.get(classification, 1)
        for keyword in keywords:
            distance = _keyword_distance(folded, keyword)
            if distance > limit:
                continue
            if best is None or distance < best[0]:
                best = (distance, classification)
    if best is None:
        return None
    classification = best[1]
    # A Unit / Lesson banner always prints its number.  Without one the
    # text is not a banner — it is a vocabulary entry that happens to
    # be one character away from a keyword ("lemon" vs "lesson").
    if classification in ("unit", "lesson") and number is None:
        return None
    # A Review / Fun time / Self-check always prints its number too,
    # except when the source does not have one ("Review" on its own).
    return StructureLabel(
        classification=classification,
        number=number,
        ocr_corrected=True,
    )


def requires_companion(classification: str) -> bool:
    """True when the label needs a companion to be believed.

    A Track is printed next to the activity it belongs to, so the word
    alone is not enough: "truck" is one character away from "track"
    and is a perfectly ordinary vocabulary entry.
    """
    return classification == "track"


__all__ = [
    "STRUCTURE_KEYWORDS",
    "StructureLabel",
    "edit_distance",
    "fold",
    "match_structure_label",
    "requires_companion",
]
