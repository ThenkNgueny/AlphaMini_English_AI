"""Heading detector for Global Success PDF ingestion.

Phát hiện heading trong ``blocks.jsonl`` và ánh xạ thành cấu trúc
``Section → Unit → Lesson → Activity → Topic``.

Thuật toán (deterministic, không LLM):

1. **Whitespace & punctuation normalize** giữ ``raw_text`` nguyên bản cho audit
   + sinh ``cleaned_text`` dùng để match whitelist/regex.
2. **Activity** khớp ``whitelist_activities`` (8 chuẩn Lớp 1) không phân biệt
   hoa thường, chấp nhận các OCR-common-variant ("Leťs", "Lets", "Let's").
3. **Section** toàn chữ hoa không dấu (vd ``"ICONS"`` / ``"LI NÓI ĐU"``)
   hoặc canonical EN title.
4. **Unit / Lesson / Fun time / Review / Wordlist / Glossary / Topic** match
   theo regex có priority (Unit > Lesson > Fun time > Review > Wordlist).
5. Mỗi event có ``stable_key`` sinh từ page + reading_order + classification
   để downstream linking deterministic.

Output là list[HeadingEvent] giữ thứ tự ``(page, reading_order)``.
"""
from __future__ import annotations

__version__ = "1.7.0"

import dataclasses
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Iterable, Sequence

from .layout_index import index_page_numbers
from .structure_labels import (
    match_structure_label,
    requires_companion,
)

# -----------------------------------------------------------------------------
# Whitelist activity names (Lớp 1 — đã xác nhận từ TongHop §6, page 3 test PDF)
# -----------------------------------------------------------------------------

ACTIVITY_NAMES: tuple[str, ...] = (
    "Listen and repeat",
    "Point and say",
    "Listen and chant",
    "Listen and tick",
    "Look and trace",
    "Look, trace and write",
    "Let's talk",
    "Let's sing",
)

# Mapping từ variant bị OCR-corrupt về canonical EN name.
# Đây là known-corruptions observed trong canonical run `latin_PP-OCRv5_mobile_rec`.
_ACTIVITY_OCR_ALIASES: dict[str, str] = {
    "leťs talk": "Let's talk",
    "lets talk": "Let's talk",
    "let's talk": "Let's talk",
    "let’s talk": "Let's talk",
    "leťs sing": "Let's sing",
    "lets sing": "Let's sing",
    "let's sing": "Let's sing",
    "let’s sing": "Let's sing",
    "leťs sing!": "Let's sing",
    "listen and repeat.": "Listen and repeat",
    "listen and repeat": "Listen and repeat",
    "point and say.": "Point and say",
    "point and say": "Point and say",
    "listen and chant.": "Listen and chant",
    "listen and chant": "Listen and chant",
    "listen and tick.": "Listen and tick",
    "listen and tick": "Listen and tick",
    "look and trace.": "Look and trace",
    "look and trace": "Look and trace",
    "look, trace and write.": "Look, trace and write",
    "look, trace and write": "Look, trace and write",
    # page 3 ICONS page in 3-trang PDF in hai heading trên cùng 1 block,
    # nối bằng '/'. Cần tách.
    "look and trace./look, trace and write": "Look and trace",
}

# Folded-section alias table — các variant OCR Việt lỗi dấu trên LỜI NÓI ĐẦU.
# Key = folded ASCII (lower, no diacritics, no space). Value = canonical raw VI
# để rồi map sang ``SECTION_CANONICAL``.
_FOLDED_SECTION_ALIASES: dict[str, str] = {
    "loinoidau": "LỜI NÓI ĐẦU",
    "li noi du": "LỜI NÓI ĐẦU",
    "loi noi dau": "LỜI NÓI ĐẦU",
    "lời nói đầu": "LỜI NÓI ĐẦU",
    "mu luc": "MỤC LỤC",
    "mục lục": "MỤC LỤC",
}

# -----------------------------------------------------------------------------
# Section canonical names (EN) + VI alias map observed trong PDF thực
# -----------------------------------------------------------------------------

SECTION_CANONICAL: dict[str, str] = {
    "ICONS": "icons",
    "LỜI NÓI ĐẦU": "foreword",
    "CONTENTS": "contents",
    "MỤC LỤC": "contents",
    "INTRODUCTION": "introduction",
    "STARTER": "starter",
    "FUN TIME": "fun_time",
    "REVIEW": "review",
    "WORDLIST": "wordlist",
    "GLOSSARY": "glossary",
    "STUDENT'S BOOK": "student_book",
    "WORKBOOK": "workbook",
    "PRONUNCIATION": "pronunciation",
}

#: The section banners that are **not** a generic section but the
#: vocabulary list of the book.
#:
#: ``WORDLIST`` and ``GLOSSARY`` are the two banners that open the
#: back-of-book vocabulary tables: the headword, its transcription, its
#: Vietnamese gloss and the unit it belongs to are printed as a table.
#:
#: They used to be emitted as a plain ``section``, which made three
#: things go wrong at once:
#:
#: * the taxonomy never opened its **vocabulary zone** on those pages
#:   (``content_taxonomy._VOCAB_HEADINGS`` names the classification, not
#:   the section), so every table cell was typed by its text shape
#:   alone and the headwords became ``needs_review``;
#: * the banner closed the container chain like any other section, so
#:   the table had no owner;
#: * the canonical key of the banner was ``sec-glossary``, which the
#:   section scope prefix (``GS-SEC``) claimed — a key that no other
#:   heading could ever use.
#:
#: The banner therefore keeps its **own** classification.  The class
#: router maps it onto ``ex:Section`` (it is a sibling of Review and
#: Story), the taxonomy opens the vocabulary zone on it, and the scope
#: prefix table already carries ``GS-WORDLIST`` / ``GS-GLOSSARY``.
_VOCABULARY_SECTION_CANONICAL: frozenset[str] = frozenset({
    "wordlist",
    "glossary",
})

# -----------------------------------------------------------------------------
# Regex patterns for hierarchical headings
# -----------------------------------------------------------------------------

RE_UNIT = re.compile(r"^\s*(?:Unit|UNIT|Bài\s+học|Đơn\s+vị)\s*(\d{1,2})\s*[.:]?\s*(.*)$")
RE_LESSON = re.compile(r"^\s*(?:Lesson|LESSON|Bài)\s*(\d{1,2})\s*[.:]?\s*(.*)$")
RE_FUN_TIME = re.compile(r"^\s*Fun\s*time\s*(\d{1,2})?\s*$", re.IGNORECASE)
RE_REVIEW = re.compile(r"^\s*Review\s*(\d{1,2})?\s*$", re.IGNORECASE)
RE_STORY = re.compile(r"^\s*Story\s*$", re.IGNORECASE)
RE_SELF_CHECK = re.compile(r"^\s*Self[-\s]*check\s*$", re.IGNORECASE)
#: A Track section banner.
#:
#: The banner carries the number of the song ("Track", "Track 7"), so the
#: numbered form is accepted as well.  The number is *not* used as an
#: identifier — the key of a Track is built from its position (see
#: :func:`track_stable_key`) — but the form must be recognised, or a
#: numbered banner falls through to the mapping stage, which cannot
#: publish it: a Track is **structure** (it needs the ``ex:partOfUnit``
#: and ``ex:belongsTo`` links that only the class router resolves).
RE_TRACK = re.compile(r"^\s*Track(?:\s+\d{1,3})?\s*$", re.IGNORECASE)

#: A unit label printed in the *running head* (the footer band) of a
#: page, e.g. ``"36 Unit 5 - My hobbies"``.  The footer carries the page
#: number and the unit title in one OCR block, so the label has to be
#: searched *inside* the text instead of matching it from the start.
#:
#: The footer is the only place where the unit of a page is stated when
#: the unit's banner ("UNIT 5") sits on a page that was not ingested.
RE_UNIT_IN_RUNNING_HEAD = re.compile(r"\b(?:Unit|UNIT)\s*(\d{1,2})\b")

#: A block whose text ends with the page number is a *running head* (the
#: footer of a textbook page), not a structural heading.  OCR often merges
#: the footer title and its page number into one line — ``"Lesson 1 69"``,
#: ``"74 Review 2"`` — so the page number is the giveaway.
RE_RUNNING_HEAD_WITH_PAGE = re.compile(r"^(?P<label>.*?)\s*[:\-–—]?\s*\d{1,3}$")

#: A unit label at the **start** of a running head, e.g. ``"Unit 19 -
#: Places of interest"`` or ``"62 Unit 19 - Places of interest"``.
#:
#: The label of a running head may carry the page number in front of it
#: (the OCR merged the two) or not (the OCR kept them apart).  Both are
#: accepted, but the label must be the *first* thing the running head
#: says: a body sentence that merely mentions a unit ("Look at Unit 5 on
#: page 12") is not evidence of the unit of the page.
RE_UNIT_LABEL_AT_START = re.compile(
    r"^\s*(?:\d{1,3}\s+)?(?:Unit|UNIT)\s*(\d{1,2})\b"
)

