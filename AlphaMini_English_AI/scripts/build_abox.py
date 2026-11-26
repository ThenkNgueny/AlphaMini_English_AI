"""DEPRECATED — Build ABox từ TaiLieu/TongHop-Global-Success.md theo TBox mới.

⚠ Script này đã DEPRECATED sau khi `scripts/ingest_book.py` (Phase 5/6)
ra đời (2026-09-13). Hiện KHÔNG còn được dùng trong base; giữ lại làm
historical record cho Phase 4 pipeline. Sử dụng `scripts/ingest_book.py`
cho ABox mới (incremental ingestion + per-book named graph).

TBox tham chiếu (KHÔNG sửa):
    ontology/education.ttl
        Class:   CurriculumSeries, Grade, Book, Unit, Lesson, Topic,
                 SupplementarySection,
                 Theme, Competence, VocabularyItem, SentencePattern,
                 GrammarPoint, PhonicsLetter, PhonicsDigraph, PronunciationNote,
                 SourcePage, SourceBlock, SkillKind
        Property: partOfCurriculum, partOfGrade, partOfBook, partOfUnit, partOfTheme,
                  hasGrade, hasBook, hasUnit, hasLesson, hasTopic,
                  teachesVocabulary, teachesPattern, teachesGrammar, teachesPhonics,
                  developsCompetence, sourcePage, sourceBlock, hasExample
        Data:     labelEn, labelVi, labelVi_short, description,
                  slug, pos, pdfFilename, pageNumber, blockHash,
                  orderInGrade, orderInBook, orderInUnit,
                  gradeNumber, bookNumber, unitNumber, lessonNumber, themeCode,
                  letterOrder, skillLevel, sectionKind

URI policy:
    TBox:  https://alphamini.edu.vn/ontology#X       (dùng CURIE `ex:`)
    ABox:  https://alphamini.edu.vn/resource/X     (dùng CURIE `res:`)

Named graph output:
    urn:alphamini:tonghop:global-success

Usage:
    python -m scripts.build_abox                       # upload (with --reset)
    python -m scripts.build_abox --dry-run --out tmp.ttl
    python -m scripts.build_abox --reset                # drop graph trước
"""
from __future__ import annotations

import argparse
import logging
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.kb.fuseki_client import FusekiClient  # noqa: E402

GRAPH_URI = "urn:alphamini:tonghop:global-success"
TONGHOP_MD = ROOT / "TaiLieu" / "TongHop-Global-Success.md"
CURRICULUM_URI = "res:GlobalSuccess"

PREFIX_TTL = """\
@prefix owl:     <http://www.w3.org/2002/07/owl#> .
@prefix rdf:     <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix rdfs:    <http://www.w3.org/2000/01/rdf-schema#> .
@prefix xsd:     <http://www.w3.org/2001/XMLSchema#> .
@prefix skos:    <http://www.w3.org/2004/02/skos/core#> .
@prefix ex:      <https://alphamini.edu.vn/ontology#> .
@prefix res:     <https://alphamini.edu.vn/resource/> .

"""

log = logging.getLogger("build_abox")


# === Competence streams (TongHop §6.1–6.14) ===
# 14 mạch kiến thức xuyên suốt toàn bộ Global Success.
COMPETENCE_STREAMS: list[tuple[str, str, str]] = [
    # (slug, label_en, label_vi)
    ("stream-greetings",  "Greetings and Personal Info",  "Chào hỏi – giới thiệu – thông tin cá nhân"),
    ("stream-family",     "Family and People",            "Gia đình – con người – nghề nghiệp"),
    ("stream-school",     "School",                       "Trường học"),
    ("stream-home",       "Home and Places",              "Nhà ở – vị trí – địa điểm"),
    ("stream-time",       "Time and Habits",              "Thời gian – lịch – thói quen"),
    ("stream-hobbies",    "Hobbies and Activities",       "Sở thích – hoạt động – khả năng"),
    ("stream-present",    "Present Continuous",           "Hiện tại đang diễn ra"),
    ("stream-past",       "Past Tense",                   "Quá khứ"),
    ("stream-future",     "Future Tense",                 "Tương lai"),
    ("stream-possessive", "Possessive and Quantities",    "Số lượng – đếm – sở hữu"),
    ("stream-food",       "Food and Health",              "Ăn uống – sức khoẻ"),
    ("stream-weather",    "Weather and Clothes",          "Thời tiết – mùa – quần áo"),
    ("stream-city",       "City and Directions",          "Thành phố – chỉ đường – mua sắm – khoảng cách"),
    ("stream-animals",    "Animals and Nature",           "Động vật – thiên nhiên – thế giới xung quanh"),
]

