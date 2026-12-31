"""Narrow, explainable NLP intent extraction for lexical occurrence QA.

Recognises both Word Sense comparison and simple location queries using
one shared parser. It is deliberately NOT a general language model.
Unrelated questions must retain existing intent handling.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class LexicalQuestion:
    intent: str
    term: str
    value: str | None = None  # Paired mapping value for verification.


def normalize_question(question: str) -> str:
    """NFC, spacing and Unicode quote normalization; never change source text."""
    text=unicodedata.normalize("NFC",question or "")
    text=text.translate(str.maketrans({"“":'"',"”":'"',"„":'"',"‘":"'","’":"'","＂":'"'}))
    text=re.sub(r"\s+"," ",text).strip()
    return text


_QUOTED_TERM = re.compile(
    r"""\b(?:từ|word)\b\s*[:]?\s*["“'‘]\s*([A-Za-z][A-Za-z'\- ]{0,39}?)\s*(?:\((?:n|v|adj|adv|ad|np|phr\.?\s*v|noun|verb)\))?\s*["”'’](?![A-Za-z])""",
    re.IGNORECASE,
)
_UNQUOTED_TERM = re.compile(
    r"\b(?:từ|word)\s+"
    r"([A-Za-z][A-Za-z'\-]{0,39}"
    r"(?:\s+(?!(?:unit|lesson|grade|class|volume|page|ipa|"
    r"meaning|mean|means|pronunciation|pronounce|translation|"
    r"trong|ở|o|của|cua|"
    r"nghĩa|phát|âm|đọc|cách|giao|tiếp|dùng|xuất|hiện|có|là)\b)"
    r"[A-Za-z][A-Za-z'\-]{0,39}){0,4})\b",
    re.IGNORECASE,
)
_QUOTED_ANY = re.compile(r"""["“'‘]\s*([A-Za-z][A-Za-z'\- ]{0,39}?)\s*(?:\((?:n|v|adj|adv|ad|np|phr\.?\s*v|noun|verb)\))?\s*["”'’](?![A-Za-z])""")
# "Từ vựng six là gì?" names ONE headword, not a request to list vocabulary.
# Scope words (lớp/Unit/trang...) must remain generic list queries.
_SINGLE_VOCAB_TERM = re.compile(
    r"\b(?:từ\s*vựng|tu\s*vung|từ\s*mới|tu\s*moi|vocabulary|new\s+word)\s+"
    r"(?:[\"“'‘]\s*)?([A-Za-z][A-Za-z\-]{0,39})\b", re.I,
)
_NON_HEADWORD_AFTER_VOCAB = frozenset({
    "unit", "lesson", "grade", "class", "page", "volume",
    "lop", "tap", "trang", "chu", "de", "nao", "gi", "all", "list",
    "em", "toi", "mình", "minh", "của", "cua", "ở", "trong",
    "những", "các", "cac", "học", "hoc", "theo",
})


_WHAT_MEANS = re.compile(
    r"\bwhat\s+(?:does|do)\s+(?:the\s+word\s+)?([A-Za-z][A-Za-z-]{0,39})"
    r"\s+mean\b",re.I
)
_READ_WORD = re.compile(
    r"\bđọc\s+(?:từ\s+)?([A-Za-z][A-Za-z-]{0,39})"
    r"\s+(?:(?:như|thế)\s+nào|ra\s+sao|sao)\b",re.I
)