#: A lesson number printed in the running head of a page, e.g. ``"Lesson 1"``
#: in the footer of page 35.  The banner of the lesson ("LESSON 1") is often
#: on a page that was not ingested, so the running head is the only place
#: where the lesson of a page is stated.
RE_LESSON_IN_RUNNING_HEAD = re.compile(r"\b(?:Lesson|LESSON)\s*(\d{1,2})\b")

#: Fraction of the page height below which a block is considered to be in
#: the footer band.  Structural headings sit in the body of the page; the
#: running head is pinned to the bottom margin.  Measured on the real
#: Grade-3 book: body headings are at ratio <= 0.64, every running head is
#: at ratio >= 0.97.
FOOTER_BAND_RATIO = 0.90

#: Fraction of the page height up to which a block still belongs to the
#: *header band* — the region that carries the banner of a unit.
#:
#: The banner of a unit ("UNIT 20") is printed at the very top of the
#: page, in the same two-column layout as the title next to it.  The
#: number of the unit is therefore **not** the next block in reading
#: order: the title comes first, the number sits underneath it.
HEADER_BAND_RATIO = 0.30

#: How far (as a fraction of the page height) the number of a banner may
#: sit from its marker before the two are no longer considered one
#: heading.  The number is part of the *same* banner, so it is close to
#: the marker; the next number further down the page belongs to
#: something else (a numbered item, a page number).
BANNER_NUMBER_MAX_GAP_RATIO = 0.10

#: Height of the page in pixels, used when the block carries no geometry.
_FALLBACK_PAGE_HEIGHT = 1000.0


def track_stable_key(page_number: int, reading_order: int) -> str:
    """Stable key of a "Track" section, derived from its position.

    A book has many Track sections and they all carry the same label, so
    the label cannot identify one.  The position can: it is unique inside
    a book and it does not change when the PDF is re-ingested, because
    the page number and the reading order of the heading line are fixed
    properties of the page.

    The key is shared by the heading detector (which builds the
    ``ClassNode``) and the entity extractor (which builds the
    ``EntitySuggestion``), so the two views of the same Track section
    resolve to the *same* instance instead of two competing ones.
    """
    return f"GS-TRACK-P{int(page_number):04d}-R{int(reading_order):04d}"


# -----------------------------------------------------------------------------
# Data classes
# -----------------------------------------------------------------------------

@dataclass(frozen=True)
class HeadingEvent:
    """Một heading phát hiện được gắn với 1 block trong ``blocks.jsonl``."""

    page_number: int
    block_id: str
    reading_order: int
    classification: str          # "activity" | "section" | "unit" | "lesson" | "fun_time" | "review" | "topic" | "wordlist" | "glossary" | "track" | "story" | "self_check"
    canonical_key: str           # stable ID, vd "act-listen-and-repeat", "sec-icons", "unit-3"
    canonical_label_en: str      # normalized EN title
    canonical_label_vi: str | None  # VI label (nếu phát hiện được)
    stable_key: str              # GS-<…> để downstream mapping
    raw_text: str                # normalized_text nguyên bản từ blocks.jsonl
    cleaned_text: str            # post-clean dùng để match
    confidence: float
    ocr_corrected: bool = False  # True nếu đã đi qua OCR alias table

    def to_dict(self) -> dict:
        return {
            "page_number": self.page_number,
            "block_id": self.block_id,
            "reading_order": self.reading_order,
            "classification": self.classification,
            "canonical_key": self.canonical_key,
            "canonical_label_en": self.canonical_label_en,
            "canonical_label_vi": self.canonical_label_vi,
            "stable_key": self.stable_key,
            "raw_text": self.raw_text,
            "cleaned_text": self.cleaned_text,
            "confidence": self.confidence,
            "ocr_corrected": self.ocr_corrected,
        }


# -----------------------------------------------------------------------------
# Text helpers
# -----------------------------------------------------------------------------

_PUNCT_STRIP = ".,;:!? \t\"'()[]{}<>"

def _strip_punct(text: str) -> str:
    """Trim dấu câu bao quanh; giữ nguyên dấu nặng Việt ở giữa từ."""
    return text.strip().strip(_PUNCT_STRIP)


def _ascii_fold(text: str) -> str:
    """Lowercase + fold diacritics cho mục đích so khớp whitelist.

    Chỉ dùng cho matching — KHÔNG dùng cho output. Original casing giữ nguyên
    bên :attr:`HeadingEvent.raw_text`.
    """
    nfkd = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in nfkd if not unicodedata.combining(c)).strip()


def _strip_diacritics_keep_lookalike(text: str) -> str:
    """Fold diacritics cho VI section matching.

    "LI NÓI ĐU" → "loi noi dau" → nếu so sánh với "LI NÓI ĐẦU" đã fold sẽ match.
    """
    nfkd = unicodedata.normalize("NFKD", text.lower())
    out = "".join(c for c in nfkd if not unicodedata.combining(c))
    # Replace lookalike OCR-confused chars
    out = (
        out.replace("đ", "d").replace("Đ", "D")
        .replace("0", "o")   # OCR '0' ↔ 'o'
        .replace("1", "l")   # OCR '1' ↔ 'l' in words
    )
    return "".join(c for c in out if c.isalnum() or c.isspace()).strip()


# -----------------------------------------------------------------------------
# Slug helper — make stable canonical_key for downstream
# -----------------------------------------------------------------------------

def _slug(text: str, max_words: int = 6) -> str:
    """Lowercase + alnum + single-dash separated. Used in canonical_key."""
    folded = unicodedata.normalize("NFKD", text.lower())
    ascii_only = "".join(c for c in folded if not unicodedata.combining(c))
    cleaned = re.sub(r"[^a-z0-9]+", "-", ascii_only).strip("-")
    return cleaned[:64] or "unknown"


# -----------------------------------------------------------------------------
# Geometry helpers — footer / running-head detection
# -----------------------------------------------------------------------------

def _bbox_rect(block: dict) -> tuple[float, float, float, float] | None:
    """Return ``(x0, y0, x1, y1)`` of a block, or ``None`` when unknown."""
    layout = block.get("layout") or {}
    bbox = layout.get("bbox")
    if not bbox or len(bbox) < 8:
        return None
    try:
        xs = [float(v) for v in bbox[0::2]]
        ys = [float(v) for v in bbox[1::2]]
    except (TypeError, ValueError):
        return None
    if not xs or not ys:
        return None
    return (min(xs), min(ys), max(xs), max(ys))


def _is_footer_block(block: dict, page_height: float) -> bool:
    """True when the block sits in the footer band of the page.

    A textbook running head (``"Lesson 3"`` + the page number) is printed
    in the bottom margin.  Treating it as a heading injects a *second*
    Lesson/Review node for the same unit, which corrupts the hierarchy
    (``ex:orderInUnit`` counts the duplicate) and attaches the footer
    page to the wrong section.

    The test is geometric — the block's vertical position relative to the
    page — and never depends on the book, the unit or the page number.
    """
    rect = _bbox_rect(block)
    if rect is None:
        return False
    if page_height <= 0:
        return False
    return (rect[1] / page_height) >= FOOTER_BAND_RATIO


def _is_running_head_text(
    text: str,
    page_number: int,
    offset: int | None = None,
) -> bool:
    """True when the text is a title glued to the *page's own* number.

    ``"Lesson 1 69"`` on page 69 is a running head: the OCR merged the
    footer title and the page number into one line.  Two conditions must
    hold:

    * the trailing number is the number of the page the block is on, and
    * the title in front of it carries a number of its own ("Lesson 1").

    The second condition is what keeps a genuine heading such as
    "Bài học 5" on page 5 out of the running-head bucket: there the
    trailing number *is* the title's number, not a page number.

    The page number compared against is the **printed** one — the PDF
    index plus the document's page-number offset (see
    :func:`_printed_page_offset`).
    """
    printed = page_number + (offset if offset is not None else 0)
    m = RE_RUNNING_HEAD_WITH_PAGE.match(text.strip())
    if not m:
        return False
    label = m.group("label").strip(" \t:-–—")
    # A pure number ("69") is the page number itself, not a running head.
    if not label:
        return False
    if not re.search(r"\d", label):
        return False
    trailing = re.search(r"(\d{1,3})\s*$", text.strip())
    if trailing is None:
        return False
    return int(trailing.group(1)) == printed


# -----------------------------------------------------------------------------
# Per-block detector
# -----------------------------------------------------------------------------

