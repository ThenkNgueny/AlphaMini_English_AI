# =============================================================================
# scripts/emit_tbox.py — TBox (Turtle) emitter cho AlphaMini English AI
# -----------------------------------------------------------------------------
# ⚠️  CẢNH BÁO — emitter này KHÔNG còn là publisher (2026-11-08, M03-T01).
#
#     "TTL là nguồn dữ liệu chuẩn. Emitter có nhiệm vụ kiểm tra tính
#      đồng bộ."
#
#     `ontology/education.ttl` đã commit là **nguồn sự thật**.  Script này
#     giữ lại như một **bản cũ** của cấu hình, chỉ để:
#       * sinh TTL ở một file khác (`--out`) để so sánh, và
#       * đo độ lệch (drift) bằng `tools/check_ttl_contract.py`.
#
#     Đừng chạy `python -m scripts.emit_tbox` không có `--out` — lệnh đó
#     sẽ ghi đè file TTL đã commit bằng một bản cũ hơn.
#
# Cách dùng:
#   python -m scripts.emit_tbox --print          # chỉ in ra stdout
#   python -m scripts.emit_tbox --out path.ttl   # ghi ra path khác (để so sánh)
#
# Kiểm tra đồng bộ:
#   env -u PYTHONPATH .venv/Scripts/python.exe tools/check_ttl_contract.py
# =============================================================================
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

# -----------------------------------------------------------------------------
# Section A — Prefix block (Turtle)
# -----------------------------------------------------------------------------
PREFIX_TTL = """\
# =============================================================================
# AlphaMini English AI — Core Education Ontology (TBox)
# -----------------------------------------------------------------------------
# Domain  : English Language Curriculum — Global Success Tiếng Anh 1–5 (Bộ GD)
# Source  : TaiLieu/*.pdf (7 PDF sách) + TongHop-Global-Success.md (tổng hợp)
# Scope   : TBox mô hình hóa TOÀN BỘ curriculum + content + provenance
#           cho TẤT CẢ các tập (không chỉ TongHop). Khi OCR/CDR PDF mới,
#           ingest pipeline tạo instance theo pattern ID ở SHACL.
#
# Thiết kế chính
# ---------------
#  • 5 cấp curriculum : CurriculumSeries → Grade → Book → Unit → Lesson
#  • 1 lớp phụ trợ    : SupplementarySection (Starter / Fun time / Review /
#                                       Wordlist / Glossary)
#  • 8 lớp nội dung   : Theme, Competence, VocabularyItem, SentencePattern,
#                       GrammarPoint, PhonicsLetter, PhonicsDigraph,
#                       PronunciationNote
#  • 2 lớp provenance : SourcePage (trang PDF), SourceBlock (khối text)
#
# Stable ID pattern (quy định trong education_shapes.ttl SHACL):
#  Curriculum   : GS
#  Grade        : G[1-5]
#  Book         : B[1-2]    (L1 chỉ B1; L3-L5 có B1+B2)
#  Unit         : U\\d{2}    (01..20)
#  Lesson       : L\\d{2}    (01..20)
#  Vocab        : V\\d{4}    (0001..9999 — đủ cho ~1500 từ dự kiến)
#  Sentence     : S\\d{4}
#  Grammar      : GR\\d{3}
#  Phonics letter: PH[1-26]
#  Phonics digraph: PD\\d{3}
#  Competence   : C[1-4][1-4] (skill × level)
#  Theme        : T[1-4]
#
# Cách mở trong Protégé
# ---------------------
#  1. File → Open → chọn file `education.ttl` này (Protégé 5.5+ hỗ trợ Turtle).
#  2. Window "Active Ontology" tab "Entities" sẽ liệt kê đủ 16 class.
#  3. Tab "Object Properties" + "Data Properties" liệt kê 30+ property.
#  4. Tab "Individuals" hiển thị 14 skeleton instances.
#  5. Plugin "OntoGraf" cho phép xem hierarchy đồ họa.
#
# Khi thêm class mới
# ------------------
#  - Đặt TBox ở namespace `ex:` (CURIE), URI tuyệt đối:
#      <https://alphamini.edu.vn/ontology#ClassName>
#  - Thêm `rdfs:label` (tiếng Anh) + `rdfs:comment` (tiếng Việt).
#  - Đặt `owl:disjointWith` với class cùng cấp để bảo đảm FOPL reasoning.
#  - Cập nhật SHACL shape ở education_shapes.ttl với cardinality + pattern.
# =============================================================================


# --- Prefix declarations (must come before any subject) ---------------------
@prefix owl:     <http://www.w3.org/2002/07/owl#> .
@prefix rdf:     <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix rdfs:    <http://www.w3.org/2000/01/rdf-schema#> .
@prefix xsd:     <http://www.w3.org/2001/XMLSchema#> .
@prefix skos:    <http://www.w3.org/2004/02/skos/core#> .
@prefix dcterms: <http://purl.org/dc/terms/> .
@prefix prov:    <http://www.w3.org/ns/prov#> .
@prefix foaf:    <http://xmlns.com/foaf/0.1/> .
@prefix sh:      <http://www.w3.org/ns/shacl#> .
@prefix ex:      <https://alphamini.edu.vn/ontology#> .
@prefix res:     <https://alphamini.edu.vn/resource/> .
@base            <https://alphamini.edu.vn/ontology> .
# -----------------------------------------------------------------------------

"""


# -----------------------------------------------------------------------------
# Section B — Data model (Python dataclass cho class/property/individual)
# -----------------------------------------------------------------------------

@dataclass(frozen=True)
class OwlClass:
    """Một owl:Class."""
    curie: str                   # vd: 'ex:CurriculumSeries'
    label_en: str                # rdfs:label tiếng Anh
    comment_vi: str              # rdfs:comment tiếng Việt
    slug: str                    # ex:slug
    disjoint_with: tuple[str, ...] = ()
    sub_class_of: str | None = None
    pref_label_en: str | None = None
    pref_label_vi: str | None = None
    alt_labels: tuple[str, ...] = ()


