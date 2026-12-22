"""Conservative repair of lexical frames in editable Web ASR previews.

This is not a speech decoder or a lexical fact source. It never changes an
English token, infers missing headwords, consults previous turns, or submits a
question. Ambiguous frames can expose an English-only retry instead.
"""
from __future__ import annotations

import re
import unicodedata

_WORD = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*|\d+", re.UNICODE)
_EN = re.compile(r"[a-z][a-z'-]*(?: [a-z][a-z'-]*){0,4}", re.ASCII)
_NON_HEAD = frozenset({
    "tu", "tu vung", "the", "a", "an", "is", "meaning", "pronunciation",
    "no", "gi", "nao", "nay", "do", "co", "nghia", "doc", "hoc", "la",
    "tieng anh", "word", "this", "that", "it", "thank you", "khong",
})
_SIGNOFF = r"(?: (?:a|ah|nhe|vay|em|vay a|the a|vay nhi))?"
_TAILS = (
    ("pronunciation", re.compile(
        r"(?:doc|phat am|phien am)(?: (?:nhu )?(?:the|tri|che) nao| ra sao| nhu vay| lam sao| sao| la gi)"
        + _SIGNOFF + r"$")),
    ("meaning", re.compile(r"(?:(?:co )?nghia(?: la)? gi|la gi)" + _SIGNOFF + r"$")),
)
# Near forms may expose the retry. Only close, positively bounded variants
# can yield a prefilled draft; weaker near forms never promote an ASCII guess.
_STRONG_ANCHOR = re.compile(
    r"(?:^| )(?:cum tu|cung tu|cu tu|cuoc tu|tu|tuong)(?: tieng anh)?$"
)
_WEAK_ANCHOR = re.compile(
    r"(?:^| )(?:cu cu|cuoc tu|cum|tu|tuong|cung tu|cu tu)(?: tieng anh)?(?: |$)"
)
_STRICT_CUE = re.compile(r"(?:^| )(?:cụm từ|từ)(?: tiếng anh)?$")
_SOFT_PRON = re.compile(r"^(?:doc|doc the nao|phat am|phien am)(?: (?:the nao|ra sao|la gi|a|nhe)){0,2}$")


def english_headword(text: str) -> str:
    """Return only the ASR-observed bounded English spelling, without a guess."""
    word = " ".join(text.strip().casefold().replace("’", "'").split())
    if len(word) > 60 or not _EN.fullmatch(word) or word in _NON_HEAD:
        return ""
    return word


def _fold(token: str) -> str:
    n = unicodedata.normalize("NFD", token.replace("đ", "d"))
    return "".join(c for c in n if not unicodedata.combining(c))


def render_lexical_question(term: str, facet: str) -> str:
    head = english_headword(term)
    if not head or facet not in {"meaning", "pronunciation"}:
        return ""
    cue = "Cụm từ" if " " in head else "Từ"
    tail = "có nghĩa là gì?" if facet == "meaning" else "đọc thế nào?"
    return f"{cue} {head} {tail}"


def infer_spoken_lexical_draft(text: str, candidate: str = "", language: str = "") -> dict:
    """Return review metadata for Vietnamese lexical speech, or no metadata."""
    if not text or len(text) > 300:
        return {}
    text = unicodedata.normalize("NFC", text).casefold()
    words = _WORD.findall(text)
    if not words or len(words) > 32:
        return {}
    folded = " ".join(_fold(x) for x in words)
    if not any(any(ord(c) > 127 for c in x) for x in words):
        # Exact pure English queries are handled by the regular Chat. Only
        # give a recovery affordance if the acoustic stage already flagged it.
        return {"retry_available": True, "facet": ""} if candidate == "lexical_slot_needs_review" else {}

    facet, front = "", []
    for label, pattern in _TAILS:
        match = pattern.search(folded)
        if not match or (match.start() and folded[match.start()-1] != " "):
            continue
        facet = label
        front = words[:len(folded[:match.start()].split())]
        break
    weak = bool(_WEAK_ANCHOR.search(folded))
    flagged = candidate == "lexical_slot_needs_review"
    acoustic_confirmed = candidate == "corroborated_acoustic_views"
    if not facet:
        return {"retry_available": True, "facet": ""} if flagged or _SOFT_PRON.fullmatch(folded) else {}
    if not front:
        return {"retry_available": True, "facet": facet}
    # Do not reinterpret general "là gì" questions or a VI noun phrase as
    # code-switching unless there was an independent lexical signal.
    if facet == "meaning" and not weak and not flagged:
        return {}
    if not weak and not flagged:
        return {}
    hint = {"retry_available": True, "facet": facet}
    if re.search(r"\b(?:unit|lesson|grade|lop|tap|trang|page)\s*\d", folded):
        return {**hint, "preserve_scope": True}
    if flagged or (re.search(r"[,;/&]", text) and not re.match(r"^tưởng,\s", text)
                   and not (acoustic_confirmed and text.count(",")==1 and not re.search(r"[;/&]",text))):
        return hint

    end = len(front)
    start = end
    while start and re.fullmatch(r"[a-z][a-z'-]*",front[start-1],flags=re.ASCII):
        start -= 1
    # An ASCII token may be an undiacritized prefix; try all bounded splits
    # but accept only a unique prefix anchored by the recognized cue.
    options = []
    for k in range(start, end):
        head = english_headword(" ".join(front[k:]))
        prefix = " ".join(front[:k])
        fprefix = " ".join(_fold(w) for w in front[:k])
        if not head or not _STRONG_ANCHOR.search(fprefix):
            continue
        # “cuộc tư” is weaker than “cuộc từ”; preserve instead of turning
        # a possible substitution such as Watching Machine into a prompt.
        if prefix.endswith(("cuộc tư", "cuộc tự", "cuộc tử")) and not acoustic_confirmed:
            continue
        options.append((head, prefix))
    if len(options) != 1:
        return hint
    head, prefix = options[0]
    if _STRICT_CUE.search(prefix):
        # Do not collapse "độc" and "đọc" when checking whether the current
        # text is already usable. Check the actual unmodified text parser.
        from ..question_answering.lexical_intent_v3 import parse_lexical_question
        parsed = parse_lexical_question(text)
        expected = "GET_WORD_MEANING" if facet == "meaning" else "GET_WORD_PRONUNCIATION"
        if parsed and parsed.intent == expected and parsed.term == head:
            return hint
    draft = render_lexical_question(head,facet)
    return {**hint, "suggested_text": draft, "original_text": text} if draft else hint