# Remove only a trailing scope qualifier from the candidate, never from
# the original question: grade/Unit guards still see the original turn.
_LEXICAL_SCOPE_SUFFIX = re.compile(
    r"\s+(?:"
    r"(?:trong|theo|ở|thuộc)\s+(?:(?:(?:unit|lesson|grade|class|lớp|khối|tập|bài|trang)\s*(?:[0-9]{1,3}|này))\b|bài\s+này\b|sách(?:\s+này)?\b|bảng\s+từ\s+vựng\b|danh\s+sách\s+từ\s+vựng\b|wordlist\b)"
    r"|(?:in|from|of)\s+(?:(?:this|the|current)\s+(?:unit|lesson|book)\b|(?:unit|lesson|grade|class)\s*[0-9]{1,3}\b)"
    r"|(?:unit|lesson|grade|class|lớp|khối|tập)\s*[0-9]{1,3}\b"
    r").*$", re.I,
)
_EXPLICIT_FACET_TARGET = re.compile(
    r"\b(?:nghĩa(?:\s+tiếng\s+việt)?|meaning|definition|translation|pronunciation|IPA|phonetic\s+transcription)"
    r"\s+(?:of|for|của|cho)\s+(?:(?:the\s+word|từ(?:\s+tiếng\s+anh)?)\s+)?"
    r"(?P<target>.+)$", re.I,
)
_EN_HEADWORD = re.compile(r"[a-z][a-z'-]*(?: [a-z][a-z'-]*){0,7}", re.I | re.ASCII)

def _strip_lexical_scope(text: str) -> str:
    return _LEXICAL_SCOPE_SUFFIX.sub("", text.rstrip(" ?.!,;:")).strip()

def _explicit_facet_target(question: str) -> str | None:
    candidate = _EXPLICIT_FACET_TARGET.search(question)
    if not candidate:
        return None
    raw = _strip_lexical_scope(candidate["target"])
    raw = re.sub(r"\s+(?:là\s+gì|nghĩa\s+là\s+gì|như\s+thế\s+nào|ạ|nhé|vậy|please)\s*$",
                 "", raw, flags=re.I)
    result = " ".join(raw.strip(chr(34)+chr(39)+" .?!:").casefold().split())
    if (not 1 <= len(result) <= 40 or not _EN_HEADWORD.fullmatch(result)
            or (result.startswith(("it ", "this ", "that ", "the word ",
                                   "vocabulary ", "unit ", "lesson ")) and not raw.startswith(("'", '"')))
            or result in {"it","this","that","them","these","those","no","tu nay",
                          "cua no","nao","gi","meaning","pronunciation","ipa",
                          "the","word","unit","lesson","english","vietnamese",
                          "a word","this word","that word","bai nay","tu nao"}):
        return None
    return result