# Keywords (lowercase) used to map a Unit to a CompetenceStream slug.
# Order matters — first match wins; more-specific streams first.
_STREAM_KEYWORDS: list[tuple[str, list[str]]] = [
    ("stream-greetings",  ["hello", "hi", "introduce", "yourself", "name", "nationality"]),
    ("stream-family",     ["family", "friend", "mom", "dad", "brother", "sister", "baby", "pet", "job", "work", "housework", "people"]),
    ("stream-school",     ["school", "classroom", "teacher", "lesson", "subject", "classmate", "stationery", "crayon", "pencil", "ruler", "book", "subjects"]),
    ("stream-home",       ["house", "bedroom", "kitchen", "dining", "living", "garden", "address", "live", "room", "house rooms"]),
    ("stream-time",       ["time", "day", "week", "month", "year", "often", "always", "usually", "sometimes", "birthday", "habit", "schedule", "timetable"]),
    ("stream-hobbies",    ["hobby", "like", "play", "sport", "music", "game", "draw", "sing", "dance", "read", "swim", "activity", "activities"]),
    ("stream-present",    ["doing", "eating", "running", "looking", "watching", "playing", "reading", "listening"]),
    ("stream-past",       ["was", "were", "did", "yesterday", "ago", "last", "trip", "holiday"]),
    ("stream-future",     ["will", "going to", "tomorrow", "next", "plan", "future", "tet"]),
    ("stream-possessive", ["have", "has", "whose", "many", "how many", "there is", "there are", "count"]),
    ("stream-food",       ["food", "eat", "drink", "fruit", "juice", "water", "hungry", "healthy", "restaurant", "menu"]),
    ("stream-weather",    ["weather", "sunny", "rainy", "hot", "cold", "wear", "clothes", "season"]),
    ("stream-city",       ["city", "street", "road", "shop", "buy", "far", "near", "direction", "traffic", "bookshop"]),
    ("stream-animals",    ["animal", "dog", "cat", "fish", "bird", "zoo", "park", "nature", "pet", "wild"]),
]


def stream_uri(slug: str) -> str:
    return f"res:{slug}"


def unit_streams(unit) -> list[str]:
    """Return list of CompetenceStream slugs this Unit covers.

    Heuristic: combine unit.title + all vocabulary labels + sentence
    texts into a haystack, match against _STREAM_KEYWORDS, return unique
    slug list in priority order (greetings → animals). A Unit can cover
    0..n streams.
    """
    parts: list[str] = [unit.title.lower()]
    for v in unit.vocab:
        parts.append(v.label_en.lower())
    for s in unit.sentences:
        parts.append(s.text_en.lower())
    haystack = " ".join(parts)
    seen: set[str] = set()
    out: list[str] = []
    for slug, kws in _STREAM_KEYWORDS:
        if slug in seen:
            continue
        for kw in kws:
            if kw in haystack:
                out.append(slug)
                seen.add(slug)
                break
    return out


def emit_competence_stream(order: int, slug: str,
                           label_en: str, label_vi: str) -> list[str]:
    """Emit a CompetenceStream individual."""
    uri = stream_uri(slug)
    return [
        f'{uri} a ex:CompetenceStream ;',
        f'    rdfs:label "{label_en}"@en ;',
        f'    skos:prefLabel "{label_en}"@en ;',
        f'    skos:prefLabel "{label_vi}"@vi ;',
        f'    rdfs:comment "{_esc(label_vi)}" ;',
        f'    ex:slug "{slug}" ;',
        f'    ex:labelEn "{label_en}" ;',
        f'    ex:labelVi "{label_vi}" ;',
        f'    ex:streamOrder "{order}"^^xsd:positiveInteger ;',
        f'    ex:partOfCurriculum res:GlobalSuccess .',
        f"",
    ]