# Confidence threshold cho heading detection — dưới ngưỡng này, vẫn có thể
# match whitelist ALIAS nhưng flag ``ocr_corrected=True`` để audit.
HEADING_CONF_FLOOR = 0.60

def _detect_one(block: dict) -> list[HeadingEvent]:
    """Xử lý một block JSON từ ``blocks.jsonl``.

    Trả về ``None`` nếu block không phải heading.
    """
    page = int(block.get("page_number", 0))
    block_id = block.get("block_id", "")
    text = (block.get("normalized_text") or block.get("raw_text") or "").strip()
    if not text:
        return []

    layout = block.get("layout", {}) or {}
    reading_order = int(layout.get("reading_order", 0))
    confidence_raw = (block.get("quality") or {}).get("confidence")
    try:
        confidence = float(confidence_raw) if confidence_raw is not None else 0.0
    except (TypeError, ValueError):
        confidence = 0.0

    # Nếu text chứa dấu '/', có thể là 2 heading nối trong cùng 1 block
    # (page 3 ICONS page: "Look and trace./Look, trace and write.").
    # Split & gọi đệ quy → trả về list nhiều HeadingEvent.
    if "/" in text and not text.startswith("http") and len(text) < 120:
        fragments = [f.strip() for f in text.split("/") if f.strip()]
        if len(fragments) > 1:
            sub_block = dict(block)
            sub_block.pop("cleaned_text", None)
            results: list[HeadingEvent] = []
            for idx, frag in enumerate(fragments):
                sub = dict(sub_block)
                sub["normalized_text"] = frag
                sub["raw_text"] = frag
                sub["block_id"] = f"{block_id}/frag{idx + 1}"
                results.extend(_detect_one(sub))
            if results:
                return results


    cleaned_text = _strip_punct(text)
    cleaned_lower = cleaned_text.lower()

    # ---------------------------------------------------------------------
    # Priority 1: Activity whitelist — khớp case-insensitive canonical hoặc
    # OCR alias. Nếu đi qua alias table, flag ocr_corrected=True.
    # ---------------------------------------------------------------------
    activity_match = _ACTIVITY_OCR_ALIASES.get(cleaned_lower)
    if activity_match is None:
        # strip dấu câu + khớp canonical
        for canonical in ACTIVITY_NAMES:
            c_norm = canonical.strip().rstrip(".!").lower()
            if cleaned_lower == c_norm or cleaned_lower == c_norm + ".":
                activity_match = canonical
                break
            # also tolerate missing comma in "Look, trace and write"
            no_comma = c_norm.replace(",", "")
            if cleaned_lower == no_comma or cleaned_lower == no_comma + ".":
                activity_match = canonical
                break

    if activity_match is not None:
        return [HeadingEvent(
            page_number=page,
            block_id=block_id,
            reading_order=reading_order,
            classification="activity",
            canonical_key=f"act-{_slug(activity_match)}",
            canonical_label_en=activity_match,
            canonical_label_vi=_vi_label_for_activity(activity_match),
            stable_key=f"GS-ACT-{_slug(activity_match).upper().replace('-', '-')}",
            raw_text=text,
            cleaned_text=cleaned_text,
            confidence=confidence,
            ocr_corrected=cleaned_lower not in {n.lower() for n in ACTIVITY_NAMES},
        )]

    # ---------------------------------------------------------------------
    # Priority 2: Section (uppercase canonical or VI alias)
    # ---------------------------------------------------------------------
    # Direct match trên SECTION_CANONICAL giữ exact string (case-sensitive)
    if text in SECTION_CANONICAL:
        canonical_en = SECTION_CANONICAL[text]
        return [_section_event(
            page, block_id, reading_order, text, cleaned_text,
            canonical_en, confidence, ocr_corrected=False,
        )]
    # OCR-folded match cho VI section names
    folded = _strip_diacritics_keep_lookalike(text).lower()
    for sec_raw, canonical_en in SECTION_CANONICAL.items():
        if any(ord(c) > 127 for c in sec_raw):
            folded_sec = _strip_diacritics_keep_lookalike(sec_raw).lower()
            if folded == folded_sec:
                return [_section_event(
                    page, block_id, reading_order, text, cleaned_text,
                    canonical_en, confidence, ocr_corrected=True,
                    canonical_label_vi=sec_raw,
                )]

    # OCR-folded-section alias table: variant mất dấu + mất vài ký tự.
    folded_nospace = folded.replace(" ", "")
    for alias_folded, canon_vi in _FOLDED_SECTION_ALIASES.items():
        if folded == alias_folded or folded_nospace == alias_folded.replace(" ", ""):
            canonical_en = SECTION_CANONICAL.get(canon_vi)
            if canonical_en is None:
                continue
            return [_section_event(
                page, block_id, reading_order, text, cleaned_text,
                canonical_en, confidence, ocr_corrected=True,
                canonical_label_vi=canon_vi,
            )]

    # ---------------------------------------------------------------------
    # Priority 3: Unit
    # ---------------------------------------------------------------------
    m = RE_UNIT.match(cleaned_text)
    if m and confidence >= HEADING_CONF_FLOOR:
        num = m.group(1)
        rest = m.group(2).strip()
        return [HeadingEvent(
            page_number=page,
            block_id=block_id,
            reading_order=reading_order,
            classification="unit",
            canonical_key=f"unit-{num}",
            canonical_label_en=f"Unit {num}",
            canonical_label_vi=f"Đơn vị {num}" if rest == "" else None,
            stable_key=f"GS-UNIT-{num}",
            raw_text=text,
            cleaned_text=cleaned_text,
            confidence=confidence,
            ocr_corrected=False,
        )]

    # ---------------------------------------------------------------------
    # Priority 4: Lesson
    # ---------------------------------------------------------------------
    m = RE_LESSON.match(cleaned_text)
    if m and confidence >= HEADING_CONF_FLOOR:
        num = m.group(1)
        return [HeadingEvent(
            page_number=page,
            block_id=block_id,
            reading_order=reading_order,
            classification="lesson",
            canonical_key=f"lesson-{num}",
            canonical_label_en=f"Lesson {num}",
            canonical_label_vi=f"Bài {num}",
            stable_key=f"GS-LESSON-{num}",
            raw_text=text,
            cleaned_text=cleaned_text,
            confidence=confidence,
            ocr_corrected=False,
        )]

    # ---------------------------------------------------------------------
    # Priority 5: Fun time / Review / Story / Self-check
    # ---------------------------------------------------------------------
    if RE_FUN_TIME.match(cleaned_text):
        return [_simple_section_event(
            page, block_id, reading_order, text, cleaned_text, "fun_time", confidence
        )]
    if RE_REVIEW.match(cleaned_text):
        return [_simple_section_event(
            page, block_id, reading_order, text, cleaned_text, "review", confidence
        )]
    if RE_STORY.match(cleaned_text):
        return [_simple_section_event(
            page, block_id, reading_order, text, cleaned_text, "story", confidence
        )]
    if RE_SELF_CHECK.match(cleaned_text):
        return [_simple_section_event(
            page, block_id, reading_order, text, cleaned_text, "self_check", confidence
        )]
    if RE_TRACK.match(cleaned_text):
        # Every "Track" heading in a book is a *different* track section
        # (Track 1, Track 2, …).  A key built from the text alone gives all
        # of them the same key, so the linking step collapses them into a
        # single instance and 11 sections silently disappear.
        #
        # The key is therefore built from the *position* of the heading,
        # which is unique inside a book and stable across re-ingests of
        # the same PDF.  The track *number* printed next to the word is
        # unreliable — the OCR of the real book reads it as "99" where
        # the printed value is a small circled digit — so it is not used
        # as an identifier nor as the label.
        sk = track_stable_key(page, reading_order)
        return [HeadingEvent(
            page_number=page,
            block_id=block_id,
            reading_order=reading_order,
            classification="track",
            canonical_key=sk.lower(),
            canonical_label_en="Track",
            canonical_label_vi=None,
            stable_key=sk,
            raw_text=text,
            cleaned_text=cleaned_text,
            confidence=confidence,
            ocr_corrected=False,
        )]

    # No heading match
    return []