_MEANING_OF = re.compile(
    r"\b(?:nghĩa\s+(?:của\s+)?(?:từ\s+)?|"
    r"(?:pronunciation|ipa|phonetic\s+transcription|"
    r"meaning|translation|definition)\s+(?:of|for)\s+"
    r"(?:the\s+word\s+)?|define\s+|translate\s+)"
    r"([A-Za-z][A-Za-z\-]{0,39})\b",
    re.I,
)
# One English-word target, never a dictionary-specific hardcoded term.
# Vietnamese lexical request with an optional language qualifier before the
# actual English headword: "nghĩa của từ tiếng Anh ball". Do not mistake
# "tiếng Anh" itself for a word or infer a term when none is provided.
_VI_MEANING_OF_ENGLISH_WORD = re.compile(
    r"\bnghĩa\s+(?:của\s+)?từ\s+(?:tiếng\s+anh\s+)?([A-Za-z][A-Za-z-]{0,39})\b",
    re.I,
)
_ENGLISH_FORWARD_TERM = re.compile(
    r"\b(?:what(?:'s|\s+is)\s+(?:the\s+word\s+)?"
    r"(?P<in_vi>[A-Za-z][A-Za-z-]{0,39})\s+in\s+vietnamese\b|"
    r"(?:how\s+(?:do|can|would)\s+(?:you|i|we)\s+"
    r"(?:pronounce|say)|how\s+to\s+(?:pronounce|say)|"
    r"pronounce|translate|dịch|define)\s+(?:the\s+word\s+)?"
    r"(?P<verb>[A-Za-z][A-Za-z-]{0,39})\b)",
    re.I,
)
# Source-agnostic phrase grammar. The words themselves are NOT hardcoded;
# a candidate is only answerable after exact registered Wordlist matching.
_BARE_PHRASE = re.compile(
    r"^\s*([A-Za-z][A-Za-z-]*(?:\s+[A-Za-z][A-Za-z-]*){1,7})\s+"
    r"(?:có\s+)?(?:nghĩa|phiên\s+âm|phát\s+âm|đọc)\b", re.I,
)
_WHAT_PHRASE_MEANS = re.compile(
    r"\bwhat\s+(?:does|do)\s+(?:the\s+word\s+)?"
    r"([A-Za-z][A-Za-z-]*(?:\s+[A-Za-z][A-Za-z-]*){1,7})\s+mean\b",re.I,
)
_READ_PHRASE = re.compile(
    r"\bđọc\s+(?:từ\s+)?"
    r"([A-Za-z][A-Za-z-]*(?:\s+[A-Za-z][A-Za-z-]*){1,7})\s+"
    r"(?:như|thế|ra)\s+", re.I,
)
_PREFIX_PHRASE = re.compile(
    r"\b(?:nghĩa\s+(?:của\s+)?(?:từ\s+)?|"
    r"(?:meaning|definition|translation)\s+(?:of|for)\s+(?:the\s+word\s+)?|"
    r"(?:phiên\s+âm|phát\s+âm)\s+(?:của\s+)?(?:từ\s+)?)"
    r"([A-Za-z][A-Za-z-]*(?:\s+[A-Za-z][A-Za-z-]*){1,7})"
    r"(?=\s*(?:[?.!]|$|lớp\b|khối\b|unit\b|tập\b|"
    r"là\s+gì\b|trong\s+(?:lớp|unit)\b))", re.I,
)
_PRONOUNCE_PHRASE_EN = re.compile(
    r"\b(?:how\s+(?:do|can)\s+you\s+(?:pronounce|say)|"
    r"how\s+to\s+(?:pronounce|say)|pronounce)\s+"
    r"(?:the\s+word\s+)?"
    r"([A-Za-z][A-Za-z-]*(?:\s+[A-Za-z][A-Za-z-]*){1,7})"
    r"(?=\s*[?.!]*$)",re.I,
)
_WHAT_PHRASE_VI = re.compile(
    r"\bwhat(?:'s|\s+is)\s+(?:the\s+word\s+)?"
    r"([A-Za-z][A-Za-z-]*(?:\s+[A-Za-z][A-Za-z-]*){1,7})"
    r"\s+in\s+vietnamese\b",re.I,
)
_BARE_TERM = re.compile(
    r"^\s*([A-Za-z][A-Za-z\-]{0,39})\s+"
    r"(?:có\s+)?(?:nghĩa|phát\s+âm|đọc|là\s+gì|meaning|pronunciation)\b", re.I
)
_PRONOUNCE_TERM = re.compile(
    r"(?:cách\s+(?:đọc|phát\s+(?:âm|ấm))|phiên\s+âm|phát\s+(?:âm|ấm))\s+"
    r"(?:của\s+)?(?:từ\s+)?([A-Za-z][A-Za-z\-]{0,39})\b",
    re.I
)

_MEANING_REQUEST = re.compile(
    r"\b(?:nghĩa|dịch|meaning|means?|definition|define|translate)\b", re.I
)
_PRON_REQUEST = re.compile(
    r"\b(?:phiên\s+âm|phát\s+(?:âm|ấm)|cách\s+đọc|đọc\s+(?:ra\s+sao|thế\s+nào)|"
    r"đọc(?:\s+(?:(?:như|thế)\s+nào|ra\s+sao|sao))?|"
    r"IPA|pronunc\w*|pronounc\w*|phonetic\w*|transcription|"
    r"how\s+(?:do|can|would)\s+(?:you|i|we)\s+say|"
    r"how\s+to\s+say)\b", re.I
)
_USAGE_REQUEST = re.compile(
    r"\b(?:giao\s+tiếp|ví\s+dụ|đặt\s+câu|cách\s+dùng|sử\s+dụng|"
    r"dùng\s+(?:trong\s+)?câu|dùng\s+từ|chứa\s+từ|câu\s+có\s+từ|"
    r"câu\s+(?:tiếng\s+anh|(?:có\s+)?(?:sử\s+dụng|dùng|chứa)|với\s+từ)|"
    r"sentences?\s+(?:using|with|containing)|english\s+sentences?|"
    r"usage|examples?|use\s+in\s+(?:a\s+)?sentence|communicat\w*)\b",
    re.I,
)
# Match an arbitrary target after a usage preposition, with no word list.
_USAGE_TARGET = re.compile(
    r"\b(?:using|with|containing|use|sử\s+dụng|dùng|với|chứa)\s+"
    r"(?:(?:the\s+)?word\s+|từ\s+)?[\"']?\s*"
    r"([a-z][a-z-]{0,39})\b", re.I,
)

