"""Vietnamese speech projection of the Core's source-grounded answer.

The original Core answer, evidence and teacher warnings stay on screen.
Speech must be shorter, accurate and free of citation/diagnostic boilerplate.
No web access, independent translation, LLM or additional retrieval.
"""
from __future__ import annotations

import re
import unicodedata
import hashlib

MAX_SPOKEN_CHARS = 235
NO_ANSWER = "Mình chưa tìm được câu trả lời đáng tin cậy trong tài liệu đang chọn. Bạn hỏi rõ hơn nhé."
ON_SCREEN = "Mình đã tìm được nội dung liên quan. Bạn xem lời giải thích trong khung trò chuyện nhé."

_UNSAFE = re.compile(
    r"(?i)(?:\bsource\s*block\b|\bsourceblock\b|\bSPARQL\b|"
    r"\bOCR\b|\bRAG\b|\bLLM\b|\bFuseki\b|https?://|"
    r"chưa xác minh|chưa kiểm định|chưa kiểm chứng|chưa qua giáo viên|"
    r"chưa có nguồn đối chiếu|chưa có dữ liệu|chưa tìm được|"
    r"trang PDF|đối chiếu bằng ảnh|đối chiếu ảnh|"
    r"nghĩa gợi ý AI|nghĩa đối chiếu ảnh|"
    r"phiên âm tham khảo|không phải phiên âm Gold|"
    r"\bGold\b|trạng thái KB|nguồn sách|trích đoạn)"
)
_SOURCE_LINE = re.compile(
    r"(?i)^\s*(?:(?:nguồn|source|nguồn tham khảo)\s*:|"
    r"(?:[-•]|\d+[.)])\s*(?:global success|lớp\s+\d+\s*[,·])|"
    r"global success\s*[—–:-]|"
    r"phạm vi tra cứu\b|"
    r"trường hợp\s+\d+\s*:)"
)
_HEADWORD = re.compile(
    r"""(?mi)^\s*(?:Từ|Cụm từ)\s+[“"']([A-Za-z][A-Za-z '\-]{0,80})[”"']\s*:?\s*$"""
)
_VERIFIED_GLOSS = re.compile(
    r"(?mi)^\s*Nghĩa tiếng Việt\s*:\s*([^\r\n]+)"
)
_PRONUNCIATION = re.compile(
    r"(?mi)^\s*Phiên âm IPA\s*:\s*(/[^\n/]{1,90}/)"
)


def _has_vietnamese_explanation(text: str) -> bool:
    letters = "".join(ch for ch in text if ch.isalpha())
    if not letters:
        return False
    if any(unicodedata.normalize("NFD", ch) != ch or ch in "đĐ" for ch in letters):
        return True
    folded = " ".join(re.findall(r"[a-z]+", text.casefold()))
    return bool(re.search(
        r"\b(?:tieng viet|tu vung|ngu phap|theo tai lieu|bai hoc|"
        r"ban co the|nghia la|tim thay|hoc ve|co nghia)\b", folded
    ))