def _esc(s: str) -> str:
    """Escape string literal for Turtle."""
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


# ---------------------------------------------------------------------------
# URI builders
# ---------------------------------------------------------------------------

def grade_uri(grade: int) -> str:
    return f"res:GS-G{grade}"


def book_uri(grade: int, book_number: int) -> str:
    return f"res:GS-G{grade}-B{book_number}"


def unit_uri(grade: int, book_number: int, unit_number: int) -> str:
    return f"res:GS-G{grade}-B{book_number}-U{unit_number:02d}"


def topic_uri(grade: int, book_number: int, unit_number: int) -> str:
    return f"res:GS-G{grade}-B{book_number}-U{unit_number:02d}-T01"


def lesson_uri(grade: int, book_number: int, unit_number: int, lesson_number: int) -> str:
    return f"res:GS-G{grade}-B{book_number}-U{unit_number:02d}-L{lesson_number:02d}"


def vocab_uri(grade: int, book_number: int, unit_number: int, n: int) -> str:
    return f"res:GS-G{grade}-B{book_number}-U{unit_number:02d}-V{n:04d}"


def sentence_uri(grade: int, book_number: int, unit_number: int, n: int) -> str:
    return f"res:GS-G{grade}-B{book_number}-U{unit_number:02d}-S{n:04d}"


def phonics_uri(phon_idx: int) -> str:
    return f"res:PH{phon_idx:02d}"


# ---------------------------------------------------------------------------
# Volume mapping
# ---------------------------------------------------------------------------

def volume_for_unit(grade: int, unit_number: int) -> int:
    """L1: all units → V1. L3-L5: U01-10 → V1, U11-20 → V2. G2: V1 (no data)."""
    if grade == 1:
        return 1
    if unit_number <= 10:
        return 1
    return 2


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass
class PhonicsLetter:
    letter: str


@dataclass
class Vocab:
    label_en: str
    pos: str = "noun"


@dataclass
class SentencePattern:
    text_en: str


@dataclass
class Unit:
    grade: int
    number: int
    title: str
    book_number: int
    theme: str = ""
    phonics: list[PhonicsLetter] = field(default_factory=list)
    vocab: list[Vocab] = field(default_factory=list)
    sentences: list[SentencePattern] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def slugify(text: str, maxlen: int = 30) -> str:
    s = text.strip().lower()
    s = _SLUG_RE.sub("-", s).strip("-")
    if len(s) > maxlen:
        s = s[:maxlen].rstrip("-")
    return s or "x"


def parse_l1_units(md_lines: list[str]) -> list[Unit]:
    """L1: parse table `| Unit | Chủ đề | Phonics | Từ vựng | Mẫu câu |`."""
    units: list[Unit] = []
    in_table = False
    for line in md_lines:
        if re.match(r"^\|\s*Unit\s*\|\s*Chủ đề\s*\|", line):
            in_table = True
            continue
        if in_table:
            if not line.startswith("|"):
                break
            if re.match(r"^\|\s*---", line):
                continue
            cells = [c.strip() for c in line.strip("|").split("|")]
            if len(cells) < 5:
                continue
            num = int(cells[0])
            topic_vi = cells[1]
            phonics = cells[2]
            vocab_text = cells[3]
            sentence_text = cells[4]
            unit = Unit(grade=1, number=num,
                        title=topic_vi or f"Unit {num}",
                        book_number=1, theme="ThemeMyself")
            if phonics:
                unit.phonics.append(PhonicsLetter(letter=phonics.strip()))
            for word in [w.strip() for w in vocab_text.split(",") if w.strip()]:
                unit.vocab.append(Vocab(label_en=word))
            for sent in re.findall(r"`([^`]+)`", sentence_text):
                unit.sentences.append(SentencePattern(text_en=sent.strip()))
            units.append(unit)
    return units


