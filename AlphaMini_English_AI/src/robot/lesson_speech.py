"""Only source-identified Wordlist headwords are read from Unit answers.

The complete Core answer (grammar, songs, exercises, citations and warnings)
remains visible, but NONE of those sections are forwarded to Robot SDK or
browser TTS. No grade-specific vocabulary mappings or inferred words.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

MAX_UNIT_SPEECH_CHARS = 3000
MAX_UNIT_SPEECH_WORDS = 360
MAX_UNIT_VOCABULARY = 50

_UNIT = re.compile(
    r"(?mi)^\s*\*\*Unit\s+\d{1,2}\s*[–—-]\s*[^*\r\n]{2,100}\*\*"
    r".*?(?:Lớp|Grade)\s*\d{1,2}(?:\s*[,·]\s*tập\s*[12])?"
)
_WORDLIST = re.compile(
    r"(?i)^\s*\*\*(?:Từ vựng trong Wordlist của Unit|Từ vựng trong Unit|"
    r"Các từ nhận diện trong bài(?:\s*\([^)]{0,60}\))?)\s*:\*\*\s*$"
)
_VOCAB_BULLET = re.compile(
    r"^\s*[-•]\s+\*\*([A-Za-z][A-Za-z '\-]{0,74})\*\*"
    r"(?:\s|$)"
)


@dataclass(frozen=True)
class LessonSpeech:
    spoken_text: str
    selected_words: tuple[str, ...]
    selected_examples: tuple[str, ...]  # Always empty in vocabulary-only policy.
    omitted_detail: bool


def _safe_words(answer: str) -> tuple[str, ...]:
    """Extract distinct English Wordlist headwords, never grammar or quotations."""
    words: list[str] = []
    seen: set[str] = set()
    in_wordlist = False
    for raw in answer.splitlines():
        if _WORDLIST.fullmatch(raw.strip()):
            in_wordlist = True
            continue
        if not in_wordlist:
            continue
        line = raw.strip()
        # Stop collecting as soon as the text leaves the Wordlist section.
        # Some PDFs use bold subheadings instead of Markdown ### headings;
        # otherwise a bold grammar pattern can be mistaken for a vocabulary term.
        if (re.match(r"^(?:#{1,6}\s+|(?:Nguồn|Source)\s*:|\*\*(?:Nguồn|Source)\b)", line, re.I)
            or re.match(r"^\*\*[^*]{1,120}\*\*:?\s*$", line)
            or re.match(
                r"^(?:\*\*)?(?:\d{1,2}[.)]\s*)?(?:Mẫu câu|Ngữ pháp|Câu mẫu|"
                r"Đoạn luyện đọc|Bài tập|Luyện tập|Bài hát|Hội thoại|"
                r"Grammar|Sentence patterns?|Examples?|Exercises?|Reading|"
                r"Dialogue|Lyrics|Pronunciation)\b", line, re.I
            )):
            in_wordlist = False
            continue
        match = _VOCAB_BULLET.match(raw)
        if not match:
            continue
        word = " ".join(match.group(1).split())
        key = word.casefold()
        if word and key not in seen:
            words.append(word)
            seen.add(key)
    return tuple(words)


def select_unit_speech(result: dict) -> LessonSpeech | None:
    """Select only evidenced words; empty result means *no audio* for the turn."""
    if not isinstance(result, dict) or result.get("intent") != "GET_UNIT_INFO":
        return None
    answer = str(result.get("answer_text") or "")
    if result.get("error") or not result.get("evidence") or not _UNIT.search(answer):
        return LessonSpeech("", (), (), True)
    selected: list[str] = []
    for word in _safe_words(answer):
        candidate = [*selected, word]
        speech = "Từ vựng: " + ", ".join(candidate) + "."
        if (len(candidate) > MAX_UNIT_VOCABULARY
            or len(speech) > MAX_UNIT_SPEECH_CHARS
            or len(speech.split()) > MAX_UNIT_SPEECH_WORDS):
            break
        selected.append(word)
    if not selected:
        return LessonSpeech("", (), (), True)
    return LessonSpeech(
        "Từ vựng: " + ", ".join(selected) + ".",
        tuple(selected), (), True,
    )