@dataclass(frozen=True)
class OwlObjectProperty:
    """Một owl:ObjectProperty.

    Hai kiểu khai báo domain:
      • domain (str)           → in `rdfs:domain ex:X` cho 1 class
      • domain_classes (tuple) → in `rdfs:domain [ owl:unionOf (X Y Z) ]` cho nhiều class
    Ưu tiên domain_classes nếu không rỗng.
    """
    curie: str
    label_en: str
    comment_vi: str
    slug: str
    domain: str | None = None
    domain_classes: tuple[str, ...] = ()
    range_: str | None = None
    is_transitive: bool = False
    is_functional: bool = False
    is_equivalent_to: str | None = None


@dataclass(frozen=True)
class OwlDatatypeProperty:
    """Một owl:DatatypeProperty."""
    curie: str
    label_en: str
    comment_vi: str
    slug: str
    range_: str = "xsd:string"
    domain: str | None = None
    is_functional: bool = False


@dataclass(frozen=True)
class OwlIndividual:
    """Một owl:Individual (skeleton instance)."""
    curie: str
    rdf_type: str                # vd: 'ex:CurriculumSeries'
    label_en: str
    comment_vi: str
    slug: str
    label_vi: str | None = None
    label_vi_short: str | None = None
    description: str | None = None
    pref_label_en: str | None = None
    pref_label_vi: str | None = None
    alt_labels: tuple[str, ...] = ()
    order_in_grade: int | None = None
    grade_number: int | None = None      # Grade-specific: 1..5
    book_number: int | None = None       # Book-specific: 1..2
    unit_number: int | None = None       # Unit-specific: 1..20
    lesson_number: int | None = None     # Lesson-specific: 1..20
    theme_code: int | None = None        # Theme-specific: 1..4
    skill_level: int | None = None       # Competence-specific: cấp độ 1..4
    extra_props: tuple[tuple[str, str], ...] = ()     # (predicate_curie, object_curie_or_literal)


# -----------------------------------------------------------------------------
# Section C — TTL helpers (xoay quanh _sep để chống Turtle ";" vs ".")
# -----------------------------------------------------------------------------

def _esc(s: str) -> str:
    """Escape ký tự đặc biệt cho string literal trong Turtle (luôn quote)."""
    return (
        s.replace("\\", "\\\\")
         .replace('"', '\\"')
         .replace("\n", "\\n")
         .replace("\r", "\\r")
         .replace("\t", "\\t")
    )


def _q(s: str) -> str:
    """Quote một string literal (luôn dùng nháy kép, escape)."""
    return f'"{_esc(s)}"'


def _typed(s: str, dtype: str) -> str:
    """Quote + thêm datatype (vd: '"42"^^xsd:positiveInteger')."""
    return f'"{_esc(s)}"^^<{_typed_dtype(dtype)}>'


def _typed_dtype(dtype: str) -> str:
    """Trả về URI tuyệt đối của datatype CURIE."""
    return {
        'xsd:string':    'http://www.w3.org/2001/XMLSchema#string',
        'xsd:integer':   'http://www.w3.org/2001/XMLSchema#integer',
        'xsd:positiveInteger': 'http://www.w3.org/2001/XMLSchema#positiveInteger',
        'xsd:dateTime':  'http://www.w3.org/2001/XMLSchema#dateTime',
    }.get(dtype, dtype)


def _lang(s: str, lang: str) -> str:
    """String literal với language tag."""
    return f'"{_esc(s)}"@{lang}'


def _sep(last: bool) -> str:
    """Turtle separator: ';' nếu chưa phải cuối, '.' nếu cuối."""
    return "." if last else ";"


# -----------------------------------------------------------------------------
# Section D — Emitter cho class / property / individual
# -----------------------------------------------------------------------------

def emit_class(c: OwlClass) -> str:
    """In một owl:Class ra Turtle."""
    lines: list[str] = []
    lines.append("")
    lines.append(f"ex:{c.curie.removeprefix('ex:')}" if False else c.curie)
    # Tôi sẽ không dùng curie trực tiếp làm subject — sửa:
    return _emit_class_block(c)


def _emit_class_block(c: OwlClass) -> str:
    subject = c.curie
    parts: list[tuple[str, str]] = []
    parts.append(("rdf:type", "owl:Class"))
    parts.append(("rdfs:label", _lang(c.label_en, "en")))
    if c.sub_class_of:
        parts.append(("rdfs:subClassOf", c.sub_class_of))
    for other in c.disjoint_with:
        parts.append(("owl:disjointWith", other))
    if c.pref_label_en:
        parts.append(("skos:prefLabel", _lang(c.pref_label_en, "en")))
    if c.pref_label_vi:
        parts.append(("skos:prefLabel", _lang(c.pref_label_vi, "vi")))
    for alt in c.alt_labels:
        parts.append(("skos:altLabel", _lang(alt, "en")))
    parts.append(("rdfs:comment", _q(c.comment_vi)))
    parts.append(("ex:slug", _q(c.slug)))
    # Build
    lines = [subject]
    for i, (pred, obj) in enumerate(parts):
        last = (i == len(parts) - 1)
        lines.append(f"    {pred:<22} {obj}{_sep(last)}")
    return "\n".join(lines) + "\n"


def emit_object_property(p: OwlObjectProperty) -> str:
    subject = p.curie
    type_decls = ["owl:ObjectProperty"]
    if p.is_transitive:
        type_decls.append("owl:TransitiveProperty")
    if p.is_functional:
        type_decls.append("owl:FunctionalProperty")
    parts: list[tuple[str, str]] = []
    parts.append(("rdf:type", " , ".join(type_decls)))
    parts.append(("rdfs:label", _lang(p.label_en, "en")))
    if p.domain_classes:
        # unionOf cho nhiều class
        members = " ".join(p.domain_classes)
        parts.append(("rdfs:domain", f"[ owl:unionOf ({members}) ]"))
    elif p.domain:
        parts.append(("rdfs:domain", p.domain))
    if p.range_:
        parts.append(("rdfs:range", p.range_))
    if p.is_equivalent_to:
        parts.append(("owl:equivalentProperty", p.is_equivalent_to))
    parts.append(("skos:prefLabel", _lang(p.label_en, "en")))
    parts.append(("ex:slug", _q(p.slug)))
    parts.append(("rdfs:comment", _q(p.comment_vi)))
    lines = [subject]
    for i, (pred, obj) in enumerate(parts):
        last = (i == len(parts) - 1)
        lines.append(f"    {pred:<22} {obj}{_sep(last)}")
    return "\n".join(lines) + "\n"