_THEME_MAP = {
    "Me and My Friends": "ThemeMyself",
    "Me and My School": "ThemeSchool",
    "Me and My Family": "ThemeFamily",
    "Me and the World Around": "ThemeNature",
}

_THEME_LINE_RE = re.compile(
    r"^- (?:Chủ điểm )?`([^`]+)`:\s*Unit\s+(\d+)[-–](\d+)\s*\.?\s*$"
)


def parse_l35_themes(md_lines: list[str], grade: int) -> dict[int, str]:
    """Map {unit_number: ThemeXxx} for L3-5 from outline `## N.1.`."""
    result: dict[int, str] = {}
    in_outline = False
    for line in md_lines:
        if re.match(rf"^## {grade}\.\d+\. ", line):
            in_outline = True
            continue
        if in_outline and line.startswith("## "):
            in_outline = False
        if not in_outline:
            continue
        m = _THEME_LINE_RE.match(line.strip())
        if not m:
            continue
        label, lo, hi = m.group(1), int(m.group(2)), int(m.group(3))
        theme = _THEME_MAP.get(label)
        if not theme:
            continue
        for n in range(lo, hi + 1):
            result[n] = theme
    return result


_UNIT_RE = re.compile(r"^### Unit (\d+) [\-–—] ?(.+?)\s*$")

# L3-5 vocabulary line: "- Từ vựng: word1, word2, word3."
_L35_VOCAB_RE = re.compile(r"^\s*-\s*Từ vựng:\s*(.+)$")
# L3-5 sentence line: "- Nói/Hỏi/Xin phép ...: `pattern`"
_L35_SENT_RE = re.compile(r"`([^`]+)`")


def parse_l35_units(md_lines: list[str], grade: int, themes: dict[int, str]) -> list[Unit]:
    """L3-5: `### Unit N - title`. Vocab/sentence from following lines.

    Volume per unit (U01-10 → V1, U11-20 → V2).
    """
    units: list[Unit] = []
    in_section = False
    i = 0
    while i < len(md_lines):
        line = md_lines[i]
        if re.match(rf"^# {grade}\.", line):
            in_section = True
        elif line.startswith("# ") and in_section:
            in_section = False
        if not in_section:
            i += 1
            continue
        m = _UNIT_RE.match(line.strip())
        if not m:
            i += 1
            continue
        num = int(m.group(1))
        title = m.group(2).strip()
        unit = Unit(
            grade=grade, number=num, title=title,
            book_number=volume_for_unit(grade, num),
            theme=themes.get(num, "ThemeMyself"),
        )
        # Look ahead at next lines until next `### Unit` or `## ...`
        i += 1
        while i < len(md_lines):
            nxt = md_lines[i].strip()
            if re.match(r"^###\s", nxt) or re.match(r"^##\s", nxt) or re.match(r"^#\s", nxt):
                break
            # Vocab line
            m_v = _L35_VOCAB_RE.match(nxt)
            if m_v:
                for w in m_v.group(1).split(","):
                    word = w.strip().strip(".")
                    if word:
                        unit.vocab.append(Vocab(label_en=word))
            # Sentence lines (any line with backtick patterns)
            else:
                for sent in _L35_SENT_RE.findall(nxt):
                    unit.sentences.append(SentencePattern(text_en=sent.strip()))
            i += 1
        units.append(unit)
    return units


# ---------------------------------------------------------------------------
# Turtle emission
# ---------------------------------------------------------------------------

def emit_curriculum() -> list[str]:
    return [
        f"{CURRICULUM_URI} a ex:CurriculumSeries ;",
        '    ex:labelEn "Global Success" ;',
        '    ex:labelVi "Global Success" ;',
        '    ex:slug "global-success" ;',
        '    skos:prefLabel "Global Success"@en .',
    ]