_SENSE = re.compile(
    r"cùng\s+(?:một\s+)?nghĩa|khác\s+nghĩa|"
    r"có\s+cùng\s+nghĩa|ngữ\s+cảnh|"
    r"same\s+(?:word\s+)?meaning|same\s+sense|different\s+meanings?|"
    r"word\s+senses?|nghĩa\s+khác\s+nhau",
    re.IGNORECASE,
)
_OCCURRENCE = re.compile(
    r"xuất\s+hiện|được\s+nhắc\s+(?:đến|tới)|"
    r"trang\s+nào|những\s+trang|các\s+trang|ở\s+đâu|"
    r"occurrences?|appear(?:s|ed)?|mentioned|"
    r"which\s+pages?|what\s+pages?|where\s+(?:does|is|can)",
    re.IGNORECASE,
)




# Elliptical follow-up questions: no headword is present, so the referent
# must come from a VERIFIED lexical answer in the same session.
# This deliberately does not hard-code any English word or OCR value.
_FOLLOWUP_PRONUNCIATION = re.compile(
    r"\b(?:phát\s*(?:âm|ấm)|pháp\s*âm|phiên\s*âm|cách\s*đọc|"
    r"đọc(?:\s+như\s+(?:thế\s+)?nào|\s+thế\s+nào|\s+ra\s+sao)?|"
    r"ipa|pronunc\w*|pronounc\w*|phonetic\w*|"
    r"say\s+(?:it|this\s+word|that\s+word)|"
    r"how\s+(?:do|can|would)\s+(?:you|i|we)\s+say)\b", re.I
)
_FOLLOWUP_MEANING = re.compile(
    r"\b(?:nghĩa|dịch|meaning|mean|translate)\b", re.I
)
_FOLLOWUP_USAGE = re.compile(
    r"\b(?:ví\s*dụ|đặt\s*câu|cách\s*dùng|dùng\s+trong\s+câu|"
    r"sử\s+dụng|giao\s+tiếp|example|usage)\b", re.I
)
_FOLLOWUP_OCCURRENCE = re.compile(
    r"xuất\s+hiện|trang\s+nào|ở\s+đâu|nhắc\s+đến|which\s+page|"
    r"where\s+(?:does|is)\s+it\s+appear", re.I
)
_FOLLOWUP_NONLEXICAL = re.compile(
    r"\b(?:unit|lesson|bài\s*tập|bai\s*tap|ngữ\s*pháp|"
    r"grammar|mẫu\s*câu|sentence|hoạt\s*động|activity|"
    r"danh\s*sách|liệt\s*kê|list|từ\s*vựng\s+lớp|"
    r"vocabulary\s+(?:list|of|from))\b", re.I
)
_FOLLOWUP_LIST = re.compile(
    r"\b(?:\d+\s+(?:từ|vocab|word|mẫu|sentence)|bao\s+nhiêu|"
    r"how\s+many|các\s+từ|những\s+từ)\b", re.I
)