def emit_datatype_property(p: OwlDatatypeProperty) -> str:
    subject = p.curie
    type_decls = ["owl:DatatypeProperty"]
    if p.is_functional:
        type_decls.append("owl:FunctionalProperty")
    parts: list[tuple[str, str]] = []
    parts.append(("rdf:type", " , ".join(type_decls)))
    parts.append(("rdfs:label", _lang(p.label_en, "en")))
    if p.domain:
        parts.append(("rdfs:domain", p.domain))
    parts.append(("rdfs:range", p.range_))
    parts.append(("ex:slug", _q(p.slug)))
    parts.append(("rdfs:comment", _q(p.comment_vi)))
    lines = [subject]
    for i, (pred, obj) in enumerate(parts):
        last = (i == len(parts) - 1)
        lines.append(f"    {pred:<22} {obj}{_sep(last)}")
    return "\n".join(lines) + "\n"


def emit_individual(i: OwlIndividual) -> str:
    """In một owl:Individual ra Turtle."""
    subject = i.curie
    parts: list[tuple[str, str]] = []
    parts.append(("rdf:type", i.rdf_type))
    parts.append(("rdfs:label", _lang(i.label_en, "en")))
    parts.append(("skos:prefLabel", _lang(i.pref_label_en or i.label_en, "en")))
    if i.pref_label_vi:
        parts.append(("skos:prefLabel", _lang(i.pref_label_vi, "vi")))
    for alt in i.alt_labels:
        parts.append(("skos:altLabel", _lang(alt, "en")))
    parts.append(("rdfs:comment", _q(i.comment_vi)))
    parts.append(("ex:slug", _q(i.slug)))
    parts.append(("ex:labelEn", _q(i.label_en)))
    if i.label_vi:
        parts.append(("ex:labelVi", _q(i.label_vi)))
    if i.label_vi_short:
        parts.append(("ex:labelVi_short", _q(i.label_vi_short)))
    if i.description:
        parts.append(("ex:description", _q(i.description)))
    if i.order_in_grade is not None:
        parts.append(("ex:orderInGrade", str(i.order_in_grade)))
    if i.grade_number is not None:
        parts.append(("ex:gradeNumber", str(i.grade_number)))
    if i.book_number is not None:
        parts.append(("ex:bookNumber", str(i.book_number)))
    if i.unit_number is not None:
        parts.append(("ex:unitNumber", str(i.unit_number)))
    if i.lesson_number is not None:
        parts.append(("ex:lessonNumber", str(i.lesson_number)))
    if i.theme_code is not None:
        parts.append(("ex:themeCode", str(i.theme_code)))
    if i.skill_level is not None:
        parts.append(("ex:skillLevel", str(i.skill_level)))
    for pred, obj in i.extra_props:
        parts.append((pred, obj))
    lines = [subject]
    for idx, (pred, obj) in enumerate(parts):
        last = (idx == len(parts) - 1)
        lines.append(f"    {pred:<22} {obj}{_sep(last)}")
    return "\n".join(lines) + "\n"


# -----------------------------------------------------------------------------
# Section E — Danh sách class / property / individual (NƠI DUY NHẤT SỬA KHI THÊM)
# -----------------------------------------------------------------------------

CUR_HIERARCHY: tuple[OwlClass, ...] = (
    OwlClass(
        curie="ex:CurriculumSeries",
        label_en="Curriculum Series",
        comment_vi="Một bộ sách giáo khoa đầy đủ (vd: GlobalSuccess). Mỗi project chỉ nên có 1 instance. Chứa Grade(s) + Theme(s) + Competence(s).",
        slug="curriculum-series",
        pref_label_en="curriculum series",
    ),
    OwlClass(
        curie="ex:Grade",
        label_en="Grade",
        comment_vi="Một lớp trong curriculum series (vd: Lớp 1, Lớp 3). Mỗi Grade có 1-2 Book(s). gradeNumber ∈ [1..5].",
        slug="grade",
        sub_class_of="ex:CurriculumSeries",
        disjoint_with=("ex:Book", "ex:Unit", "ex:Lesson", "ex:SupplementarySection"),
        pref_label_en="grade",
    ),
    OwlClass(
        curie="ex:Book",
        label_en="Book",
        comment_vi="Một tập sách trong một Grade (vd: Tiếng Anh 3 Tập 1). L1 chỉ có 1 Book; L3-L5 có 2 Books (Tập 1 + Tập 2). bookNumber ∈ [1..2].",
        slug="book",
        sub_class_of="ex:CurriculumSeries",
        disjoint_with=("ex:Grade", "ex:Unit", "ex:Lesson", "ex:SupplementarySection"),
        pref_label_en="book",
        alt_labels=("volume", "tập"),
    ),
    OwlClass(
        curie="ex:Unit",
        label_en="Unit",
        comment_vi="Một bài học trong một Book (vd: Unit 1 'In the school playground'). unitNumber ∈ [1..20].",
        slug="unit",
        sub_class_of="ex:CurriculumSeries",
        disjoint_with=("ex:Grade", "ex:Book", "ex:Lesson", "ex:SupplementarySection"),
        pref_label_en="unit",
        alt_labels=("bài",),
    ),
    OwlClass(
        curie="ex:Lesson",
        label_en="Lesson",
        comment_vi="Một hoạt động/hoạt cảnh trong Unit (vd: Look, Listen, Point, Say, Read, Write). lessonCode ∈ vocabulary quy định.",
        slug="lesson",
        sub_class_of="ex:Unit",
        disjoint_with=("ex:Grade", "ex:Book", "ex:Unit", "ex:SupplementarySection"),
        pref_label_en="lesson",
    ),
)