def emit_grade(grade: int) -> list[str]:
    g = grade_uri(grade)
    label_en = f"Grade {grade}"
    label_vi = f"L\u1edbp {grade}"
    return [
        f"{g} a ex:Grade ;",
        f"    ex:partOfCurriculum {CURRICULUM_URI} ;",
        f'    ex:slug "gs-g{grade}" ;',
        f'    ex:labelEn "{label_en}" ;',
        f'    ex:labelVi "{label_vi}" ;',
        f'    rdfs:label "{label_en}"@en ;',
        f'    skos:prefLabel "{label_en}"@en ;',
        f"    ex:gradeNumber {grade} .",
    ]


def emit_book(grade: int, book_number: int) -> list[str]:
    b = book_uri(grade, book_number)
    label_en = f"Grade {grade} Book {book_number}"
    label_vi = f"L\u1edbp {grade} T\u1eadp {book_number}"
    return [
        f"{b} a ex:Book ;",
        f"    ex:partOfGrade {grade_uri(grade)} ;",
        f"    ex:partOfCurriculum {CURRICULUM_URI} ;",
        f'    ex:slug "gs-g{grade}-b{book_number}" ;',
        f'    ex:labelEn "{label_en}" ;',
        f'    ex:labelVi "{label_vi}" ;',
        f'    rdfs:label "{label_en}"@en ;',
        f'    skos:prefLabel "{label_en}"@en ;',
        f"    ex:bookNumber {book_number} .",
    ]


def emit_theme(name: str, label_en: str, label_vi: str,
               theme_code: int, order_in_grade: int) -> list[str]:
    slug = f"theme-{name.lower().replace('theme', '')}"
    return [
        f"res:{name} a ex:Theme ;",
        f"    ex:partOfCurriculum {CURRICULUM_URI} ;",
        f'    ex:slug "{slug}" ;',
        f'    ex:labelEn "{label_en}" ;',
        f'    ex:labelVi "{label_vi}" ;',
        f'    rdfs:label "{label_en}"@en ;',
        f'    skos:prefLabel "{label_en}"@en ;',
        f"    ex:themeCode {theme_code} ;",
        f"    ex:orderInGrade {order_in_grade} .",
    ]


def emit_curriculum() -> list[str]:
    label = "Global Success"
    return [
        f"{CURRICULUM_URI} a ex:CurriculumSeries ;",
        f'    ex:labelEn "{label}" ;',
        f'    ex:labelVi "{label}" ;',
        f'    ex:slug "global-success" ;',
        f'    rdfs:label "{label}"@en ;',
        f'    skos:prefLabel "{label}"@en .',
    ]


def emit_unit_and_topic(u: Unit) -> list[str]:
    uri = unit_uri(u.grade, u.book_number, u.number)
    t_uri = topic_uri(u.grade, u.book_number, u.number)
    title = _esc(u.title)
    return [
        f"{uri} a ex:Unit ;",
        f"    ex:partOfBook {book_uri(u.grade, u.book_number)} ;",
        f"    ex:partOfGrade {grade_uri(u.grade)} ;",
        f"    ex:partOfTheme res:{u.theme} ;",
        f'    ex:slug "gs-g{u.grade}-b{u.book_number}-u{u.number:02d}" ;',
        f'    ex:labelEn "{title}" ;',
        f'    ex:labelVi "{title}" ;',
        f'    rdfs:label "{title}"@en ;',
        f'    skos:prefLabel "{title}"@en ;',
        f"    ex:unitNumber {u.number} ;",
        f"    ex:orderInGrade {u.number} ;",
        f"    ex:orderInBook {(u.number - 1) % 10 + 1} ;",
        f"    ex:hasTopic {t_uri} .",
        "",
        f"{t_uri} a ex:Topic ;",
        f"    ex:partOfUnit {uri} ;",
        f'    ex:slug "gs-g{u.grade}-b{u.book_number}-u{u.number:02d}-t01" ;',
        f'    ex:labelEn "{title}" ;',
        f'    ex:labelVi "{title}" ;',
        f'    rdfs:label "{title}"@en ;',
        f'    skos:prefLabel "{title}"@en .',
    ]