def _section_event(
    page: int,
    block_id: str,
    reading_order: int,
    text: str,
    cleaned_text: str,
    canonical_en: str,
    confidence: float,
    *,
    ocr_corrected: bool,
    canonical_label_vi: str | None = None,
) -> HeadingEvent:
    """Build the heading event of a ``SECTION_CANONICAL`` banner.

    A banner whose canonical label is a **vocabulary list**
    (``WORDLIST`` / ``GLOSSARY``) keeps its own classification, because
    the taxonomy opens its vocabulary zone on that classification — not
    on the generic ``section``.  Every other banner stays a
    ``section``.

    The canonical key follows the classification as well, so the key of
    the vocabulary banner is ``glossary-glossary`` and not
    ``sec-glossary``: the scope-prefix table keys the instance by
    ``GS-WORDLIST`` / ``GS-GLOSSARY``, and a key that does not start
    with the prefix is left unscoped (and would collapse the two
    banners of a book into one instance).
    """
    if canonical_en in _VOCABULARY_SECTION_CANONICAL:
        classification = canonical_en
        canonical_key = f"{canonical_en}-{_slug(canonical_en)}"
        stable_key = f"GS-{canonical_en.upper()}-{_slug(canonical_en).upper()}"
    else:
        classification = "section"
        canonical_key = f"sec-{_slug(canonical_en)}"
        stable_key = f"GS-SEC-{_slug(canonical_en).upper()}"
    label_vi = canonical_label_vi
    if label_vi is None and any(ord(c) > 127 for c in text):
        label_vi = text
    return HeadingEvent(
        page_number=page,
        block_id=block_id,
        reading_order=reading_order,
        classification=classification,
        canonical_key=canonical_key,
        canonical_label_en=canonical_en.replace("_", " ").title(),
        canonical_label_vi=label_vi,
        stable_key=stable_key,
        raw_text=text,
        cleaned_text=cleaned_text,
        confidence=confidence,
        ocr_corrected=ocr_corrected,
    )


def _simple_section_event(
    page: int,
    block_id: str,
    reading_order: int,
    text: str,
    cleaned_text: str,
    kind: str,
    confidence: float,
) -> HeadingEvent:
    return HeadingEvent(
        page_number=page,
        block_id=block_id,
        reading_order=reading_order,
        classification=kind,
        canonical_key=f"{kind}-{_slug(cleaned_text)}",
        canonical_label_en=cleaned_text.title(),
        canonical_label_vi=None,
        stable_key=f"GS-{kind.upper().replace('_', '-')}-{_slug(cleaned_text).upper()}",
        raw_text=text,
        cleaned_text=cleaned_text,
        confidence=confidence,
        ocr_corrected=False,
    )


def _detect_tolerated(
    block: dict,
    page_blocks: list[dict],
) -> list[HeadingEvent]:
    """Recognise a structural label whose text the OCR corrupted.

    The exact matchers of :func:`_detect_one` only accept a label that
    was read perfectly ("Lesson 1").  A real OCR run mangles it
    ("Lcsson1", "Lasson 3"), and the mangled text is no heading — so
    the Lesson that owns the Track and the Activity of the page does not
    exist, the Track becomes an orphan and the page loses its content.

    The tolerated matcher accepts a text that is within a small edit
    distance of a structural keyword **and** that carries corroborating
    evidence:

    * a Unit / Lesson banner prints its number;
    * a Track is printed on the same visual row as the activity it
      belongs to (a song always comes with its activity label).

    A vocabulary entry that happens to be one character away from a
    keyword ("truck", "lemon") carries neither, so it is not turned
    into a heading.
    """
    text = (block.get("normalized_text") or block.get("raw_text") or "").strip()
    if not text:
        return []
    label = match_structure_label(text)
    if label is None:
        return []

    if requires_companion(label.classification):
        if not _has_activity_companion(block, page_blocks):
            return []

    page = int(block.get("page_number", 0))
    block_id = str(block.get("block_id", ""))
    layout = block.get("layout", {}) or {}
    reading_order = int(layout.get("reading_order", 0))
    try:
        confidence = float((block.get("quality") or {}).get("confidence") or 0.0)
    except (TypeError, ValueError):
        confidence = 0.0
    # The same floor as the exact matchers: a block the OCR itself
    # flagged as unreliable is not turned into a heading, however close
    # its text is to a structural keyword.
    if confidence < HEADING_CONF_FLOOR:
        return []
    cleaned = _strip_punct(text)

    if label.classification == "unit":
        number = label.number
        if number is None:
            return []
        return [HeadingEvent(
            page_number=page,
            block_id=block_id,
            reading_order=reading_order,
            classification="unit",
            canonical_key=f"unit-{number}",
            canonical_label_en=f"Unit {number}",
            canonical_label_vi=None,
            stable_key=f"GS-UNIT-{number}",
            raw_text=text,
            cleaned_text=cleaned,
            confidence=confidence,
            ocr_corrected=True,
        )]

    if label.classification == "lesson":
        number = label.number
        if number is None:
            return []
        return [HeadingEvent(
            page_number=page,
            block_id=block_id,
            reading_order=reading_order,
            classification="lesson",
            canonical_key=f"lesson-{number}",
            canonical_label_en=f"Lesson {number}",
            canonical_label_vi=None,
            stable_key=f"GS-LESSON-{number}",
            raw_text=text,
            cleaned_text=cleaned,
            confidence=confidence,
            ocr_corrected=True,
        )]

    if label.classification == "track":
        # The key is built from the position (see ``track_stable_key``),
        # so it is unique inside the book and stable across re-ingests.
        sk = track_stable_key(page, reading_order)
        return [HeadingEvent(
            page_number=page,
            block_id=block_id,
            reading_order=reading_order,
            classification="track",
            canonical_key=sk.lower(),
            canonical_label_en="Track",
            canonical_label_vi=None,
            stable_key=sk,
            raw_text=text,
            cleaned_text=cleaned,
            confidence=confidence,
            ocr_corrected=True,
        )]

    # The remaining labels are sections (Review, Fun time, Self-check …).
    return [_simple_section_event(
        page,
        block_id,
        reading_order,
        text,
        cleaned,
        label.classification,
        confidence,
    )]


def _has_activity_companion(block: dict, page_blocks: list[dict]) -> bool:
    """True when an activity label is printed on the same visual row.

    A Track (a song) is always printed next to the activity it belongs
    to ("Listen and chant", "Let's sing!").  A vocabulary entry that
    merely resembles the word "track" ("truck") is printed in the body
    of the text and shares its row with ordinary sentences.
    """
    rect = _bbox_rect(block)
    if rect is None:
        return False
    for other in page_blocks:
        if other is block:
            continue
        other_rect = _bbox_rect(other)
        if other_rect is None:
            continue
        # Same row: the vertical spans overlap.
        if min(rect[3], other_rect[3]) - max(rect[1], other_rect[1]) <= 0:
            continue
        text = (other.get("normalized_text") or other.get("raw_text") or "").strip()
        if not text:
            continue
        folded = text.lower().strip(" .!")
        if folded in {name.lower() for name in ACTIVITY_NAMES}:
            return True
        if _ACTIVITY_OCR_ALIASES.get(folded) is not None:
            return True
        if RE_TRACK.match(text) or RE_LESSON.match(text):
            return True
    return False


def _vi_label_for_activity(en_label: str) -> str | None:
    """Tra từ điển EN→VI cho 8 whitelist activity (theo TongHop page 2)."""
    table = {
        "Listen and repeat": "Nghe và nhắc lại",
        "Point and say": "Chỉ và nói",
        "Listen and chant": "Nghe và đọc theo nhịp",
        "Listen and tick": "Nghe và đánh dấu",
        "Look and trace": "Nhìn và tô",
        "Look, trace and write": "Nhìn, tô và viết",
        "Let's talk": "Chúng ta nói",
        "Let's sing": "Chúng ta hát",
    }
    return table.get(en_label)


# -----------------------------------------------------------------------------
# Top-level API
# -----------------------------------------------------------------------------

#: A structural marker that OCR often splits from its number:
#: ``UNIT`` on one line and ``10`` on the next.
_BARE_MARKER_RE = re.compile(r"^\s*(unit|lesson)\s*[.:]?\s*$", re.IGNORECASE)