SUPPLEMENTARY: tuple[OwlClass, ...] = (
    OwlClass(
        curie="ex:SupplementarySection",
        label_en="Supplementary Section",
        comment_vi="Các phần phụ trong sách như Starter, Fun time, Review, Wordlist, Glossary. Có thể chứa VocabItem/SentencePattern nhưng không phải Unit.",
        slug="supplementary-section",
        sub_class_of="ex:CurriculumSeries",
        disjoint_with=("ex:Grade", "ex:Book", "ex:Unit", "ex:Lesson"),
        pref_label_en="supplementary section",
    ),
)

PEDAGOGICAL: tuple[OwlClass, ...] = (
    OwlClass(
        curie="ex:Theme",
        label_en="Theme",
        comment_vi="Chủ điểm xuyên suốt nhiều Unit (vd: 'Me and My Friends', 'Me and My School'). Có 4 theme chuẩn cho L3+: Myself / Family / School / World. L1 không có theme.",
        slug="theme",
        disjoint_with=("ex:Competence", "ex:VocabularyItem", "ex:SentencePattern",
                       "ex:GrammarPoint", "ex:PhonicsLetter", "ex:PhonicsDigraph",
                       "ex:PronunciationNote"),
        pref_label_en="theme",
        alt_labels=("chủ điểm",),
    ),
    OwlClass(
        curie="ex:Competence",
        label_en="Competence",
        comment_vi="Năng lực cần phát triển (kỹ năng × cấp độ). Có 4 skill × 4 level = 16 competence tổng. Skill ∈ {listening, speaking, reading, writing}; level ∈ [1..4].",
        slug="competence",
        disjoint_with=("ex:Theme", "ex:VocabularyItem", "ex:SentencePattern",
                       "ex:GrammarPoint", "ex:PhonicsLetter", "ex:PhonicsDigraph",
                       "ex:PronunciationNote"),
        pref_label_en="competence",
        alt_labels=("năng lực",),
    ),
    OwlClass(
        curie="ex:VocabularyItem",
        label_en="Vocabulary Item",
        comment_vi="Một từ/cụm từ vựng được dạy trong một Unit (vd: 'ball', 'apple', 'school'). Lưu labelEn/labelVi, pos (part-of-speech), và link tới Unit dạy nó.",
        slug="vocabulary-item",
        disjoint_with=("ex:Theme", "ex:Competence", "ex:SentencePattern",
                       "ex:GrammarPoint", "ex:PhonicsLetter", "ex:PhonicsDigraph",
                       "ex:PronunciationNote"),
        pref_label_en="vocabulary item",
        alt_labels=("từ vựng",),
    ),
    OwlClass(
        curie="ex:SentencePattern",
        label_en="Sentence Pattern",
        comment_vi="Một mẫu câu/cấu trúc được dạy (vd: 'I have a car.', 'How many ...?'). Lưu textEn + Vietnamese gloss (nếu có).",
        slug="sentence-pattern",
        disjoint_with=("ex:Theme", "ex:Competence", "ex:VocabularyItem",
                       "ex:GrammarPoint", "ex:PhonicsLetter", "ex:PhonicsDigraph",
                       "ex:PronunciationNote"),
        pref_label_en="sentence pattern",
        alt_labels=("mẫu câu",),
    ),
    OwlClass(
        curie="ex:GrammarPoint",
        label_en="Grammar Point",
        comment_vi="Một điểm ngữ pháp (vd: present simple, present continuous, comparative). Thường gặp ở L3-L5. Có thể có examples liên kết.",
        slug="grammar-point",
        disjoint_with=("ex:Theme", "ex:Competence", "ex:VocabularyItem",
                       "ex:SentencePattern", "ex:PhonicsLetter", "ex:PhonicsDigraph",
                       "ex:PronunciationNote"),
        pref_label_en="grammar point",
        alt_labels=("điểm ngữ pháp",),
    ),
    OwlClass(
        curie="ex:PhonicsLetter",
        label_en="Phonics Letter",
        comment_vi="Một chữ cái (A-Z) cùng âm phát âm và từ ví dụ (vd: 'A' /æ/, 'apple'). Dùng chính ở L1.",
        slug="phonics-letter",
        disjoint_with=("ex:Theme", "ex:Competence", "ex:VocabularyItem",
                       "ex:SentencePattern", "ex:GrammarPoint", "ex:PhonicsDigraph",
                       "ex:PronunciationNote"),
        pref_label_en="phonics letter",
        alt_labels=("chữ cái phonics",),
    ),
    OwlClass(
        curie="ex:PhonicsDigraph",
        label_en="Phonics Digraph",
        comment_vi="Tổ hợp 2+ chữ cái cùng âm (vd: 'sh' /ʃ/, 'ch' /tʃ/, 'th' /θ/). Áp dụng từ L2 trở lên.",
        slug="phonics-digraph",
        disjoint_with=("ex:Theme", "ex:Competence", "ex:VocabularyItem",
                       "ex:SentencePattern", "ex:GrammarPoint", "ex:PhonicsLetter",
                       "ex:PronunciationNote"),
        pref_label_en="phonics digraph",
        alt_labels=("tổ hợp âm",),
    ),
    OwlClass(
        curie="ex:PronunciationNote",
        label_en="Pronunciation Note",
        comment_vi="Ghi chú phát âm: trọng âm (stress), ngữ điệu (intonation), nhịp (rhythm). Tùy chọn theo sách.",
        slug="pronunciation-note",
        disjoint_with=("ex:Theme", "ex:Competence", "ex:VocabularyItem",
                       "ex:SentencePattern", "ex:GrammarPoint", "ex:PhonicsLetter",
                       "ex:PhonicsDigraph"),
        pref_label_en="pronunciation note",
        alt_labels=("ghi chú phát âm",),
    ),
    OwlClass(
        curie="ex:Topic",
        label_en="Topic",
        comment_vi="Chủ đề nội dung cụ thể của 1 Unit (vd: 'In the school playground'). Mỗi Unit có 1 Topic. Auto-gen từ Unit.title.",
        slug="topic",
        sub_class_of=None,
        pref_label_en="topic",
    ),
)