def emit_phonics_letter(phon_idx: int, letter: str) -> list[str]:
    uri = phonics_uri(phon_idx)
    le = _esc(letter)
    return [
        f"{uri} a ex:PhonicsLetter ;",
        f'    ex:slug "ph{phon_idx:02d}" ;',
        f'    ex:labelEn "{le}" ;',
        f'    ex:labelVi "{le}" ;',
        f'    rdfs:label "{le}"@en ;',
        f'    skos:prefLabel "{le}"@en ;',
        f"    ex:letterOrder {phon_idx} .",
    ]


def emit_vocab_item(uri: str, label: str, pos: str,
                    grade: int, book_number: int, unit_number: int, n: int) -> list[str]:
    le = _esc(label)
    return [
        f"{uri} a ex:VocabularyItem ;",
        f"    ex:partOfUnit {unit_uri(grade, book_number, unit_number)} ;",
        f'    ex:slug "gs-g{grade}-b{book_number}-u{unit_number:02d}-v{n:04d}" ;',
        f'    ex:labelEn "{le}" ;',
        f'    ex:labelVi "{le}" ;',
        f'    rdfs:label "{le}"@en ;',
        f'    skos:prefLabel "{le}"@en ;',
        f'    ex:pos "{_esc(pos)}" .',
    ]


def emit_sentence(uri: str, text: str,
                  grade: int, book_number: int, unit_number: int, n: int) -> list[str]:
    le = _esc(text)
    return [
        f"{uri} a ex:SentencePattern ;",
        f"    ex:partOfUnit {unit_uri(grade, book_number, unit_number)} ;",
        f'    ex:slug "gs-g{grade}-b{book_number}-u{unit_number:02d}-s{n:04d}" ;',
        f'    ex:labelEn "{le}" ;',
        f'    ex:labelVi "{le}" ;',
        f'    rdfs:label "{le}"@en ;',
        f'    skos:prefLabel "{le}"@en .',
    ]


# ---------------------------------------------------------------------------
# Main composition
# ---------------------------------------------------------------------------