def _shorten_complete_words(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value.strip()
    part = value[:limit]
    last_stop = max(part.rfind(". "), part.rfind("! "), part.rfind("? "))
    if last_stop >= 45:
        part = part[:last_stop + 1]
    else:
        part = part.rsplit(" ", 1)[0] if " " in part else ""
    return part.rstrip(" ,;:-")


def _headword(display: str) -> str:
    match = _HEADWORD.search(display)
    return match.group(1).strip() if match else ""


def _verified_vietnamese_meaning(display: str) -> str:
    """Read ONLY the already-displayed, source-backed Vietnamese glosses.

    Both old "Từ 'book':" and current "Từ 'employ'" headings are supported.
    Source lines, OCR drafts, external suggestions and missing values are excluded.
    """
    word = _headword(display)
    if not word:
        return ""
    meanings = []
    for match in _VERIFIED_GLOSS.finditer(display):
        value = match.group(1).strip(" \t.;")
        if not value or _UNSAFE.search(value) or value in meanings:
            continue
        meanings.append(value)
    if not meanings:
        return ""
    if len(meanings) == 1:
        return f"Từ {word} có nghĩa là {meanings[0]}."
    return f"Trong tài liệu, từ {word} có các nghĩa: {'; '.join(meanings[:3])}."


_SIMPLE_GLOSS_LINE = re.compile(
    r"(?mi)^\s*(?:Từ\s+)?([A-Za-z][A-Za-z '\-]{0,80})\s+"
    r"(?:có nghĩa là|là)\s+([^\r\n.]{2,180})\.\s*$"
)


def _verified_evidence_gloss(display: str, evidence: list[dict]) -> str:
    """Legacy single-line glossary forms must agree with the Core predicate."""
    match = _SIMPLE_GLOSS_LINE.search(display)
    if not match:
        return ""
    word, meaning = match.group(1).strip(), match.group(2).strip()
    if not meaning or _UNSAFE.search(meaning):
        return ""
    for fact in evidence:
        if (isinstance(fact, dict)
            and str(fact.get("predicate") or "") in {"meaning_vi", "meaning", ""}
            and str(fact.get("subject") or "").rstrip("/").rsplit("/",1)[-1].casefold() == word.casefold()
            and str(fact.get("object") or "").strip(" .;") == meaning):
            return f"Từ {word} có nghĩa là {meaning}."
    return ""


def _pronunciation_message(display: str) -> str:
    word = _headword(display)
    if not word or not _PRONUNCIATION.search(display):
        return ""
    # Vietnamese firmware does not have a verified IPA phoneme reader.
    # Never vocalize IPA symbols as a guessed pronunciation.
    return f"Phiên âm của từ {word} đã có trong câu trả lời. Bạn xem ký hiệu IPA trên màn hình nhé."


def _plain_line(raw: str) -> str:
    return re.sub(r"\s+", " ", raw.strip(" \t*-•")).strip()


def _is_spoken_content(raw: str) -> bool:
    line = _plain_line(raw)
    if not line or _UNSAFE.search(line) or _SOURCE_LINE.match(line) or _HEADWORD.fullmatch(line):
        return False
    # Bibliography and verification warnings never become spoken facts,
    # even if the source label is a separate line from its citation entry.
    if line.startswith(("Một số giá trị", "Các giá trị", "Đã đối chiếu", "Lưu ý nguồn")):
        return False
    return _has_vietnamese_explanation(line)


def _display_body(display: str) -> str:
    """Remove bibliography at its first heading; original UI text is untouched."""
    lines = []
    for raw in display.splitlines():
        if re.match(r"(?i)^\s*(?:Nguồn|Source|Nguồn tham khảo)\s*:", raw):
            break
        lines.append(raw)
    return "\n".join(lines)


def _signed(result: dict, display: str, spoken: str, telemetry: dict) -> tuple[str, dict]:
    """Deterministic SHA-256 content contract across Chat, preview and SDK."""
    spoken = " ".join(str(spoken or "").split())
    digest = lambda value: hashlib.sha256(str(value or "").encode("utf-8")).hexdigest()
    return spoken, {
        **telemetry,
        "speech_contract_version": 2,
        "core_answer_sha256": digest(result.get("answer_text")),
        "display_sha256": digest(display),
        "spoken_sha256": digest(spoken),
        "speech_available": bool(spoken),
        "speech_policy": "vocabulary_only",
    }


def generate_vietnamese(result: dict, display: str) -> tuple[str, dict]:
    """Vocabulary-only speech. Everything else stays visible but silent.

    This is the single policy shared by live QA, Web simulation and replay.
    No translation, IPA decoding, textbook inference or independent retrieval.
    """
    display = str(display or "")

    def silent(reason: str) -> tuple[str, dict]:
        return _signed(result if isinstance(result, dict) else {}, display, "", {
            "method": "vi_vocabulary_only_display",
            "language": "vi",
            "speech_policy": "vocabulary_only",
            "screen_only_reason": reason,
        })

    if not isinstance(result, dict):
        return silent("invalid_core_answer")
    if result.get("error") or not result.get("evidence"):
        return silent("unverified_or_error")

    intent = str(result.get("intent") or "")
    body = _display_body(display)
    from .vocabulary_presentation import vocabulary_items, spoken_vocabulary

    if intent in {"GET_VOCAB", "GET_VOCAB_MEANING", "GET_VOCAB_PRONUNCIATION"}:
        # Exact, same-position source blocks are required for every list item.
        items = vocabulary_items(result)
        if not items:
            return silent("unverified_vocabulary_rows")
        spoken = spoken_vocabulary(result, items)
        if not spoken:
            return silent("empty_vocabulary_rows")
        return _signed(result, display, spoken, {
            "method": "vi_grounded_vocabulary_list",
            "language": "en", "speech_policy": "vocabulary_only",
            "source": "core_evidence", "entries": len(items),
        })

    if intent == "GET_UNIT_INFO":
        # Grammar, sample sentences, lyrics and exercises remain on screen.
        from .lesson_speech import select_unit_speech, MAX_UNIT_SPEECH_CHARS
        plan = select_unit_speech(result)
        if plan is None or not plan.selected_words:
            return silent("unit_has_no_verified_vocabulary")
        unit_words = ". ".join(plan.selected_words) + "."
        return _signed(result, display, unit_words, {
            "method": "vi_source_unit_vocabulary_only",
            "language": "en", "speech_policy": "vocabulary_only",
            "source": "core_unit_answer",
            "vocabulary_spoken_count": len(plan.selected_words),
            "example_spoken_count": 0,
            "screen_keeps_full_answer": True,
            "speech_budget_chars": MAX_UNIT_SPEECH_CHARS,
        })

    if intent in {"GET_WORD_MEANING", "GET_WORD_ENTRY"}:
        word = _headword(body)
        if not word and _verified_evidence_gloss(body, result["evidence"]):
            # Some legacy Core answers print "Từ book có nghĩa là ..."
            # without a separate headword heading; accept only if the exact
            # headword/meaning pair is corroborated by the Core evidence.
            match = _SIMPLE_GLOSS_LINE.search(body)
            word = match.group(1).strip() if match else ""
        if not word:
            return silent("missing_verified_word")
        # The meaning stays visible; the robot reads only the English headword.
        spoken = ("I" if word.casefold() == "i" else word) + "."
        return _signed(result, display, spoken, {
            "method": "vi_grounded_glossary_meaning",
            "language": "en", "speech_policy": "vocabulary_only",
            "source": "core_display",
        })

    if intent == "GET_WORD_PRONUNCIATION":
        # Do not attempt to pronounce IPA notation with unverified firmware.
        word = _headword(body)
        if not word:
            return silent("missing_verified_word")
        return _signed(result, display, ("I" if word.casefold() == "i" else word) + ".", {
            "method": "vi_grounded_headword_only",
            "language": "en", "speech_policy": "vocabulary_only",
            "source": "core_display",
        })

    # GET_GRAMMAR, GET_ENGLISH_SENTENCES, lyrics, readings and general Q&A:
    # display them fully, but send no speech text to browser/robot.
    return silent("non_vocabulary_intent")