PROVENANCE_CLASSES: tuple[OwlClass, ...] = (
    OwlClass(
        curie="ex:SourcePage",
        label_en="Source Page",
        comment_vi="Một trang trong PDF nguồn (vd: Tiếng Anh 3 Tập 1 trang 42). URI gợi ý: urn:alphamini:source:<basename>:page:<n>. Có ảnh crop + OCR text + layout blocks.",
        slug="source-page",
        disjoint_with=("ex:SourceBlock",),
        pref_label_en="source page",
    ),
    OwlClass(
        curie="ex:SourceBlock",
        label_en="Source Block",
        comment_vi="Một khối text/hình trong một trang (vd: heading, paragraph, image, list). URI: urn:alphamini:source:...:block:<hash>. Liên kết tới entity (Unit/Vocab/...) qua prov:wasDerivedFrom.",
        slug="source-block",
        sub_class_of="ex:SourcePage",
        pref_label_en="source block",
    ),
)

SKILL_KIND: tuple[OwlClass, ...] = (
    OwlClass(
        curie="ex:SkillKind",
        label_en="Skill Kind",
        comment_vi="Enum cho 4 kỹ năng (Listening/Speaking/Reading/Writing). Dùng cho Competence.skill (qua SHACL in-pattern).",
        slug="skill-kind",
    ),
)


# Properties ---------------------------------------------------------------

OBJECT_PROPS_HIERARCHY: tuple[OwlObjectProperty, ...] = (
    OwlObjectProperty("ex:partOfGrade", "part of grade",
                      "Trỏ từ sub-entity lên Grade. Dùng cho: Book → Grade, Unit → Grade, Theme → Grade (chỉ khi theme thuộc riêng một grade).",
                      "part-of-grade", domain_classes=("ex:Book", "ex:Unit", "ex:Theme"), range_="ex:Grade",
                      is_transitive=True),
    OwlObjectProperty("ex:partOfBook", "part of book",
                      "Trỏ từ Unit/Lesson lên Book. Quan trọng vì L3-L5 mỗi Grade có 2 Book (Tập 1 / Tập 2).",
                      "part-of-book", domain_classes=("ex:Unit", "ex:Lesson"), range_="ex:Book"),
    OwlObjectProperty("ex:partOfUnit", "part of unit",
                      "Trỏ từ Lesson/SupplementarySection/Vocab/Sentence/Grammar/Phonics lên Unit.",
                      "part-of-unit", domain="ex:PedagogicalEntity", range_="ex:Unit"),
    OwlObjectProperty("ex:partOfTheme", "part of theme",
                      "Trỏ từ Unit lên Theme. L1 tất cả Unit trỏ về ThemeMyself fallback.",
                      "part-of-theme", domain="ex:Unit", range_="ex:Theme"),
    OwlObjectProperty("ex:partOfCurriculum", "part of curriculum",
                      "Trỏ từ mọi thực thể cấp cao (Grade/Theme/Competence) về Curriculum series gốc.",
                      "part-of-curriculum",
                      domain_classes=("ex:Grade", "ex:Theme", "ex:Competence", "ex:SkillKind"),
                      range_="ex:CurriculumSeries"),
    OwlObjectProperty("ex:hasGrade", "has grade",
                      "Liệt kê Grade thuộc curriculum. Inverse logical của ex:partOfGrade.",
                      "has-grade", domain="ex:CurriculumSeries", range_="ex:Grade"),
    OwlObjectProperty("ex:hasBook", "has book",
                      "Liệt kê Book thuộc Grade.",
                      "has-book", domain="ex:Grade", range_="ex:Book"),
    OwlObjectProperty("ex:hasUnit", "has unit",
                      "Liệt kê Unit thuộc Book (hoặc SupplementarySection).",
                      "has-unit", domain="ex:Book", range_="ex:Unit"),
    OwlObjectProperty("ex:hasLesson", "has lesson",
                      "Liệt kê Lesson trong Unit.",
                      "has-lesson", domain="ex:Unit", range_="ex:Lesson"),
)

OBJECT_PROPS_PEDAGOGICAL: tuple[OwlObjectProperty, ...] = (
    OwlObjectProperty("ex:teachesVocabulary", "teaches vocabulary",
                      "Trỏ từ Unit (hoặc SupplementarySection) tới VocabularyItem mà nó dạy. Quan hệ nhiều-nhiều.",
                      "teaches-vocabulary", domain="owl:Thing", range_="ex:VocabularyItem"),
    OwlObjectProperty("ex:teachesPattern", "teaches sentence pattern",
                      "Trỏ từ Unit tới SentencePattern mà nó dạy.",
                      "teaches-pattern", domain="owl:Thing", range_="ex:SentencePattern"),
    OwlObjectProperty("ex:teachesGrammar", "teaches grammar",
                      "Trỏ từ Unit tới GrammarPoint mà nó dạy.",
                      "teaches-grammar", domain="owl:Thing", range_="ex:GrammarPoint"),
    OwlObjectProperty("ex:teachesPhonics", "teaches phonics",
                      "Trỏ từ Unit tới PhonicsLetter/PhonicsDigraph mà nó dạy (chính cho L1).",
                      "teaches-phonics", domain="owl:Thing", range_="ex:PhonicsLetter"),
    OwlObjectProperty("ex:developsCompetence", "develops competence",
                      "Trỏ từ Unit tới Competence mà nó phát triển (vd: Unit 1 phát triển C11-listening-1).",
                      "develops-competence", domain="ex:Unit", range_="ex:Competence"),
    OwlObjectProperty("ex:hasExample", "has example",
                      "Trỏ từ GrammarPoint/SentencePattern tới SourceBlock chứa ví dụ thực tế trong sách.",
                      "has-example", domain="owl:Thing", range_="ex:SourceBlock"),
    OwlObjectProperty("ex:hasTopic", "has topic",
                      "Trỏ từ Unit tới Topic mô tả nội dung chính của Unit (1-1).",
                      "has-topic", domain="ex:Unit", range_="ex:Topic"),
)