def compose_all(units: list[Unit]) -> str:
    """Build full ABox TTL body."""
    out: list[str] = [PREFIX_TTL]

    out.append("# === Curriculum ===")
    out.extend(emit_curriculum())
    out.append("")

    out.append("# === Grades (only grades with data) ===")
    grades_present = sorted({u.grade for u in units})
    for g in grades_present:
        out.extend(emit_grade(g))
        out.append("")

    out.append("# === Themes ===")
    themes = [
        ("ThemeMyself", "Myself", "Bản thân", 1, 1),
        ("ThemeFamily", "Family", "Gia đình", 2, 2),
        ("ThemeSchool", "School", "Trường học", 3, 3),
        ("ThemeNature", "Nature", "Thế giới xung quanh", 4, 4),
    ]
    for n, le, lv, code, order in themes:
        out.extend(emit_theme(n, le, lv, code, order))
        out.append("")

    out.append("# === Competence Streams (TongHop §6.1–6.14, 14 mạch) ===")
    for order, (slug, le, lv) in enumerate(COMPETENCE_STREAMS, start=1):
        out.extend(emit_competence_stream(order, slug, le, lv))
    out.append("")

    out.append("# === Books (per grade, only what's needed) ===")
    needed_books: set[tuple[int, int]] = set()
    for u in units:
        needed_books.add((u.grade, u.book_number))
    for g, v in sorted(needed_books):
        out.extend(emit_book(g, v))
        out.append("")

    out.append("# === Units + Topics ===")
    for u in units:
        out.extend(emit_unit_and_topic(u))
        out.append("")

    out.append("# === Phonics letters (Grade 1 master) ===")
    phon_seen: set[str] = set()
    phon_idx = 0
    for u in units:
        if u.grade != 1:
            continue
        for p in u.phonics:
            if p.letter in phon_seen:
                continue
            phon_seen.add(p.letter)
            phon_idx += 1
            out.extend(emit_phonics_letter(phon_idx, p.letter))
            out.append("")

    out.append("# === Vocabulary / Sentence patterns ===")
    # Per-unit sequential numbering — same word in multiple units becomes
    # multiple VocabularyItems (linked to respective Unit). URI pattern uses
    # grade+book+unit+seq so each instance has unique slug matching SHACL.
    voc_count: dict[int, int] = {g: 0 for g in (1, 3, 4, 5)}
    sent_count: dict[int, int] = {g: 0 for g in (1, 3, 4, 5)}

    for u in units:
        for v in u.vocab:
            voc_count[u.grade] += 1
            n = voc_count[u.grade]
            uri = vocab_uri(u.grade, u.book_number, u.number, n)
            out.extend(emit_vocab_item(uri, v.label_en, v.pos,
                                       u.grade, u.book_number, u.number, n))
            out.append("")
        for s in u.sentences:
            sent_count[u.grade] += 1
            n = sent_count[u.grade]
            uri = sentence_uri(u.grade, u.book_number, u.number, n)
            out.extend(emit_sentence(uri, s.text_en,
                                     u.grade, u.book_number, u.number, n))
            out.append("")

    out.append("# === Unit → Phonics / Vocab / Sentence links ===")
    # Reverse phon_idx mapping letter → URI
    phon_letter_to_uri: dict[str, str] = {}
    p_seen: set[str] = set()
    p_idx = 0
    for u in units:
        if u.grade != 1:
            continue
        for p in u.phonics:
            if p.letter in p_seen:
                continue
            p_seen.add(p.letter)
            p_idx += 1
            phon_letter_to_uri[p.letter] = phonics_uri(p_idx)

    # Compute per-unit URI sequences (must match emission order above)
    unit_vocab_uris: dict[str, list[str]] = {}
    unit_sent_uris: dict[str, list[str]] = {}
    vc: dict[int, int] = {g: 0 for g in (1, 3, 4, 5)}
    sc: dict[int, int] = {g: 0 for g in (1, 3, 4, 5)}
    for u in units:
        u_uri = unit_uri(u.grade, u.book_number, u.number)
        v_uris = []
        for _ in u.vocab:
            vc[u.grade] += 1
            v_uris.append(vocab_uri(u.grade, u.book_number, u.number, vc[u.grade]))
        unit_vocab_uris[u_uri] = v_uris
        s_uris = []
        for _ in u.sentences:
            sc[u.grade] += 1
            s_uris.append(sentence_uri(u.grade, u.book_number, u.number, sc[u.grade]))
        unit_sent_uris[u_uri] = s_uris

    for u in units:
        uri = unit_uri(u.grade, u.book_number, u.number)
        for p in u.phonics:
            ph_uri = phon_letter_to_uri.get(p.letter)
            if ph_uri:
                out.append(f"{uri} ex:teachesPhonics {ph_uri} .")
        for voc_uri in unit_vocab_uris[uri]:
            out.append(f"{uri} ex:teachesVocabulary {voc_uri} .")
        for sent_uri in unit_sent_uris[uri]:
            out.append(f"{uri} ex:teachesPattern {sent_uri} .")
        for slug in unit_streams(u):
            out.append(f"{uri} ex:coversCompetenceStream {stream_uri(slug)} .")

    return "\n".join(out)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Build ABox TongHop từ TongHop-Global-Success.md theo TBox mới.",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fuseki", default="http://localhost:3030",
                    help="Fuseki endpoint")
    ap.add_argument("--dataset", default="AlphaminiEnglishAi")
    ap.add_argument("--graph", default=GRAPH_URI)
    ap.add_argument("--source", type=Path, default=TONGHOP_MD)
    ap.add_argument("--dry-run", action="store_true",
                    help="Build Turtle only; skip upload")
    ap.add_argument("--out", type=Path, help="Save Turtle to file")
    ap.add_argument("--reset", action="store_true",
                    help="DROP target graph before upload")
    ap.add_argument("--upload-tbox", action="store_true",
                    help="Also re-upload ontology/education.ttl → default "
                         "and education_shapes.ttl → SHACL graph")
    ap.add_argument("--verbose", "-v", action="store_true")
    args = ap.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if not args.source.exists():
        log.error("Source not found: %s", args.source)
        return 1

    md_lines = args.source.read_text(encoding="utf-8").splitlines()
    log.info("Reading %s (%d lines)", args.source, len(md_lines))

    units_l1 = parse_l1_units(md_lines)
    log.info("L1: %d units", len(units_l1))
    themes_l3 = parse_l35_themes(md_lines, 3)
    themes_l4 = parse_l35_themes(md_lines, 4)
    themes_l5 = parse_l35_themes(md_lines, 5)
    units_l3 = parse_l35_units(md_lines, 3, themes_l3)
    units_l4 = parse_l35_units(md_lines, 4, themes_l4)
    units_l5 = parse_l35_units(md_lines, 5, themes_l5)
    log.info("Units: L1=%d L3=%d L4=%d L5=%d",
             len(units_l1), len(units_l3), len(units_l4), len(units_l5))

    units = units_l1 + units_l3 + units_l4 + units_l5
    log.info("Total units: %d", len(units))
    n_vocab = sum(len(u.vocab) for u in units)
    n_sent = sum(len(u.sentences) for u in units)
    n_phon = sum(len(u.phonics) for u in units)
    log.info("Total vocab=%d sentences=%d phonics=%d", n_vocab, n_sent, n_phon)

    ttl = compose_all(units)

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_bytes(ttl.encode("utf-8"))
        log.info("Wrote %s (%d bytes)", args.out, len(ttl.encode("utf-8")))

    if args.dry_run:
        log.info("--dry-run; skip upload")
        return 0

    fc = FusekiClient(endpoint=args.fuseki, dataset=args.dataset)
    if not fc.ping():
        log.error("Cannot reach Fuseki at %s", args.fuseki)
        return 2

    if args.reset:
        log.info("DROP graph %s", args.graph)
        fc.drop_named_graph(args.graph)

    log.info("Uploading (%d bytes) → %s",
             len(ttl.encode("utf-8")), args.graph)
    status = fc.upload_turtle(ttl, graph=args.graph)
    log.info("Upload HTTP %d", status)
    if status not in (200, 201, 204):
        log.error("Upload failed: HTTP %d", status)
        return 2

    n = fc.count_triples(graph=args.graph)
    log.info("Graph %s now contains %d triples", args.graph, n)

    if args.upload_tbox:
        _upload_tbox_and_shapes(fc)

    return 0