def _join_split_markers(blocks: list[dict]) -> list[dict]:
    """Join a bare structural marker with the number block that belongs to it.

    OCR frequently emits ``UNIT`` and ``10`` as two separate blocks.  The
    number alone carries no meaning, so the two blocks are joined into a
    single ``UNIT 10`` heading before detection runs.  Without this the
    hierarchy has no ``Unit`` node and every Lesson/Activity violates
    the ``ex:partOfUnit`` shape.

    The join is **geometric**, not positional:

    * the marker and the number must be on the same page;
    * the number must sit in the *header band* (the banner of a unit is
      printed at the top of the page);
    * the number must be *close* to the marker — the vertical gap
      between the two must be small, so the next number further down the
      page (a numbered item, a page number) is not swallowed;
    * the number must be in the *same column* as the marker.

    The positional rule ("the very next block is the number") is kept as
    the first candidate, because a banner printed on one line
    (``UNIT 10``) puts the number directly next to the marker.  Only when
    that fails does the geometric search look further down the header
    band: on the real Grade-5 book the banner of page 65 reads
    ``UNIT`` / ``our summer`` / ``20`` / ``holidays``, so the number is
    two blocks away — the title of the unit comes between the marker and
    its number.

    Nothing here is book-specific: no unit number, title or page is
    hard-coded.
    """
    out: list[dict] = []
    index = 0
    blocks = list(blocks)
    heights = _page_heights(blocks)
    while index < len(blocks):
        block = blocks[index]
        text = (
            block.get("normalized_text") or block.get("raw_text") or ""
        ).strip()
        marker = _BARE_MARKER_RE.match(text)
        nxt = blocks[index + 1] if index + 1 < len(blocks) else None
        if marker and nxt is not None and _same_page(block, nxt):
            nxt_text = (
                nxt.get("normalized_text") or nxt.get("raw_text") or ""
            ).strip()
            # A bare number directly after the marker completes it — but
            # only when it really belongs to the banner: same column,
            # header band, close to the marker.  A numbered item further
            # down the page is not the number of the unit.
            if (
                re.fullmatch(r"\d{1,2}", nxt_text)
                and _number_belongs_to_banner(
                    nxt,
                    block,
                    heights.get(int(block.get("page_number", 0) or 0), 0.0),
                )
            ):
                out.append(_merge_marker_and_number(block, nxt, text, nxt_text))
                index += 2
                continue
            # The number is further down the header band: look for it.
            partner = _find_banner_number(
                blocks,
                index + 1,
                page=int(block.get("page_number", 0) or 0),
                page_height=heights.get(int(block.get("page_number", 0) or 0), 0.0),
                marker_rect=_bbox_rect(block),
            )
            if partner is not None:
                partner_index, partner_text = partner
                out.append(
                    _merge_marker_and_number(
                        block,
                        blocks[partner_index],
                        text,
                        partner_text,
                    )
                )
                # The blocks between the marker and the number are part of
                # the banner (the title of the unit): they are consumed
                # with it, so they cannot be read as headings themselves.
                index = partner_index + 1
                continue
        out.append(block)
        index += 1
    return out


def _same_page(a: dict, b: dict) -> bool:
    """True when two blocks belong to the same page."""
    return (
        int(a.get("page_number", 0) or 0) == int(b.get("page_number", 0) or 0)
    )


def _merge_marker_and_number(
    marker_block: dict,
    number_block: dict,
    marker_text: str,
    number_text: str,
) -> dict:
    """Build one block out of a banner marker and its number.

    The geometry of the two boxes is merged, so the joined heading still
    points at the right place on the page — and stays out of the footer
    band when the banner is printed at the top.
    """
    merged = dict(marker_block)
    merged["normalized_text"] = f"{marker_text.strip()} {number_text.strip()}"
    merged["raw_text"] = merged["normalized_text"]
    merged["_merged_from"] = [
        marker_block.get("block_id", ""),
        number_block.get("block_id", ""),
    ]
    m_rect = _bbox_rect(marker_block)
    n_rect = _bbox_rect(number_block)
    if m_rect and n_rect:
        layout = dict(marker_block.get("layout") or {})
        layout["bbox"] = [
            min(m_rect[0], n_rect[0]),
            min(m_rect[1], n_rect[1]),
            max(m_rect[2], n_rect[2]),
            max(m_rect[3], n_rect[3]),
        ]
        merged["layout"] = layout
    return merged


def _number_belongs_to_banner(
    number_block: dict,
    marker_block: dict,
    page_height: float,
) -> bool:
    """True when a bare number is the number of the banner marker.

    The number belongs to the banner when it sits in the **header
    band**, in the **same column** as the marker and **close** to it.
    A numbered item further down the page (a list, an exercise) is in
    the same column too — only the distance tells the two apart.
    """
    if not page_height:
        # Without a known page height the geometry cannot be judged, so
        # the positional rule (the next block is the number) is kept.
        return True
    n_rect = _bbox_rect(number_block)
    m_rect = _bbox_rect(marker_block)
    if n_rect is None:
        return False
    if n_rect[1] / page_height > HEADER_BAND_RATIO:
        return False
    if m_rect is None:
        return True
    # Same column: the boxes overlap horizontally.
    if n_rect[2] < m_rect[0] or n_rect[0] > m_rect[2]:
        return False
    gap = max(0.0, n_rect[1] - m_rect[3])
    return gap <= page_height * BANNER_NUMBER_MAX_GAP_RATIO


def _find_banner_number(
    blocks: list[dict],
    start: int,
    *,
    page: int,
    page_height: float,
    marker_rect: tuple[float, float, float, float] | None = None,
) -> tuple[int, str] | None:
    """Find the number that completes a banner marker.

    The number must be on the same page, inside the header band, in the
    same column as the marker, and close to it vertically.  Returns the
    index and the text of the number, or ``None``.
    """
    if not page_height:
        return None
    if marker_rect is None:
        for candidate in blocks[start - 1::-1]:
            if _same_page(candidate, {"page_number": page}):
                marker_rect = _bbox_rect(candidate)
                break
    max_gap = page_height * BANNER_NUMBER_MAX_GAP_RATIO
    for index in range(start, len(blocks)):
        block = blocks[index]
        if not _same_page(block, {"page_number": page}):
            return None
        text = (
            block.get("normalized_text") or block.get("raw_text") or ""
        ).strip()
        if not re.fullmatch(r"\d{1,2}", text):
            continue
        rect = _bbox_rect(block)
        if rect is None:
            continue
        # Inside the header band?
        if rect[1] / page_height > HEADER_BAND_RATIO:
            return None
        if marker_rect is not None:
            # Same column: the boxes overlap horizontally.
            if rect[2] < marker_rect[0] or rect[0] > marker_rect[2]:
                continue
            # Close enough: the number belongs to the banner, not to
            # some numbered item further down the page.
            gap = max(0.0, rect[1] - marker_rect[3])
            if gap > max_gap:
                continue
        return index, text
    return None


def _page_heights(blocks: list[dict]) -> dict[int, float]:
    """Map page number -> the height of the page, in pixels.

    The height is taken from the record itself when the writer stored it
    (``layout.page_height``): only the real page height says where the
    bottom margin is.  The *content extent* — the lowest ``y`` reached by
    any block — is a poor substitute, because a page whose text stops
    early (the last page of a chapter, a page with a single line) would
    then put its own body content in the "footer band" and lose its
    headings.

    When no page height is known, the content extent of the whole
    document is used as a best effort.  It is only an estimate, so the
    caller must not treat a block as a footer on that basis alone.
    """
    explicit: dict[int, float] = {}
    extent: dict[int, float] = {}
    for block in blocks:
        page = int(block.get("page_number", 0) or 0)
        layout = block.get("layout") or {}
        try:
            height = float(layout.get("page_height") or 0.0)
        except (TypeError, ValueError):
            height = 0.0
        if height > 0:
            explicit[page] = max(explicit.get(page, 0.0), height)
        rect = _bbox_rect(block)
        if rect is not None and rect[3] > extent.get(page, 0.0):
            extent[page] = rect[3]
    if explicit:
        return explicit
    if not extent:
        return {}
    # Best effort: the page that reaches furthest down defines the page.
    tallest = max(extent.values())
    return {page: max(height, tallest) for page, height in extent.items()}


def detect_headings(blocks: Iterable[dict]) -> list[HeadingEvent]:
    """Quét cả ``blocks.jsonl`` và trả về list heading events.

    Tham số:
        blocks: iterable các dict block từ ``blocks.jsonl`` (mỗi dòng 1 object).

    Trả về:
        list[HeadingEvent] đã sắp theo ``(page_number, reading_order)``.
    """
    events, _context = detect_headings_with_context(blocks)
    return events