OBJECT_PROPS_PROVENANCE: tuple[OwlObjectProperty, ...] = (
    OwlObjectProperty("ex:sourcePage", "source page",
                      "Trỏ từ bất kỳ entity nào tới trang PDF gốc trích xuất nó. KHÔNG bắt buộc cho skeleton nhưng BẮT BUỘC cho mọi instance từ OCR/CDR.",
                      "source-page", domain="owl:Thing", range_="ex:SourcePage",
                      is_functional=True),
    OwlObjectProperty("ex:sourceBlock", "source block",
                      "Trỏ từ VocabularyItem/SentencePattern/GrammarPoint tới SourceBlock chứa nó.",
                      "source-block", domain="owl:Thing", range_="ex:SourceBlock"),
    OwlObjectProperty("dcterms:source", "source (DCTerms)",
                      "Trỏ tới resource nguồn (PDF).",
                      "dcterms-source", domain="owl:Thing", range_="ex:SourcePage"),
    OwlObjectProperty("prov:wasDerivedFrom", "was derived from",
                      "PROV-O chuẩn: trỏ từ entity tới source mà nó được trích xuất.",
                      "was-derived-from", domain="owl:Thing", range_="ex:SourcePage"),
)


DATA_PROPS_LABEL: tuple[OwlDatatypeProperty, ...] = (
    OwlDatatypeProperty("ex:slug", "slug",
                        "URL-safe identifier cho mọi entity: lowercase + [a-z0-9-], max 48 chars. Unique trong instance scope.",
                        "slug", range_="xsd:string", is_functional=True),
    OwlDatatypeProperty("ex:labelEn", "label (English)",
                        "Tên/tiêu đề tiếng Anh. Trường bắt buộc cho mọi entity. Khác với rdfs:label (dùng cho Term/Class).",
                        "label-en", range_="xsd:string", is_functional=True),
    OwlDatatypeProperty("ex:labelVi", "label (Vietnamese)",
                        "Tên tiếng Việt (gloss / nghĩa). Tùy chọn.",
                        "label-vi", range_="xsd:string"),
    OwlDatatypeProperty("ex:labelVi_short", "label (Vietnamese, short)",
                        "Tên tiếng Việt NGẮN (≤40 chars), dùng cho title badge.",
                        "label-vi-short", range_="xsd:string"),
    OwlDatatypeProperty("ex:description", "description",
                        "Mô tả dài hơn labelVi (1-2 câu). Tùy chọn.",
                        "description", range_="xsd:string"),
    OwlDatatypeProperty("ex:pos", "part of speech",
                        "Loại từ cho VocabularyItem. Một trong: noun, verb, adjective, adverb, preposition, conjunction, interjection, pronoun, determiner, numeral.",
                        "pos", range_="xsd:string", domain="ex:VocabularyItem", is_functional=True),
)

DATA_PROPS_PROVENANCE: tuple[OwlDatatypeProperty, ...] = (
    OwlDatatypeProperty("ex:pdfFilename", "PDF filename",
                        "Tên file PDF gốc (vd: 'Tieng-anh-3-Global-Success-Tap-1.pdf'). Dùng trên SourcePage.",
                        "pdf-filename", range_="xsd:string", domain="ex:SourcePage", is_functional=True),
    OwlDatatypeProperty("ex:pageNumber", "page number",
                        "Số trang trong PDF (bắt đầu từ 1).",
                        "page-number", range_="xsd:positiveInteger", domain="ex:SourcePage", is_functional=True),
    OwlDatatypeProperty("ex:blockHash", "block hash",
                        "SHA-256 hash nội dung block (16 hex đầu). Dùng làm ID cho SourceBlock.",
                        "block-hash", range_="xsd:string", domain="ex:SourceBlock", is_functional=True),
    OwlDatatypeProperty("prov:generatedAtTime", "generated at time",
                        "Thời điểm trích xuất (xsd:dateTime UTC).",
                        "generated-at-time", range_="xsd:dateTime", is_functional=True),
)

DATA_PROPS_ORDERING: tuple[OwlDatatypeProperty, ...] = (
    OwlDatatypeProperty("ex:orderInGrade", "order in grade",
                        "Thứ tự Book/Theme trong Grade (xsd:positiveInteger).",
                        "order-in-grade", range_="xsd:positiveInteger", is_functional=True),
    OwlDatatypeProperty("ex:orderInBook", "order in book",
                        "Thứ tự Unit trong Book (1..20).",
                        "order-in-book", range_="xsd:positiveInteger", domain="ex:Unit", is_functional=True),
    OwlDatatypeProperty("ex:orderInUnit", "order in unit",
                        "Thứ tự Lesson hoặc VocabularyItem trong Unit.",
                        "order-in-unit", range_="xsd:positiveInteger", is_functional=True),
)


# -----------------------------------------------------------------------------
# Section F — Skeleton instances (14 individuals)
# -----------------------------------------------------------------------------

CURRICULUM_INSTANCE = OwlIndividual(
    curie="res:GlobalSuccess",
    rdf_type="ex:CurriculumSeries",
    label_en="Global Success",
    comment_vi="Bộ sách Tiếng Anh Global Success lớp 1-5 của Nhà xuất bản Giáo dục Việt Nam. Tổng cộng 7 PDF: L1 (1 tập), L3-5 (2 tập mỗi lớp = 6 tập).",
    slug="global-success",
    label_vi="Bộ sách Global Success",
    label_vi_short="Global Success",
    description="Bộ SGK Tiếng Anh do NXB Giáo dục Việt Nam phát hành, dùng cho lớp 1-5.",
    pref_label_en="Global Success",
    pref_label_vi="Bộ Global Success",
)