def _upload_tbox_and_shapes(fc: FusekiClient) -> None:
    """Re-upload TBox (→ default) and SHACL shapes (→ SHACL graph).

    DROP and re-upload both so they reflect current ontology files.
    SHACL graph URI matches the one used by `test_queries.py`.
    """
    shacl_graph = "urn:alphamini:shacl:education"
    tbox_path = ROOT / "ontology" / "education.ttl"
    shapes_path = ROOT / "ontology" / "education_shapes.ttl"

    # TBox → default graph (SPARQL DROP DEFAULT clears only default graph,
    # not named graphs like ABox or SHACL).
    log.info("DROP DEFAULT (TBox reset)")
    status = fc.update("DROP DEFAULT")
    log.info("DROP DEFAULT HTTP %d", status)
    ttl_tbox = tbox_path.read_text(encoding="utf-8")
    status = fc.upload_turtle(ttl_tbox, graph=None)
    log.info("Upload TBox (%d bytes) → default HTTP %d",
             len(ttl_tbox.encode("utf-8")), status)
    if status not in (200, 201, 204):
        log.error("TBox upload failed: HTTP %d", status)
        return

    # SHACL → named graph
    log.info("DROP SHACL graph %s", shacl_graph)
    fc.drop_named_graph(shacl_graph)
    ttl_shapes = shapes_path.read_text(encoding="utf-8")
    status = fc.upload_turtle(ttl_shapes, graph=shacl_graph)
    log.info("Upload SHACL (%d bytes) → %s HTTP %d",
             len(ttl_shapes.encode("utf-8")), shacl_graph, status)
    if status not in (200, 201, 204):
        log.error("SHACL upload failed: HTTP %d", status)
        return

    n_default = fc.count_triples(graph=None)
    n_shacl = fc.count_triples(graph=shacl_graph)
    log.info("Default graph: %d triples; SHACL graph: %d triples",
             n_default, n_shacl)


if __name__ == "__main__":
    raise SystemExit(main())