def detect_headings_with_context(
    blocks: Iterable[dict],
) -> tuple[list[HeadingEvent], dict[int, int | None]]:
    """Detect the headings **and** the unit each page belongs to.

    The unit context is a separate result because the entity extractor
    needs it: a vocabulary word printed on a page whose heading is on an
    *earlier* page still belongs to that page's unit, and attaching it to
    a node of another unit would state a hierarchy the book does not
    have.

    Returns:
        ``(events, context)`` where ``context`` maps a page number to
        the unit number of that page (``None`` when the source does not
        state it).
    """
    raw: list[HeadingEvent] = []
    block_list = list(blocks)
    heights = _page_heights(block_list)
    offset = _printed_page_offset(block_list)
    # A table-of-contents page ("Book map") lays its content out as a
    # grid: one row per unit, one column per strand and a column of
    # page references.  Its cells are *not* headings — the cell "Unit"
    # and the cell "1" below it used to be joined into the heading
    # "Unit 1", which invented a unit, inverted the hierarchy and made
    # the real lessons of the book orphans.
    #
    # The page is recognised by its **layout** (see
    # :mod:`src.structure.layout_index`), so the rule holds for every
    # book, grade and volume without naming any of them.
    index_pages = index_page_numbers(block_list)  # refined with semantic column evidence below
    # Blocks per page — the OCR-tolerant matcher needs to know whether a
    # corrupted label stands next to the activity it belongs to.
    blocks_by_page: dict[int, list[dict]] = {}
    for b in block_list:
        blocks_by_page.setdefault(int(b.get("page_number", 0) or 0), []).append(b)
    from .source_zone_guard_v3 import (
        book_map_pages, wordlist_zone_pages, false_unit_inside_lesson,
    )
    # An exercise grid can resemble an index geometrically. Only a page
    # with actual index column headings is suppressed; semantic evidence
    # also recovers a book-map page whose OCR geometry was unreliable.
    semantic_index=book_map_pages(block_list)
    index_pages=(index_pages & semantic_index) | semantic_index
    wordlist_pages=wordlist_zone_pages(block_list)

    for b in _join_split_markers(block_list):
        # A running head in the bottom margin is *not* a structural
        # heading.  It repeats the title of the section the page belongs
        # to, so accepting it would create a second Lesson/Review node
        # for the same unit and corrupt the ordering of the hierarchy.
        page = int(b.get("page_number", 0) or 0)
        if page in index_pages:
            continue
        height = heights.get(page, 0.0)
        text = (b.get("normalized_text") or b.get("raw_text") or "").strip()
        if height and _is_footer_block(b, height):
            continue
        if _is_running_head_text(text, page, offset):
            continue
        if page in wordlist_pages and text.casefold().strip(" :") != "wordlist":
            continue
        if false_unit_inside_lesson(b, blocks_by_page.get(page, [])):
            continue
        events_for_block = _detect_one(b)
        if not events_for_block:
            events_for_block = _detect_tolerated(
                b,
                blocks_by_page.get(page, []),
            )
        for ev in events_for_block:
            raw.append(ev)
    raw.sort(key=lambda e: (e.page_number, e.reading_order))

    # --- Lớp 1: đơn vị bài học phải có phạm vi (scope) ---------------
    raw, context = _apply_unit_scope(raw, block_list)
    return raw, context


# -----------------------------------------------------------------------------
# Unit scope — mỗi Lesson / Activity / Review thuộc *một* Unit
# -----------------------------------------------------------------------------

def _running_head_unit_number(text: str, page_number: int) -> int | None:
    """Return the unit number stated in the running head of a page.

    A textbook page ends with a running head that repeats the title of
    the unit it belongs to::

        "36 Unit 5 - My hobbies"
        "68 Unit 10 – Break time activities"
        "Unit 19 - Places of interest"

    The unit's *banner* ("UNIT 5") usually sits on the first page of
    the unit.  When that page is not part of the ingested range, the
    running head is the only place where the unit of a page is stated,
    so it is used to recover the unit context.

    The unit label must be the **first** thing the running head says.
    The OCR does not always merge the page number into the running
    head: on the real Grade-5 book the footer of page 61 reads
    ``"Unit 19 - Places of interest"`` with the page number in a
    *separate* block, so requiring the number in front of the label
    lost the unit of every such page — and with it the whole hierarchy
    of the range.

    The caller is responsible for checking that the block really sits
    in the running-head band; this function only reads the label.
    """
    m = RE_UNIT_LABEL_AT_START.match(text)
    if not m:
        return None
    return int(m.group(1))


def _printed_page_offset(block_list: list[dict]) -> int | None:
    """The offset between the *printed* page number and the PDF page index.

    A textbook page prints its own number in the footer, but that number
    is the number of the **printed** page, which is not the index of the
    page in the PDF: a book with front matter (a cover, a preface)
    shifts every printed number by a constant.

    The offset is therefore *derived from the document*, not assumed:
    the standalone number block of the running head states the printed
    number of its own page, so the difference between the two is the
    offset.  When several pages disagree, the majority wins; when no
    page states its number, there is no offset to apply.

    This is what lets a running head be recognised when the OCR merges
    the page number into it ("62 Unit 19 - ..." on the 63rd page of the
    PDF) and when it keeps them apart ("Unit 19 - ..." plus a separate
    number block).
    """
    heights = _page_heights(block_list)
    counts: dict[int, int] = {}
    for block in block_list:
        page = int(block.get("page_number", 0) or 0)
        height = heights.get(page, 0.0)
        if not height or not _is_footer_block(block, height):
            continue
        text = (
            block.get("normalized_text") or block.get("raw_text") or ""
        ).strip()
        m = re.fullmatch(r"\d{1,3}", text)
        if not m:
            continue
        offset = int(text) - page
        counts[offset] = counts.get(offset, 0) + 1
    if not counts:
        return None
    return max(counts.items(), key=lambda kv: (kv[1], -abs(kv[0])))[0]


def _split_running_head(text: str, printed: int | None) -> str | None:
    """Split a running head into its **label**, using the printed number.

    A running head is ``<label> <page number>``.  The OCR merges the two
    ("Lesson 1 59"), keeps them apart ("Unit 19 - Places of interest"
    plus a separate "60"), or puts the number in front of the label
    ("62 Unit 19 - Places of interest").

    The page number is the part that equals the **printed** number of
    the page, so the split is decided by the document, not by a guess:
    every suffix (and the leading number) that equals the printed
    number is tried, and the remaining text is the label.

    A number in front of the label that is **not** the printed number
    of the page means the block is not this page's running head: the
    function returns ``None`` in that case, so a footer that names
    another page states nothing.

    Returns ``None`` when the text is empty or is not a running head.
    """
    stripped = text.strip()
    if not stripped:
        return None
    label = stripped
    if printed is not None:
        # The page number at the **end** of the running head.
        for width in (1, 2, 3):
            if len(label) <= width:
                continue
            head, tail = label[:-width], label[-width:]
            if not tail.isdigit() or int(tail) != printed:
                continue
            candidate = head.strip(" \t:-–—")
            if candidate:
                label = candidate
                break
        # The page number at the **start** of the running head.
        leading = re.match(r"^(\d{1,3})\s+(\S.*)$", label)
        if leading:
            if int(leading.group(1)) != printed:
                # The block names another page — it is not this page's
                # running head, so it states nothing.
                return None
            label = leading.group(2)
    return label.strip(" \t:-–—") or None


def _running_head_unit_number_in_footer(
    text: str,
    page_number: int,
    offset: int | None = None,
) -> int | None:
    """The unit number of a page, read from its running head.

    The unit label must be the **first** thing the running head says.
    The OCR does not always merge the page number into the running
    head: on the real Grade-5 book the footer of page 61 reads
    ``"Unit 19 - Places of interest"`` with the page number in a
    *separate* block, so demanding the number in front of the label
    lost the unit of every such page — and with it the whole hierarchy
    of the range.

    When the running head *does* carry a page number, that number
    must be the **printed** number of the page itself: a footer that
    names another page is not this page's running head.  The printed
    number is the PDF index plus the document's page-number offset
    (see :func:`_printed_page_offset`).

    The caller checks that the block really sits in the running-head
    band; this function only reads the label.
    """
    printed = page_number + (offset if offset is not None else 0)
    label = _split_running_head(text, printed)
    if not label:
        return None
    m = RE_UNIT_LABEL_AT_START.match(label)
    if not m:
        return None
    return int(m.group(1))


def _unit_evidence_by_page(
    block_list: list[dict],
    events: list[HeadingEvent],
) -> tuple[dict[int, int], set[int]]:
    """Map ``page -> unit number`` stated by the page itself.

    Two independent sources are used:

    * the unit banner ("UNIT 5"), which is a real heading event;
    * the running head of the page ("36 Unit 5 - My hobbies").

    The banner wins when both are present on the same page.

    The second return value holds the pages whose unit is stated by a
    *banner*.  A banner page is the **first page of the unit**, so the
    page before it belongs to the previous unit — the difference
    matters when the unit context is extended backwards (see
    :func:`_extend_unit_context_backwards`).
    """
    evidence: dict[int, int] = {}
    banner_pages: set[int] = set()
    for ev in events:
        if ev.classification != "unit":
            continue
        num = _heading_number(ev)
        if num is not None:
            evidence.setdefault(ev.page_number, num)
            banner_pages.add(ev.page_number)

    heights = _page_heights(block_list)
    offset = _printed_page_offset(block_list)
    for block in block_list:
        page = int(block.get("page_number", 0) or 0)
        if page in evidence:
            continue
        text = (block.get("normalized_text") or block.get("raw_text") or "").strip()
        height = heights.get(page, 0.0)
        # The running head of the page names the unit it belongs to.
        # It sits in the bottom margin; a body sentence that mentions a
        # unit ("Look at Unit 5 on page 12") is not evidence.
        if height and _is_footer_block(block, height):
            num = _running_head_unit_number_in_footer(text, page, offset)
            if num is not None:
                evidence[page] = num
                continue

        # A *banner* ("UNIT 20") names the unit as well.  It sits in the
        # header band, at the top of the page — and the OCR often splits
        # it into the marker and the number, with the title of the unit
        # in between.  The banner join (``_join_split_markers``) has
        # already put the two back together, so the joined text is what
        # is matched here.
        #
        # The banner must sit in the **header band**: a body sentence
        # that mentions a unit ("Look at Unit 5 on page 12") is not a
        # banner and must not state the unit of the page.
        if height and _in_header_band(block, height):
            num = _banner_unit_number(text)
            if num is not None:
                evidence[page] = num
    return evidence, banner_pages