def classify_lexical_followup(question: str) -> str | None:
    """Return the requested lexical facet when the target word is omitted.

    A generic grammar/exercise/list question is never treated as a follow-up.
    The caller must provide the last confirmed word from the same session,
    or ask the user to identify the missing word.
    """
    question = normalize_question(question)
    if not question or len(question.split()) > 18:
        return None
    if parse_lexical_question(question) is not None:
        return None
    # "Which word?" is a request for a target, not a request to
    # pronounce the last word. Do not assume a referent.
    if re.search(r"\b(?:từ\s+(?:nào|gì)|which\s+word)\b", question, re.I):
        return None
    # "5 sentences using it" is a lexical follow-up, not 5 vocabulary items.
    if (_USAGE_REQUEST.search(question) and re.search(
        r"\b(?:nó|từ\s+(?:này|đó|vừa\s+hỏi)|it|this\s+word|that\s+word)\b",
        question, re.I,
    )):
        return "GET_WORD_USAGE"
    if _FOLLOWUP_NONLEXICAL.search(question) or _FOLLOWUP_LIST.search(question):
        return None
    # "What is X in Vietnamese?" may have been parsed as an explicit word,
    # but "How do you say it?" must resolve from this session, never "it".
    # More specific location requests beat generic word meaning.
    if _FOLLOWUP_OCCURRENCE.search(question) and re.search(
        r"nó|từ\s+(?:này|đó|vừa\s+hỏi|trên)|it|word", question, re.I
    ):
        return "FIND_WORD_OCCURRENCES"
    pronunciation = bool(_FOLLOWUP_PRONUNCIATION.search(question))
    meaning = bool(_FOLLOWUP_MEANING.search(question))
    usage = bool(_FOLLOWUP_USAGE.search(question))
    if sum((pronunciation, meaning, usage)) > 1:
        return "GET_WORD_ENTRY"
    if pronunciation:
        return "GET_WORD_PRONUNCIATION"
    if meaning:
        return "GET_WORD_MEANING"
    if usage:
        return "GET_WORD_USAGE"
    return None


# Reverse mapping is keyed by a source IPA or Vietnamese gloss, never by
# a guessed English headword. Check IPA before ordinary lexical NER.
_IPA_TOKEN = re.compile(r"(?<![\w/])/(?P<ipa>[^/\s]{1,70})/(?![\w/])")
_IPA_REVERSE_CUE = re.compile(
    r"từ\s+(?:nào|gì)|của\s+từ\s+(?:nào|gì)|"
    r"thuộc\s+từ\s+(?:nào|gì)|(?:which|what)\s+(?:english\s+)?word|"
    r"word\s+(?:has|is|matches)|"
    r"là\s+(?:phiên\s+âm|cách\s+(?:đọc|phát\s+âm))\s+của", re.I,
)
_IPA_EXPLICIT_WORD = re.compile(
    r"\b(?:từ|word)\s+['\x22]?([A-Za-z][A-Za-z-]{0,39})\b", re.I,
)
_MEANING_REVERSE_PREFIX = re.compile(
    r"\btừ\s+(?:nào|gì)\s+(?:có\s+)?nghĩa"
    r"(?:\s+tiếng\s+việt)?\s*(?:là\s*)?['\x22]?(.+?)"
    r"(?:['\x22]?\s*[?.!]?$)", re.I,
)
_MEANING_REVERSE_SUFFIX = re.compile(
    r"^\s*['\x22]?(.+?)['\x22]?\s+(?:trong\s+)?tiếng\s+anh\s+"
    r"(?:là\s+)?(?:từ\s+)?(?:gì|từ\s+nào)[?.!]?\s*$", re.I,
)
_MEANING_REVERSE_QUOTED = re.compile(
    r"^\s*(?:nghĩa\s+)?['\x22](.+?)['\x22]\s+"
    r"(?:là\s+)?(?:từ\s+nào|từ\s+gì)\s*[?.!]?\s*$", re.I,
)
_ENGLISH_REVERSE_MEANING = re.compile(
    r"^\s*(?:(?:what|which)\s+(?:english\s+)?words?\s+(?:means?|"
    r"has\s+the\s+meaning\s+of)|"
    r"which\s+english\s+word\s+is\s+(?:the\s+)?translation\s+of|"
    r"how\s+(?:do|can)\s+you\s+say|"
    r"what(?:'s|\s+is)\s+(?:the\s+)?english\s+"
    r"(?:word\s+for|equivalent\s+of|of))\s+"
    r"(.+?)\s*(?:in\s+english)?[?.!]*$", re.I,
)
_ENGLISH_MEANING_OF_VIETNAMESE = re.compile(
    r"^\s*what(?:'s|\s+is)\s+(?:the\s+)?meaning\s+of\s+"
    r"(.+?)\s*[?.!]*$", re.I,
)