GRADE_INSTANCES: tuple[OwlIndividual, ...] = (
    OwlIndividual(
        curie="res:GS-G1", rdf_type="ex:Grade",
        label_en="Grade 1",
        comment_vi="Lớp 1 — Global Success. 16 Unit, 1 Book, có 4 Fun time + 4 Review + Glossary.",
        slug="gs-g1", label_vi="Lớp 1", label_vi_short="L1",
        grade_number=1,
        pref_label_en="Grade 1",
        extra_props=(
            ("ex:partOfCurriculum", "res:GlobalSuccess"),
            ("ex:hasBook", "res:GS-G1-B1"),
        ),
    ),
    OwlIndividual(
        curie="res:GS-G2", rdf_type="ex:Grade",
        label_en="Grade 2",
        comment_vi="Lớp 2 — Global Success. CHƯA có sách trong TaiLieu/; skeleton giữ chỗ.",
        slug="gs-g2", label_vi="Lớp 2", label_vi_short="L2",
        grade_number=2, pref_label_en="Grade 2",
        extra_props=(("ex:partOfCurriculum", "res:GlobalSuccess"),),
    ),
    OwlIndividual(
        curie="res:GS-G3", rdf_type="ex:Grade",
        label_en="Grade 3",
        comment_vi="Lớp 3 — Global Success. 20 Unit chia 2 Book: Tập 1 (U01-10) + Tập 2 (U11-20).",
        slug="gs-g3", label_vi="Lớp 3", label_vi_short="L3",
        grade_number=3, pref_label_en="Grade 3",
        extra_props=(
            ("ex:partOfCurriculum", "res:GlobalSuccess"),
            ("ex:hasBook", "res:GS-G3-B1"),
            ("ex:hasBook", "res:GS-G3-B2"),
        ),
    ),
    OwlIndividual(
        curie="res:GS-G4", rdf_type="ex:Grade",
        label_en="Grade 4",
        comment_vi="Lớp 4 — Global Success. 20 Unit chia 2 Book.",
        slug="gs-g4", label_vi="Lớp 4", label_vi_short="L4",
        grade_number=4, pref_label_en="Grade 4",
        extra_props=(
            ("ex:partOfCurriculum", "res:GlobalSuccess"),
            ("ex:hasBook", "res:GS-G4-B1"),
            ("ex:hasBook", "res:GS-G4-B2"),
        ),
    ),
    OwlIndividual(
        curie="res:GS-G5", rdf_type="ex:Grade",
        label_en="Grade 5",
        comment_vi="Lớp 5 — Global Success. 20 Unit chia 2 Book.",
        slug="gs-g5", label_vi="Lớp 5", label_vi_short="L5",
        grade_number=5, pref_label_en="Grade 5",
        extra_props=(
            ("ex:partOfCurriculum", "res:GlobalSuccess"),
            ("ex:hasBook", "res:GS-G5-B1"),
            ("ex:hasBook", "res:GS-G5-B2"),
        ),
    ),
)

THEME_INSTANCES: tuple[OwlIndividual, ...] = (
    OwlIndividual(
        curie="res:ThemeMyself", rdf_type="ex:Theme",
        label_en="Me and My Friends",
        comment_vi="Chủ điểm 'Me and My Friends' (Bạn bè). Theme fallback cho L1 không có theme rõ ràng.",
        slug="theme-myself", label_vi="Tôi và bạn bè", label_vi_short="Bạn bè",
        order_in_grade=1, theme_code=1, pref_label_en="Me and My Friends",
        pref_label_vi="Bạn bè", alt_labels=("Myself", "Friends"),
        extra_props=(("ex:partOfCurriculum", "res:GlobalSuccess"),),
    ),
    OwlIndividual(
        curie="res:ThemeFamily", rdf_type="ex:Theme",
        label_en="Me and My Family",
        comment_vi="Chủ điểm 'Me and My Family' (Gia đình).",
        slug="theme-family", label_vi="Tôi và gia đình", label_vi_short="Gia đình",
        order_in_grade=2, theme_code=2, pref_label_en="Me and My Family",
        pref_label_vi="Gia đình", alt_labels=("Family",),
        extra_props=(("ex:partOfCurriculum", "res:GlobalSuccess"),),
    ),
    OwlIndividual(
        curie="res:ThemeSchool", rdf_type="ex:Theme",
        label_en="Me and My School",
        comment_vi="Chủ điểm 'Me and My School' (Trường học).",
        slug="theme-school", label_vi="Tôi và trường học", label_vi_short="Trường học",
        order_in_grade=3, theme_code=3, pref_label_en="Me and My School",
        pref_label_vi="Trường học", alt_labels=("School",),
        extra_props=(("ex:partOfCurriculum", "res:GlobalSuccess"),),
    ),
    OwlIndividual(
        curie="res:ThemeWorld", rdf_type="ex:Theme",
        label_en="Me and the World Around",
        comment_vi="Chủ điểm 'Me and the World Around' (Thế giới xung quanh).",
        slug="theme-world", label_vi="Tôi và thế giới xung quanh", label_vi_short="Thế giới",
        order_in_grade=4, theme_code=4, pref_label_en="Me and the World Around",
        pref_label_vi="Thế giới", alt_labels=("World",),
        extra_props=(("ex:partOfCurriculum", "res:GlobalSuccess"),),
    ),
)

COMPETENCE_INSTANCES: tuple[OwlIndividual, ...] = (
    OwlIndividual(
        curie="res:CompetenceListening1", rdf_type="ex:Competence",
        label_en="Listening Level 1",
        comment_vi="Năng lực nghe cấp độ 1 (nhận biết âm/từ đơn giản).",
        slug="competence-listening-1", label_vi="Nghe cấp 1", label_vi_short="Nghe 1",
        pref_label_en="Listening Level 1",
        skill_level=1,
        extra_props=(("ex:partOfCurriculum", "res:GlobalSuccess"),
                     ("ex:partOfSkill", "ex:Listening")),
    ),
    OwlIndividual(
        curie="res:CompetenceSpeaking1", rdf_type="ex:Competence",
        label_en="Speaking Level 1",
        comment_vi="Năng lực nói cấp độ 1 (từ/cụm từ đơn giản).",
        slug="competence-speaking-1", label_vi="Nói cấp 1", label_vi_short="Nói 1",
        pref_label_en="Speaking Level 1",
        skill_level=1,
        extra_props=(("ex:partOfCurriculum", "res:GlobalSuccess"),
                     ("ex:partOfSkill", "ex:Speaking")),
    ),
    OwlIndividual(
        curie="res:CompetenceReading1", rdf_type="ex:Competence",
        label_en="Reading Level 1",
        comment_vi="Năng lực đọc cấp độ 1 (đọc chữ cái/từ đơn lẻ).",
        slug="competence-reading-1", label_vi="Đọc cấp 1", label_vi_short="Đọc 1",
        pref_label_en="Reading Level 1",
        skill_level=1,
        extra_props=(("ex:partOfCurriculum", "res:GlobalSuccess"),
                     ("ex:partOfSkill", "ex:Reading")),
    ),
    OwlIndividual(
        curie="res:CompetenceWriting1", rdf_type="ex:Competence",
        label_en="Writing Level 1",
        comment_vi="Năng lực viết cấp độ 1 (tô chữ/viết chữ cái).",
        slug="competence-writing-1", label_vi="Viết cấp 1", label_vi_short="Viết 1",
        pref_label_en="Writing Level 1",
        skill_level=1,
        extra_props=(("ex:partOfCurriculum", "res:GlobalSuccess"),
                     ("ex:partOfSkill", "ex:Writing")),
    ),
)