def _in_header_band(block: dict, page_height: float) -> bool:
    """True when the block sits in the header band of the page."""
    if not page_height:
        return False
    rect = _bbox_rect(block)
    if rect is None:
        return False
    return (rect[1] / page_height) <= HEADER_BAND_RATIO


def _banner_unit_number(text: str) -> int | None:
    """The unit number of a unit banner ("UNIT 20", "Unit 20 - Title").

    A banner is a *heading* in the body of the page, so it is matched
    by its label — not by the running-head rule, which requires the
    label to be inside the footer band.
    """
    m = RE_UNIT_LABEL_AT_START.match(text)
    if not m:
        return None
    return int(m.group(1))


def _running_head_lesson_number(text: str, printed: int | None = None) -> int | None:
    """Return the lesson number stated in the running head of a page.

    The banner of a lesson ("LESSON 2") is printed on the first page of
    the lesson; the running head ("Lesson 2") repeats it on every page
    of the lesson.  When the banner page is outside the ingested range,
    the running head is the only place where the lesson of a page is
    stated.

    The page number of the running head is stripped first (see
    :func:`_split_running_head`), so "Lesson 261" — the OCR merged the
    lesson number and the page number — is read as lesson 2 and not as
    lesson 261.
    """
    label = _split_running_head(text, printed)
    if not label:
        return None
    m = RE_LESSON_IN_RUNNING_HEAD.search(label)
    if not m:
        return None
    return int(m.group(1))


def _lesson_evidence_by_page(
    block_list: list[dict],
    events: list[HeadingEvent],
) -> dict[int, int]:
    """Map ``page -> lesson number`` stated by the page itself.

    The banner ("LESSON 2") wins over the running head ("Lesson 2"), and
    the running head is only read from a block that really sits in the
    footer band — body text that happens to mention a lesson ("Look at
    Lesson 3 on page 5") must not be taken for the lesson of the page.
    """
    evidence: dict[int, int] = {}
    for ev in events:
        if ev.classification != "lesson":
            continue
        num = _heading_number(ev)
        if num is not None:
            evidence.setdefault(ev.page_number, num)

    heights = _page_heights(block_list)
    offset = _printed_page_offset(block_list)
    for block in block_list:
        page = int(block.get("page_number", 0) or 0)
        if page in evidence:
            continue
        height = heights.get(page, 0.0)
        if not height or not _is_footer_block(block, height):
            continue
        text = (block.get("normalized_text") or block.get("raw_text") or "").strip()
        printed = page + (offset if offset is not None else 0)
        num = _running_head_lesson_number(text, printed)
        if num is not None:
            evidence.setdefault(page, num)
    return evidence


def _extend_unit_context_backwards(
    pages: list[int],
    context: dict[int, int | None],
    evidence: dict[int, int],
    banner_pages: set[int],
    lesson_evidence: dict[int, int],
) -> None:
    """Attach the pages that precede a unit's first evidence to that unit.

    A unit occupies one contiguous run of pages and its lessons are
    printed in ascending order, so a page that states a lesson number
    *not greater* than the lesson of the page where the unit is named
    belongs to that unit: the unit's earlier lessons are printed on the
    pages before it.  The walk stops at the first page that states
    another unit or a later lesson.

    The rule only applies to a unit that is named by a **running head**.
    A page that carries the unit's banner ("UNIT 5") is the unit's first
    page, so the page before it belongs to the *previous* unit.
    """
    page_set = set(pages)
    for page in sorted(evidence):
        if page in banner_pages:
            continue
        unit = evidence[page]
        next_lesson = lesson_evidence.get(page)
        if next_lesson is None:
            continue
        candidate = page - 1
        while candidate in page_set:
            if candidate in evidence or context.get(candidate) is not None:
                break
            lesson = lesson_evidence.get(candidate)
            if lesson is None or lesson > next_lesson:
                break
            context[candidate] = unit
            next_lesson = lesson
            candidate -= 1


def _unit_context_by_page(
    pages: list[int],
    evidence: dict[int, int],
) -> dict[int, int | None]:
    """Propagate the unit of a page to the pages that follow it.

    A unit spans a run of consecutive pages, and only its first page
    carries the banner.  The unit of a page that states nothing is
    therefore the unit of the page right before it — but only when
    that page belongs to the same run.  A gap in the ingested range
    breaks the run: the pages after the gap carry no unit context and
    are *not* attached to the unit of the pages before it (that unit
    belongs to a different part of the book).
    """
    context: dict[int, int | None] = {}
    page_set = set(pages)
    for page in sorted(pages):
        if page in evidence:
            context[page] = evidence[page]
        elif (page - 1) in page_set:
            context[page] = context.get(page - 1)
        else:
            context[page] = None
    return context


def _heading_number(ev: HeadingEvent) -> int | None:
    """The number carried by a Unit / Lesson heading ("Unit 5" -> 5)."""
    label = ev.canonical_label_en or ev.raw_text or ""
    m = re.search(r"(\d{1,2})", label)
    return int(m.group(1)) if m else None


def _synthetic_unit_event(
    page: int,
    number: int,
    block_id: str,
    text: str,
    confidence: float,
) -> HeadingEvent:
    """A Unit node recovered from a running head.

    The banner of the unit is not part of the ingested range, but the
    running head of its pages names the unit.  The node is placed at the
    *top* of the first page that names it, because the unit
    contains the lessons printed on that page.
    """
    return HeadingEvent(
        page_number=page,
        block_id=block_id,
        reading_order=0,
        classification="unit",
        canonical_key=f"unit-{number}",
        canonical_label_en=f"Unit {number}",
        canonical_label_vi=f"Đơn vị {number}",
        stable_key=f"GS-UNIT-{number}",
        raw_text=text,
        cleaned_text=text,
        confidence=confidence,
        ocr_corrected=False,
    )


def _synthetic_lesson_event(
    page: int,
    number: int,
    block_id: str,
    text: str,
    confidence: float,
) -> HeadingEvent:
    """A Lesson node recovered from the running head of a page.

    The banner of a lesson ("LESSON 2") is printed on the first page of
    the lesson; the pages that follow only repeat the lesson number in
    their running head.  When the banner page is outside the ingested
    range, the running head is the only place where the lesson of a
    page is stated.

    The node is placed at the *top* of the page: it is the container of
    the headings printed on that page, so it has to come before them.
    """
    return HeadingEvent(
        page_number=page,
        block_id=block_id,
        reading_order=0,
        classification="lesson",
        canonical_key=f"lesson-{number}",
        canonical_label_en=f"Lesson {number}",
        canonical_label_vi=f"Bài {number}",
        stable_key=f"GS-LESSON-{number}",
        raw_text=text,
        cleaned_text=text,
        confidence=confidence,
        ocr_corrected=False,
    )


#: The stable-key prefix of every heading classification that can be
#: scoped to a unit.  A classification that is missing here keeps its
#: plain key: the scope is only applied where the key is known to be
#: built from the heading's *own* label.
#:
#: ``project`` was missing from this table, so every "Project" heading
#: of the book kept the key ``GS-PROJECT-PROJECT``: the six projects of
#: the corpus — one per unit — collapsed into a *single* instance.  The
#: sixth one overwrote the first five, so the graph published one
#: Project instead of six.  The scope is what keeps the instances
#: distinct, exactly as it does for a Review or a Story.
_SCOPE_PREFIX_BY_CLASSIFICATION: dict[str, str] = {
    "activity": "GS-ACT",
    "section": "GS-SEC",
    "fun_time": "GS-FUN-TIME",
    "review": "GS-REVIEW",
    "wordlist": "GS-WORDLIST",
    "glossary": "GS-GLOSSARY",
    "story": "GS-STORY",
    "self_check": "GS-SELF-CHECK",
    "project": "GS-PROJECT",
    "topic": "GS-TOPIC",
}