def parse_reverse_lexical_question(question: str) -> LexicalQuestion | None:
    """Detect lookup IPA -> word, meaning -> word or a word/IPA check."""
    q = normalize_question(question)
    if not q or len(q) > 270:
        return None
    m = _IPA_TOKEN.search(q)
    if m:
        ipa = "/" + m.group("ipa") + "/"
        if q.strip().rstrip("?.! ") == ipa:
            return LexicalQuestion("FIND_WORD_BY_IPA", ipa)
        explicit = _IPA_EXPLICIT_WORD.search(q)
        candidate = explicit.group(1).casefold() if explicit else None
        if candidate in {"nào", "gì", "nao", "gi", "has", "have",
                         "is", "does", "can", "with", "that", "which", "what"}:
            candidate = None
        if candidate is None:
            lead = re.match(
                r"^\s*([A-Za-z][A-Za-z-]{1,39})\s+"
                r"(?:có\s+)?(?:phiên\s+âm|phát\s+âm|ipa|đọc)\b", q, re.I,
            )
            candidate = lead.group(1).casefold() if lead else None
        if candidate and not re.search(r"\btừ\s+(?:nào|gì)\b", q, re.I):
            return LexicalQuestion("VERIFY_WORD_IPA", candidate, ipa)
        if _IPA_REVERSE_CUE.search(q) or re.search(
            r"phiên\s+âm|phát\s+âm|ipa|pronunc|pronounc|phonetic|"
            r"thuộc\s+từ|cách\s+đọc", q, re.I,
        ):
            return LexicalQuestion("FIND_WORD_BY_IPA", ipa)
        return None

    patterns = (
        _MEANING_REVERSE_PREFIX, _MEANING_REVERSE_SUFFIX,
        _MEANING_REVERSE_QUOTED, _ENGLISH_REVERSE_MEANING,
        _ENGLISH_MEANING_OF_VIETNAMESE,
    )
    for pattern in patterns:
        found = pattern.search(q)
        if not found:
            continue
        phrase = _strip_lexical_scope(found.group(1)).strip(chr(34)+chr(39)+" .?!:,")
        phrase = re.sub(
            r"\s+(?:lớp|lop|grade)\s*(?:1[0-2]|[1-9])\b.*$", "", phrase, flags=re.I,
        )
        if pattern in (_ENGLISH_REVERSE_MEANING, _ENGLISH_MEANING_OF_VIETNAMESE):
            # A Vietnamese-source meaning cannot be inferred from the
            # pronouns 'it/this/that' or an arbitrary English headword.
            if not re.search(r"[À-ỹ]", phrase):
                tokens = phrase.casefold().split()
                if (len(tokens) < 2 or any(
                    token in {"it","this","that","them","these","those",
                              "word","english","vietnamese","does",
                              "mean","means"} for token in tokens
                )):
                    continue
        if (2 <= len(phrase) <= 85 and 1 <= len(phrase.split()) <= 10
                and phrase.casefold() not in {"gì", "nào", "what", "which", "là gì"}):
            return LexicalQuestion("FIND_WORD_BY_MEANING", phrase)
    return None


