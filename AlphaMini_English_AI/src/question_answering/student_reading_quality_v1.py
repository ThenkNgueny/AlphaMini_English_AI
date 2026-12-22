"""Conservative, read-only quality gate for textbook reading excerpts.

Only complete, legible English sentences from source-linked SourceBlocks are
shown to learners. Joined OCR tokens are a reason to omit a sentence, NEVER a
reason to guess the original text. No changes to source PDF, RDF or Dataset.
"""
from __future__ import annotations

import re

_TOKEN = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)?")
_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")

# High-frequency English words, not Unit content or answer templates.
_COMMON = set("""
a an the of to in on at by for from with and or but if then that this those these
we our they them their he she his her it its you your i my me is are was were be
have has had do does can will would not no yes as than into about one two three
four five six seven eight nine ten hour day week good happy mum garden big small old new some many most more all
any each every everyone someone thing things people children child group groups
school learn learns learning teach teaches wait waits grow grows make making take
taking like likes love loves enjoy enjoys hate hates also about outdoor indoors
different hobbies hobby divide doing collecting collected flowers fruits vegetables
morning afternoon evening today tomorrow yesterday before after other always often
sometimes never very much little great good better when where what who which how
these those there here their this that our your itself herself himself themselves
for with and the a into inside outside at one water plants plant about
""".split())
# Genuine closed compounds must not be split as alleged OCR errors.
_COMPOUNDS = set("""
another together somewhere someone everybody everyone something anything nothing
everything homework notebook classroom basketball football afternoon newspaper
outdoor outdoors inside outside important
""".split())


def _joined_token(token: str, known: set[str]) -> bool:
    text = token.casefold()
    if len(text) < 5 or text in _COMPOUNDS:
        return False
    # At least one part must be a high-frequency word; this avoids calling
    # every unfamiliar proper noun or legitimate derived word an OCR error.
    for i in range(2, len(text)):
        left, right = text[:i], text[i:]
        if len(right) < 2 and not (right in {"a", "i"} and len(left) >= 3):
            continue
        if left in known and right in known and (
            left in _COMMON or right in _COMMON
        ):
            return True
        if (left in _COMMON and len(right) >= 6 and
                any(right[:j] in known and right[j:] in known
                    for j in range(2, len(right) - 2))):
            return True
    return False


def legible_source_sentences(text: str, title: str = "") -> list[str]:
    """Return only safely readable complete sentences (no OCR repair guesses)."""
    cleaned = re.sub(r"\s+", " ", str(text or "")).strip()
    # Restore only provable punctuation boundaries, never missing letters.
    cleaned = re.sub(r"(?<=[.!?])(?=[A-Z])", " ", cleaned)
    cleaned = re.sub(r"(?<=[,;])(?=[A-Za-z])", " ", cleaned)
    known = _COMMON | {w.casefold() for w in _TOKEN.findall(title)}
    # Trust isolated source tokens as possible dictionary members, but not as
    # evidence that a concatenation is itself a correctly spelled word.
    known.update(w.casefold() for w in _TOKEN.findall(cleaned))
    output: list[str] = []
    for sentence in _END.split(cleaned):
        sentence = sentence.strip()
        words = _TOKEN.findall(sentence)
        if not (5 <= len(words) <= 50) or len(sentence) > 340:
            continue
        if (sentence[-1:] not in ".!?" or not sentence[0].isupper() or
                re.search(r"[{}<>\[\]|[_\d]{2,}", sentence)):
            continue
        if any(_joined_token(word, known) for word in words):
            continue
        # A visually mangled row may lack punctuation or include exercise UI.
        if re.match(r"(?i)^(read|match|complete|choose|fill|answer)\b", sentence):
            continue
        if sentence not in output:
            output.append(sentence)
    return output