SKILL_KIND_INSTANCES: tuple[OwlIndividual, ...] = (
    OwlIndividual(curie="ex:Listening", rdf_type="ex:SkillKind",
                  label_en="Listening", comment_vi="Kỹ năng: nghe hiểu.",
                  slug="listening", pref_label_en="listening"),
    OwlIndividual(curie="ex:Speaking", rdf_type="ex:SkillKind",
                  label_en="Speaking", comment_vi="Kỹ năng: nói.",
                  slug="speaking", pref_label_en="speaking"),
    OwlIndividual(curie="ex:Reading", rdf_type="ex:SkillKind",
                  label_en="Reading", comment_vi="Kỹ năng: đọc hiểu.",
                  slug="reading", pref_label_en="reading"),
    OwlIndividual(curie="ex:Writing", rdf_type="ex:SkillKind",
                  label_en="Writing", comment_vi="Kỹ năng: viết.",
                  slug="writing", pref_label_en="writing"),
)


# -----------------------------------------------------------------------------
# Section G — Top-level orchestrator
# -----------------------------------------------------------------------------

def render_tbox() -> str:
    """Sinh toàn bộ TBox Turtle (header + 5 section classes + 3 nhóm props + instances)."""
    chunks: list[str] = [PREFIX_TTL]

    chunks.append("\n# === Section 1: Curriculum hierarchy (5 lớp) ===")
    for c in CUR_HIERARCHY:
        chunks.append(_emit_class_block(c))

    chunks.append("\n# === Section 2: Supplementary sections (1 lớp) ===")
    for c in SUPPLEMENTARY:
        chunks.append(_emit_class_block(c))

    chunks.append("\n# === Section 3: Pedagogical content (9 lớp: Theme..Topic) ===")
    for c in PEDAGOGICAL:
        chunks.append(_emit_class_block(c))

    chunks.append("\n# === Section 4: Provenance (2 lớp) ===")
    for c in PROVENANCE_CLASSES:
        chunks.append(_emit_class_block(c))

    chunks.append("\n# === Section 5: Skill enum (1 lớp) ===")
    for c in SKILL_KIND:
        chunks.append(_emit_class_block(c))

    chunks.append("\n# === Section 6: Object properties — hierarchy (9 props) ===")
    for p in OBJECT_PROPS_HIERARCHY:
        chunks.append(emit_object_property(p))

    chunks.append("\n# === Section 7: Object properties — pedagogical (7 props) ===")
    for p in OBJECT_PROPS_PEDAGOGICAL:
        chunks.append(emit_object_property(p))

    chunks.append("\n# === Section 8: Object properties — provenance (4 props) ===")
    for p in OBJECT_PROPS_PROVENANCE:
        chunks.append(emit_object_property(p))

    chunks.append("\n# === Section 9: Datatype properties — labels (6 props) ===")
    for p in DATA_PROPS_LABEL:
        chunks.append(emit_datatype_property(p))

    chunks.append("\n# === Section 10: Datatype properties — provenance (4 props) ===")
    for p in DATA_PROPS_PROVENANCE:
        chunks.append(emit_datatype_property(p))

    chunks.append("\n# === Section 11: Datatype properties — ordering (3 props) ===")
    for p in DATA_PROPS_ORDERING:
        chunks.append(emit_datatype_property(p))

    chunks.append("\n# === Section 12: Skeleton instances ===")
    chunks.append("\n# --- Curriculum ---")
    chunks.append(emit_individual(CURRICULUM_INSTANCE))
    chunks.append("\n# --- Grade (5) ---")
    for i in GRADE_INSTANCES:
        chunks.append(emit_individual(i))
    chunks.append("\n# --- Theme (4) ---")
    for i in THEME_INSTANCES:
        chunks.append(emit_individual(i))
    chunks.append("\n# --- Competence (4) ---")
    for i in COMPETENCE_INSTANCES:
        chunks.append(emit_individual(i))
    chunks.append("\n# --- SkillKind enum (4) ---")
    for i in SKILL_KIND_INSTANCES:
        chunks.append(emit_individual(i))

    chunks.append("\n# === HẾT FILE — 17 class + 20 object prop + 13 datatype prop + 18 individual ===\n")

    return "\n".join(chunks)


def write_tbox(out_path: Path) -> int:
    """Ghi TBox Turtle ra file (LF). Trả về số dòng."""
    text = render_tbox()
    out_path.write_bytes(text.encode("utf-8"))
    return text.count("\n") + 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Emit TBox Turtle (KHÔNG phải publisher — TTL đã commit "
                    "là nguồn sự thật).")
    parser.add_argument("--out", type=Path, default=None,
                        help="Ghi ra file này. Bắt buộc — mặc định KHÔNG "
                             "ghi đè ontology/education.ttl đã commit.")
    parser.add_argument("--print", action="store_true", dest="to_stdout",
                        help="Chỉ in ra stdout, không ghi file.")
    args = parser.parse_args(argv)

    if args.to_stdout:
        sys.stdout.write(render_tbox())
        return 0

    if args.out is None:
        print(
            "⚠️  Refusing to write without --out.\n"
            "    ontology/education.ttl đã commit là nguồn sự thật (M03-T01);\n"
            "    emitter chỉ dùng để so sánh.\n"
            "    Dùng: python -m scripts.emit_tbox --out <path> để sinh bản so sánh,\n"
            "    hoặc: tools/check_ttl_contract.py để đo độ lệch.",
            file=sys.stderr,
        )
        return 2

    n = write_tbox(args.out)
    print(f"✅ Wrote {args.out} ({n} lines, {args.out.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