def parse_lexical_question(question: str) -> LexicalQuestion | None:
    """Return the lexical intent or None; never infer unknown word sense."""
    question=normalize_question(question)
    if not question:
        return None
    # A long whole-Unit request may contain an exclusion such as "from Unit
    # or another grade". The lexical parser must not treat that scope phrase
    # as a headword merely because the request also mentions meaning/IPA.
    from .source_unit_study_summary_v2 import parse_study_intent
    study=parse_study_intent(question)
    if study is not None and study.requested_all and len(set(study.facets))>=3:
        return None
    vocab_headword = _SINGLE_VOCAB_TERM.search(question)
    if (vocab_headword is not None and
            vocab_headword.group(1).casefold() in _NON_HEADWORD_AFTER_VOCAB):
        vocab_headword = None
    # Explicit quoted/"từ word" targets outrank implicit grammar.
    # Pronouns after "pronounce" and short Vietnamese particles after
    # "đọc" must NOT be mistaken for new vocabulary headwords.
    direct = (
        _QUOTED_TERM.search(question), _UNQUOTED_TERM.search(question),
        vocab_headword, _QUOTED_ANY.search(question),
    )
    implicit = (
        _BARE_PHRASE.search(question), _WHAT_PHRASE_MEANS.search(question),
        _READ_PHRASE.search(question), _PREFIX_PHRASE.search(question),
        _PRONOUNCE_PHRASE_EN.search(question), _WHAT_PHRASE_VI.search(question),
        _MEANING_OF.search(question), _VI_MEANING_OF_ENGLISH_WORD.search(question), _PRONOUNCE_TERM.search(question),
        _BARE_TERM.search(question), _WHAT_MEANS.search(question),
        _READ_WORD.search(question),
        _ENGLISH_FORWARD_TERM.search(question),
        _USAGE_TARGET.search(question) if _USAGE_REQUEST.search(question) else None,
    )
    _deictic_words = {
        "it", "this", "that", "them", "these", "those", "one",
        "ra", "sao", "nao", "gi", "cua", "no", "ipa",
        "what", "which", "how", "many", "word", "pronunciation",
        "nay", "do", "cua", "the", "only", "of", "for", "by",
        "into", "its", "mean", "means", "said", "say",
    }
    term = _explicit_facet_target(question)
    for index, match in enumerate(direct):
        if term is not None:
            break
        if match:
            candidate = " ".join(match.group(1).casefold().split())
            # In "Which word means ..." the verb "means" is not a
            # headword. Explicitly quoted words and "từ it" remain valid.
            if index == 1 and match.group(0).casefold().startswith("word ") and candidate.split()[0] in {
                "has", "have", "is", "are", "means", "meaning",
                "which", "what", "does", "do",
            }:
                continue
            if re.fullmatch(r"[a-z][a-z '-]{0,39}", candidate):
                term = candidate
                break
    if term is None:
        for match in implicit:
            if match:
                named = match.group(1) or (match.group(2) if match.lastindex and
                                           match.lastindex >= 2 else None)
                candidate = " ".join((named or "").casefold().split())
                if (re.fullmatch(r"[a-z][a-z '-]{0,39}", candidate)
                        and candidate not in _deictic_words):
                    term = candidate
                    break
    if term is None:
        return None
    if _SENSE.search(question):
        return LexicalQuestion("COMPARE_WORD_SENSE", term)
    if _OCCURRENCE.search(question):
        return LexicalQuestion("FIND_WORD_OCCURRENCES", term)
    meaning = bool(_MEANING_REQUEST.search(question))
    # "What is school in Vietnamese?" is a translation/meaning query,
    # although it does not contain the literal verb "mean".
    explicit_english = _ENGLISH_FORWARD_TERM.search(question)
    if ((explicit_english and explicit_english.group("in_vi"))
            or _WHAT_PHRASE_VI.search(question)):
        meaning = True
    pronunciation = bool(_PRON_REQUEST.search(question))
    usage = bool(_USAGE_REQUEST.search(question))
    # "là gì?" is a generic question ending, not a second meaning
    # request when the user specifically asks about pronunciation.
    if not (meaning or pronunciation or usage) and re.search(r"\blà\s+gì\b", question, re.I):
        meaning = True
    if sum((meaning, pronunciation, usage)) > 1:
        return LexicalQuestion("GET_WORD_ENTRY", term)
    if meaning:
        return LexicalQuestion("GET_WORD_MEANING", term)
    if pronunciation:
        return LexicalQuestion("GET_WORD_PRONUNCIATION", term)
    if usage:
        return LexicalQuestion("GET_WORD_USAGE", term)
    return None