def _scope_key(
    stable_key: str,
    classification: str,
    unit_number: int | None,
    lesson_number: int | None,
) -> str:
    """Scope an instance key to the unit (and lesson) it belongs to.

    "Lesson 2" exists in every unit of a book, so a key built from the
    number alone (``GS-LESSON-2``) makes the lessons of two units the
    *same* instance: the second occurrence overwrites the first, the
    lessons lose their unit and the ordering of the unit is wrong.

    The scope is inserted into the key so the instance of a heading is
    unique per unit: ``GS-LESSON-U5-2`` and ``GS-LESSON-U10-2``.

    A heading whose unit is unknown keeps its plain key: without a
    unit there is nothing to scope it by, and inventing one would
    attach the heading to a unit it does not belong to.
    """
    if unit_number is None or classification in ("unit", "track", "section"):
        return stable_key
    if classification == "lesson":
        return f"GS-LESSON-U{unit_number}-{lesson_number}"

    prefix = _SCOPE_PREFIX_BY_CLASSIFICATION.get(classification)
    if prefix is None or not stable_key.startswith(prefix + "-"):
        return stable_key
    rest = stable_key[len(prefix) + 1:]
    scope = f"U{unit_number}"
    if lesson_number is not None:
        scope += f"-L{lesson_number}"
    return f"{prefix}-{scope}-{rest}"


def _apply_unit_scope(
    events: list[HeadingEvent],
    block_list: list[dict],
) -> tuple[list[HeadingEvent], dict[int, int | None]]:
    """Recover the unit context and scope the instance keys to it.

    Two defects are fixed here:

    1. **A unit without a banner.**  When the page that carries the
       "UNIT 5" banner is not part of the ingested range, the unit of
       the pages is only stated in their running head ("36 Unit 5 -
       My hobbies").  Without the unit, every lesson of those pages
       is an orphan and the whole hierarchy of the range is lost.

    2. **Two units sharing one lesson number.**  The key of a lesson
       used to be ``GS-LESSON-<n>`` — the *same* key for the "Lesson 2"
       of unit 5 and of unit 10.  The lessons were merged into one
       instance, so one unit lost its lessons and the other inherited
       them.  The key now carries the unit it belongs to.

    3. **A lesson without a banner.**  The "LESSON 2" banner sits on the
       first page of a lesson; the pages that follow only repeat the
       lesson number in their running head ("Lesson 2" + the page
       number).  When the banner page is outside the ingested range the
       running head is the only place where the lesson of a page is
       stated, so the lesson is recovered from it — otherwise the pages
       of that lesson have no container and their content is dropped.
    """
    if not events:
        return events, {}

    pages = sorted({int(b.get("page_number", 0) or 0) for b in block_list})
    evidence, banner_pages = _unit_evidence_by_page(block_list, events)
    lesson_evidence = _lesson_evidence_by_page(block_list, events)
    context = _unit_context_by_page(pages, evidence)
    _extend_unit_context_backwards(
        pages, context, evidence, banner_pages, lesson_evidence
    )

    # A unit that is only named by a running head still needs a node:
    # the lessons and activities of its pages hang under it.
    banner_units = {
        _heading_number(ev)
        for ev in events
        if ev.classification == "unit" and _heading_number(ev) is not None
    }
    recovered: list[HeadingEvent] = []
    # One node per unit: the pages of a unit are grouped by the unit they
    # belong to, and the node is placed on the **first page of the unit** —
    # the page whose content the unit contains.  The first page may be
    # *before* the page that names the unit in its running head (the unit
    # starts a page earlier), so the placement follows the unit context
    # and not the running head.
    first_page_by_unit: dict[int, int] = {}
    for page in pages:
        number = context.get(page)
        if number is None or number in banner_units:
            continue
        first_page_by_unit.setdefault(number, page)
    for number, page in sorted(first_page_by_unit.items(), key=lambda kv: kv[1]):
        block = _first_block_naming_unit(block_list, page, number)
        if block is None:
            block = _first_block_on_page(block_list, page)
        if block is None:
            continue
        recovered.append(
            _synthetic_unit_event(
                page,
                number,
                str(block.get("block_id", "")),
                str(block.get("normalized_text") or block.get("raw_text") or "").strip(),
                float((block.get("quality") or {}).get("confidence") or 0.9),
            )
        )

    # A lesson whose banner is outside the ingested range is only named
    # by the running head of its pages ("Lesson 1" + the page number).
    # Without a node for it the headings of those pages have no container
    # and are dropped, so the lesson is recovered from its running head.
    #
    # The banner is matched per **unit**: "Lesson 1" of unit 5 and
    # "Lesson 1" of unit 10 are different lessons, so a banner of one
    # unit must not suppress the recovery of the same number in another.
    banner_lessons: set[tuple[int | None, int]] = set()
    for ev in events:
        if ev.classification != "lesson":
            continue
        num = _heading_number(ev)
        if num is not None:
            banner_lessons.add((context.get(ev.page_number), num))
    first_page_by_lesson: dict[tuple[int | None, int], int] = {}
    for page in pages:
        number = lesson_evidence.get(page)
        if number is None:
            continue
        key = (context.get(page), number)
        if key in banner_lessons:
            continue
        first_page_by_lesson.setdefault(key, page)
    for (unit, number), page in sorted(
        first_page_by_lesson.items(), key=lambda kv: kv[1]
    ):
        # A lesson whose unit is unknown cannot be scoped, so it would be
        # an orphan: it is not published rather than published wrong.
        if unit is None:
            continue
        block = _first_block_naming_lesson(block_list, page, number)
        if block is None:
            continue
        recovered.append(
            _synthetic_lesson_event(
                page,
                number,
                str(block.get("block_id", "")),
                str(block.get("normalized_text") or block.get("raw_text") or "").strip(),
                float((block.get("quality") or {}).get("confidence") or 0.9),
            )
        )

    if recovered:
        events = events + recovered
        events.sort(key=lambda e: (e.page_number, e.reading_order))

    # --- scope the keys ----------------------------------------------
    out: list[HeadingEvent] = []
    current_unit: int | None = None
    current_lesson: int | None = None
    for ev in events:
        unit_number = context.get(ev.page_number)
        if unit_number != current_unit:
            current_unit = unit_number
            current_lesson = None
        lesson_number = None
        if ev.classification == "lesson":
            lesson_number = _heading_number(ev)
            current_lesson = lesson_number
        elif ev.classification == "unit":
            current_lesson = None

        key = _scope_key(ev.stable_key, ev.classification, current_unit, current_lesson)
        if key == ev.stable_key:
            out.append(ev)
            continue
        canonical_key = ev.canonical_key
        if ev.classification == "lesson" and current_unit is not None:
            canonical_key = f"lesson-u{current_unit}-{lesson_number}"
        out.append(
            dataclasses.replace(
                ev,
                stable_key=key,
                canonical_key=canonical_key,
            )
        )
    return out, context


def _first_block_naming_unit(
    block_list: list[dict],
    page: int,
    number: int,
) -> dict | None:
    """The first block of ``page`` whose running head names ``number``."""
    for block in block_list:
        if int(block.get("page_number", 0) or 0) != page:
            continue
        text = (block.get("normalized_text") or block.get("raw_text") or "").strip()
        if _running_head_unit_number_in_footer(text, page) == number:
            return block
    return None


def _first_block_naming_lesson(
    block_list: list[dict],
    page: int,
    number: int,
) -> dict | None:
    """The first footer block of ``page`` whose running head names the lesson."""
    heights = _page_heights(block_list)
    height = heights.get(page, 0.0)
    offset = _printed_page_offset(block_list)
    printed = page + (offset if offset is not None else 0)
    for block in block_list:
        if int(block.get("page_number", 0) or 0) != page:
            continue
        if height and not _is_footer_block(block, height):
            continue
        text = (block.get("normalized_text") or block.get("raw_text") or "").strip()
        if _running_head_lesson_number(text, printed) == number:
            return block
    return None


def _first_block_on_page(block_list: list[dict], page: int) -> dict | None:
    """The first block of ``page`` in reading order."""
    candidates = [
        b for b in block_list if int(b.get("page_number", 0) or 0) == page
    ]
    if not candidates:
        return None
    candidates.sort(
        key=lambda b: int((b.get("layout") or {}).get("reading_order", 0) or 0)
    )
    return candidates[0]


def detect_headings_from_jsonl(jsonl_path: str) -> list[HeadingEvent]:
    """Tiện: parse + detect trong 1 lệnh."""
    from pathlib import Path

    blocks: list[dict] = []
    with Path(jsonl_path).open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            import json
            blocks.append(json.loads(line))
    return detect_headings(blocks)


def group_by_classification(events: Sequence[HeadingEvent]) -> dict[str, list[HeadingEvent]]:
    """Gom event theo ``classification`` — tiện cho downstream router."""
    out: dict[str, list[HeadingEvent]] = {}
    for ev in events:
        out.setdefault(ev.classification, []).append(ev)
    return out
