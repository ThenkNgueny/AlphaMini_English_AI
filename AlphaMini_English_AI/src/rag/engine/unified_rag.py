"""Native source-scope and intent router for KB-backed RAG.

Adapted from the reference RAG analyzer rules. The standalone ZIP's vocabulary
and metadata databases are deliberately excluded: no independent approvals.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache



# Student questions often identify the book as "Tiếng Anh 7" or
# "Global Success 7" rather than using the explicit word "lớp".
# Keep one strict 1–12 grade extractor; never infer a grade from a Unit ID.
GRADE_RE = re.compile(
    r"\b(?:lớp|khối|grade|class|(?:tiếng|tieng)\s+anh(?:\s+lớp)?|"
    r"english(?:\s+grade)?|global\s+success(?:\s+lớp)?)\s*(1[0-2]|[1-9])\b",
    re.I,
)
# "ôn tập 1" and "bài tập 1" are not volume-1 book references.
VOLUME_RE = re.compile(r"(?<!ôn\s)(?<!bài\s)\b(?:tập|quyển|volume|vol\.?|book)\s*([012])\b", re.I)
UNIT_RE = re.compile(r"\bunit\s*(\d{1,2})\b", re.I)
PDF_PAGE_RE = re.compile(r"(?:\b(?:trang|page)\s*(?:(?:pdf|in)\s*)?|\bpdf\s*(?:trang|page)\s*)(\d{1,4})\b", re.I)
# Vietnamese-to-English lookups are intentionally explicit. A textbook named
# "Tiếng Anh 7" must never be mistaken for a reverse-translation request.
_REVERSE_LOOKUP_RE = (
    re.compile(
        r"^\s*(?:dịch\s+)?(?P<term>.+?)\s+"
        r"(?:dịch\s+)?(?:sang|ra)\s+tiếng\s+anh\b",
        re.I,
    ),
    re.compile(
        r"^\s*(?:(?:từ|cụm\s+từ)\s+)?(?P<term>.+?)\s+"
        r"(?:trong\s+)?tiếng\s+anh\s+(?:(?:gọi\s+)?là\s+gì|gọi\s+thế\s+nào)\b",
        re.I,
    ),
    re.compile(
        r"^\s*tiếng\s+anh\s+của\s+(?:(?:từ|cụm\s+từ)\s+)?"
        r"(?P<term>.+?)\s+(?:(?:gọi\s+)?là\s+gì|gọi\s+thế\s+nào)\b",
        re.I,
    ),
)


def _reverse_term(question: str) -> str | None:
    """Read only explicitly requested Vietnamese -> English translations."""
    for pattern in _REVERSE_LOOKUP_RE:
        found = pattern.search(question)
        if found is None:
            continue
        phrase = _normalized(found.group("term")).strip().strip(".,?!:;").strip(chr(34) + chr(39) + "“”‘’«»").strip()
        # Grade/volume/Unit can appear before the word "tiếng Anh" too.
        for pattern_filter in (GRADE_RE, VOLUME_RE, UNIT_RE):
            phrase = pattern_filter.sub(" ", phrase)
        phrase = _normalized(re.sub(r"\s+", " ", phrase))
        if phrase and 1 <= len(phrase.split()) <= 12 and len(phrase) <= 120:
            return phrase
    return None


def _vietnamese_forms(value: str) -> set[str]:
    """Index a whole approved meaning or a comma/slash-delimited synonym.

    Never match an arbitrary substring: e.g. 'dán' does not prove 'keo dán'.
    Preserve diacritics to avoid changing a Vietnamese word's meaning.
    """
    text = unicodedata.normalize("NFC", value)
    chunks = [text, *re.split(r"\s*[,;/]\s*", text)]
    return {
        re.sub(r"\s+", " ", chunk.strip()).casefold()
        for chunk in chunks if chunk.strip()
    }


QUOTED_RE = re.compile(r"[\"“‘'`«]([^\"”’'`»\n]{1,120})[\"”’'`»]")
TERM_RE = re.compile(
    r"\b(?:cụm từ|từ|word|term)\s+([A-Za-z][A-Za-z0-9\s'’/()-]*?)"
    r"(?=\s+(?:tiếng\s+việt\s+)?(?:nghĩa|có nghĩa|có\s+(?:phiên\s+âm|phát\s+âm|ipa)|được\s+phiên\s+âm|được dịch|phát âm|ipa|phiên âm|ở|trong|thuộc|xuất hiện|nằm|trang|page|unit|lớp|grade|tập|là gì)\b|[?.,!]|$)",
    re.I,
)
PREFIX_RE = re.compile(
    r"^\s*(?:từ\s+)?([A-Za-z][A-Za-z0-9\s'’/()-]*?)\s+"
    r"(?:tiếng\s+việt\s+)?(?:nghĩa\s+là\s+gì|có\s+nghĩa\s+(?:là\s+)?gì|nghĩa\s+gì|là\s+gì|"
    r"(?:có\s+|được\s+)?(?:phiên\s+âm|phát\s+âm)(?:\s+ipa)?\b|"
    r"phát\s+âm\s+(?:thế\s+nào|ra\s+sao)|đọc\s+thế\s+nào|"
    r"ở\s+trang\s+nào|thuộc\s+unit\s+nào)\b",
    re.I,
)
ENGLISH_RE = re.compile(r"^\s*what\s+does\s+(.+?)\s+mean\b", re.I)
# A grade/Unit often appears *between* the headword and the meaning request.
# Keep this bounded to explicit translation questions; don't mistake a Unit
# title, an arbitrary sentence, or a book-name query for an English headword.
_VI_MEANING_SUFFIX_RE = re.compile(
    r"(?:tiếng\s+việt\s+(?:là\s+gì|nghĩa\s+(?:là\s+)?gì|"
    r"có\s+nghĩa\s+(?:là\s+)?gì)|"
    r"(?:có\s+)?nghĩa\s+(?:là\s+)?gì|"
    r"dịch\s+(?:(?:sang|ra)\s+)?tiếng\s+việt(?:\s+là\s+gì)?)"
    r"\s*[?.!]*$", re.I,
)
MEANING_RE = re.compile(r"nghĩa|dịch|tiếng\s+việt\s+là\s+gì|ipa|phiên âm|phát âm|đọc thế nào|mean|translation|pronunciation", re.I)
# Explicit request for the meaning/content of a Unit (not just title/page range).
# Must specify an exact Unit to avoid inventing a general lesson summary.
UNIT_OVERVIEW_RE = re.compile(
    r"nói\s+về\s+(?:(?:chủ\s+đề|nội\s+dung|điều)\s+)?(?:gì|nào)|"
    r"(?:học|tìm\s+hiểu)\s+(?:những\s+)?gì|"
    r"nội\s+dung\s+(?:chính\s+)?(?:của\s+)?(?:unit|bài)|"
    r"(?:chủ\s+đề|nội\s+dung|ý\s+nghĩa)\s+(?:của\s+)?(?:bài\s+)?unit\s*\d+|"
    r"(?:unit\s*\d+|bài\s+unit\s*\d+).{0,100}?"
    r"(?:gồm\s+(?:những\s+|các\s+)?(?:gì|bài|phần|nội\s+dung)|"
    r"có\s+(?:những\s+|các\s+)?(?:bài\s+học|phần\s+học|phần|bài)\s+(?:nào|gì)|"
    r"chủ\s+đề\s+(?:là\s+)?(?:gì|nào)|tổng\s+quan)|"
    r"(?:tóm\s+tắt|giới\s+thiệu|khái\s+quát|tổng\s+quan)"
    r"\s+(?:nội\s+dung\s+)?(?:của\s+)?(?:bài\s+)?unit|"
    r"what\s+is\s+unit\s*\d+\s+about",
    re.I,
)
CURRICULUM_RE = re.compile(r"chủ đề|tên (?:unit|bài)|trang (?:nào|bao nhiêu|bắt đầu)|bắt đầu|kết thúc|từ trang|đến trang|pages?|unit nào|lesson nào", re.I)
BOOK_RE = re.compile(r"bao nhiêu unit|mấy unit|danh sách (?:các )?unit|các unit|những unit|có những bài nào|có bao nhiêu unit", re.I)
UNIT_VOCAB_RE = re.compile(r"(?:các|những|danh sách|bao nhiêu|mấy)\s+(?:từ|từ vựng|mục từ)|\btừ vựng\b.*\bunit\b|\bunit\b.*\btừ vựng\b", re.I)
LESSON_OCCURRENCE_RE = re.compile(
    r"xuất hiện|trong bài học|từng trang|tất cả (?:các )?trang|bài tập (?:nào|số)|câu số|đoạn hội thoại|đọc hiểu|đáp án|listening|script|transcript",
    re.I,
)
AUDIO_RE = re.compile(
    r"(?:file|bản|nghe|phát|mở|tải)\s*(?:audio|âm thanh)|\baudio\b|\bmp3\b|\bwav\b|\b(?:track|trach)\b|"
    r"\blisten\s+and\b|bài\s+nghe|\bnghe\s+(?:bài|hoạt động|câu)\s*(?:số\s*)?\d{1,2}\b",
    re.I,
)
# These features are not backed by an approved grammar explanation corpus. A
# metadata Unit range is NOT evidence for grammatical rules or answer keys.
GRAMMAR_RE = re.compile(
    r"ngữ\s*pháp|\bgrammar\b|thì\s+(?:hiện tại|quá khứ|tương lai)|"
    r"hiện tại đơn|quá khứ đơn|câu bị động|mệnh đề quan hệ|so sánh hơn|"
    r"\b(?:present simple|past simple|present perfect|passive voice|relative clause|comparative)\b",
    re.I,
)
# Word pronunciation/audio is separate from textbook Activity audio.
WORD_AUDIO_RE = re.compile(
    r"(?:audio|âm thanh|phát âm|nghe)\s+(?:của\s+)?(?:từ|word)\s+\W*[A-Za-z]",
    re.I,
)


def _normalized(text: str) -> str:
    return unicodedata.normalize("NFKC", text).strip()


def _extract_one(rx, text: str):
    matches = [int(m.group(1)) for m in rx.finditer(text)]
    return (matches[0] if matches else None), (len(set(matches)) > 1)


@lru_cache(maxsize=1)
def _source_approved_headwords() -> frozenset[str]:
    """English vocabulary exactly recorded in the 12-grade approved sources."""
    # ZIP vocabulary is not KB-approved WordSense. Never trust static seed.
    return frozenset()


def _approved_explicit_headword(question: str) -> str | None:
    """Recognize an exact source term ahead of intent words embedded in it.

    Some valid source terms are also router keywords (book, class, word,
    audio, show, how) or include digits, brackets and punctuation. Do not
    guess their spelling or unit: remove only parsed scope identifiers and
    explicit English->Vietnamese translation wrappers, then require an EXACT
    approved glossary headword match. Contextless non-dictionary sentences
    cannot pass this gate.
    """
    has_scope = any(pattern.search(question) is not None
                    for pattern in (GRADE_RE, VOLUME_RE, UNIT_RE))
    scoped = question
    for pattern in (GRADE_RE, VOLUME_RE, UNIT_RE):
        scoped = pattern.sub(" ", scoped)
    scoped = re.sub(r"\s+", " ", scoped).strip()
    suffix = _VI_MEANING_SUFFIX_RE.search(scoped)
    if suffix is None and not has_scope:
        return None
    left = scoped[:suffix.start()].strip() if suffix else scoped.rstrip(" ?!").strip()
    if not left or len(left) > 120:
        return None
    candidate_set = [left]
    # Accept typed "từ ..." or "word ..." only when the stripped form is
    # independently present in the approved vocabulary. This keeps the actual
    # Wordlist phrase "word puzzle" intact.
    candidate_set.append(re.sub(r"^(?:từ|cụm\s+từ|word)\s+", "", left, flags=re.I))
    candidate_set.extend(
        re.sub(r"\s+(?:trong|ở|thuộc)\s*$", "", item, flags=re.I)
        for item in tuple(candidate_set)
    )
    for candidate in candidate_set:
        for exact in (candidate.strip(), candidate.strip(" ?!.,:\'“”‘’\"").strip()):
            if _normalized(exact).casefold() in _source_approved_headwords():
                return exact
    return None


def _scoped_translation_term(question: str) -> str | None:
    """Extract English term from 'X lớp 9 Unit 1 tiếng Việt là gì?'.

    Strip only grade/volume/Unit identifiers already parsed by the router.
    Explicit translation wording plus Latin-only headword is required; no
    fuzzy extraction, fabricated meaning, or arbitrary LLM-based guessing.
    """
    cleaned = question
    for scope in (GRADE_RE, VOLUME_RE, UNIT_RE):
        cleaned = scope.sub(" ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    suffix = _VI_MEANING_SUFFIX_RE.search(cleaned)
    if suffix is None:
        return None
    phrase = cleaned[:suffix.start()].strip()
    phrase = re.sub(r"^\s*(?:từ|cụm\s+từ|word)\s+", "", phrase, flags=re.I)
    phrase = re.sub(r"\s+(?:trong|ở|thuộc)\s*$", "", phrase, flags=re.I)
    phrase = phrase.strip(" ?!.,:'“”‘’\"")
    if (re.fullmatch(r"[A-Za-z][A-Za-z0-9'’/() -]{0,99}", phrase)
            and 1 <= len(phrase.split()) <= 6
            and not re.search(r"\b(?:unit|grade|class|what|how|where|which|"
                              r"book|list|show)\b", phrase, re.I)):
        return phrase
    return None


def _grade_scoped_bare_term(question: str) -> str | None:
    """Recognize a bare English headword plus an explicit grade/Unit scope."""
    if GRADE_RE.search(question) is None:
        return None
    cleaned = question
    for scope in (GRADE_RE, VOLUME_RE, UNIT_RE):
        cleaned = scope.sub(" ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ?!.,")
    cleaned = re.sub(r"^\s*(?:từ|word)\s+", "", cleaned, flags=re.I).strip()
    if (re.fullmatch(r"[A-Za-z][A-Za-z0-9'’/() -]{0,79}", cleaned)
            and 1 <= len(cleaned.split()) <= 5
            and not re.search(r"\b(?:unit|grade|class|book|list|show|"
                              r"what|how|where|which)\b", cleaned, re.I)):
        return cleaned
    return None


_OCCURRENCE_QUERY_RE = re.compile(
    r"\bxuất\s+hiện\b|\b(?:ở\s+đâu|nằm\s+ở\s+đâu)\b|"
    r"\b(?:có|nằm|được\s+dùng)\s+(?:ở|trong)\s+(?:những\s+)?(?:unit|trang|bài)\b|"
    r"\bthuộc\s+(?:unit|lesson|bài\s+học)\s+nào\b|"
    r"\bở\s+(?:những\s+)?(?:trang|unit|bài)\s+nào\b", re.I,
)
_OCCURRENCE_TAIL_RE = re.compile(
    r"\s+(?:xuất\s+hiện\b|nằm\s+ở\b|ở\s+đâu\b|"
    r"được\s+dùng\b|có\s+trong\b|thuộc\s+(?:unit|lesson|bài\s+học)\s+nào\b|"
    r"ở\s+(?:những\s+)?(?:trang|unit|bài)\s+nào\b)",
    re.I,
)


def _occurrence_term(question: str) -> str | None:
    """Extract a word sought by location; never infer page or Unit here."""
    if not _OCCURRENCE_QUERY_RE.search(question):
        return None
    # "Trang 40 thuộc Unit nào?" is a page metadata question, not a
    # vocabulary headword query for the literal phrase "Trang 40".
    if PDF_PAGE_RE.search(question):
        return None
    scoped = question
    for rx in (GRADE_RE,VOLUME_RE,UNIT_RE):
        scoped = rx.sub(" ",scoped)
    scoped = re.sub(r"\s+", " ",scoped).strip()
    # "từ X xuất hiện ở đâu", "X ở đâu", "X thuộc Unit nào"
    found = _OCCURRENCE_TAIL_RE.search(scoped)
    if not found:
        return None
    candidate = scoped[:found.start()].strip()
    candidate = re.sub(r"^(?:từ|cụm\s+từ|word)\s+", "",candidate,flags=re.I)
    candidate = candidate.strip(" ?!.,:'“”‘’\"")
    # Bounded Latin headword, no arbitrary instructional question promoted.
    if (1 <= len(candidate) <= 120
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9\s'’/().-]*",candidate)
            and len(candidate.split()) <= 12):
        return candidate
    return None


def _term(question: str) -> str | None:
    for regex in (QUOTED_RE, TERM_RE, PREFIX_RE, ENGLISH_RE):
        m = regex.search(question)
        if m:
            candidate = _normalized(m.group(1)).strip(" .,?!:;\"'“”")
            if candidate and len(candidate) <= 120:
                return candidate
    # Short bare-English lookup; never interpret a long sentence as a textbook term.
    bare = re.sub(r"\b(?:grade|class|volume|vol|unit)\s*\d+\b", "", question, flags=re.I)
    bare = bare.strip(" ?!.,")
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9'’/() -]{0,79}", bare) and len(bare.split()) <= 5:
        if not re.search(r"\b(?:show|list|tell|which|where|what|when|how|the|is|are|find|about)\b", bare, re.I):
            return bare
    return None


@dataclass(frozen=True)
class Plan:
    intent: str
    term: str | None
    grade: int | None
    volume: int | None
    unit_number: int | None
    document_id: str | None
    pdf_page: int | None
    page_kind: str | None
    conflicts: tuple[str, ...]
    asks_occurrences: bool
    asks_audio: bool


def route(question: str, *, grade: int | None = None, volume: int | None = None,
          unit_number: int | None = None, document_id: str | None = None) -> Plan:
    q = _normalized(question)
    qgrade, gconf = _extract_one(GRADE_RE, q)
    qvolume, vconf = _extract_one(VOLUME_RE, q)
    qunit, uconf = _extract_one(UNIT_RE, q)
    from src.question_answering.source_unit_title_v3 import (
        is_numbered_unit_overview, explicit_unit_scope_errors,
    )
    structural_overview = is_numbered_unit_overview(question)
    conflicts = []
    if structural_overview:
        from src.question_answering.entity_linker import link_entities
        e = link_entities(question)
        for label in explicit_unit_scope_errors(question):
            conflicts.append(label)
        if len(e.grades)>1 or len(e.volumes)>1 or len(e.units)>1:
            conflicts.append("ambiguous_scope")
        qgrade = e.grades[0] if len(e.grades)==1 else qgrade
        qvolume = e.volumes[0] if len(e.volumes)==1 else qvolume
        qunit = e.units[0] if len(e.units)==1 else qunit
    for name, explicit, param, bad in (("grade", qgrade, grade, gconf),
                                        ("volume", qvolume, volume, vconf),
                                        ("unit_number", qunit, unit_number, uconf)):
        if bad or (explicit is not None and param is not None and explicit != param):
            conflicts.append(name)
    grade = grade if grade is not None else qgrade
    volume = volume if volume is not None else qvolume
    unit_number = unit_number if unit_number is not None else qunit
    m = PDF_PAGE_RE.search(q)
    pdf_page = int(m.group(1)) if m else None
    page_kind = None
    if pdf_page is not None:
        # A page number without an explicit coordinate system is ambiguous.
        if re.search(r"(?:trang|page)\s*pdf|pdf\s*(?:trang|page)", q, re.I):
            page_kind = "pdf"
        elif re.search(r"trang\s*in|printed\s*page", q, re.I):
            page_kind = "printed"
    reverse_term = _reverse_term(q)
    occurrence_term = _occurrence_term(q)
    exact_approved_term = _approved_explicit_headword(q) if reverse_term is None else None
    term = (occurrence_term or reverse_term or exact_approved_term
            or _scoped_translation_term(q) or _term(q)
            or _grade_scoped_bare_term(q))
    is_occurrence = bool(occurrence_term) or (
        bool(LESSON_OCCURRENCE_RE.search(q)) and
        not bool(re.search(r"glossary|wordlist|bảng từ vựng", q, re.I))
    )
    # Mixed Unit-resource questions need a *join* of verified Wordlist and
    # downloaded local tracks. Never force these into a single audio-activity
    # candidate, or invent a Part/Activity for unverified tracks.
    wants_unit_resources = bool(
        unit_number is not None
        and re.search(r"\b(?:từ\s+vựng|wordlist|glossary)\b", q, re.I)
        and re.search(r"\b(?:audio|track(?:s)?|bài\s+nghe|file\s+nghe|âm\s+thanh)\b", q, re.I)
        and reverse_term is None and occurrence_term is None
        and exact_approved_term is None
    )
    is_audio = (bool(AUDIO_RE.search(q)) and exact_approved_term is None
                and occurrence_term is None and not wants_unit_resources)
    if wants_unit_resources:
        intent = "unit_resources"
    elif is_audio:
        intent = "unsupported"  # Routed to verified audio activity retrieval.
    elif structural_overview:
        intent = "unit_overview"
        term = None
    elif (unit_number is not None and UNIT_OVERVIEW_RE.search(q)
          and not UNIT_VOCAB_RE.search(q) and not GRAMMAR_RE.search(q)
          and not re.search(r"\b(?:lesson|part|section)\s*\d{1,2}\b", q, re.I)):
        intent = "unit_overview"
    elif GRAMMAR_RE.search(q):
        intent = "grammar"  # Do not answer grammar with a Unit-page range.
    elif is_occurrence:
        intent = "vocabulary_occurrence" if occurrence_term else "unsupported"
    elif reverse_term is not None:
        intent = "vocabulary_reverse"
    elif exact_approved_term is not None:
        intent = "vocabulary"
    elif pdf_page is not None and ("thuộc" in q.lower() or "unit" in q.lower() or "nội dung" in q.lower()):
        intent = "page"
    elif unit_number is not None and UNIT_VOCAB_RE.search(q) and term is None:
        intent = "unit_vocabulary"
    elif BOOK_RE.search(q):
        intent = "book"
    elif term and (MEANING_RE.search(q) or TERM_RE.search(q) or PREFIX_RE.search(q)
                   or ENGLISH_RE.search(q) or not CURRICULUM_RE.search(q)):
        intent = "vocabulary"
    elif unit_number is not None or CURRICULUM_RE.search(q):
        intent = "curriculum"
    elif term:
        intent = "vocabulary"
    else:
        intent = "unsupported"
    return Plan(intent, term, grade, volume, unit_number, document_id,
                pdf_page, page_kind, tuple(conflicts), is_occurrence, is_audio)


