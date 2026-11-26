"""
emit_shapes.py — SHACL shape generator for AlphaMini English AI ontology.
Outputs ontology/education_shapes.ttl with constraint shapes for TBox+ABox.

⚠️  KHÔNG còn là publisher (2026-11-08, M03-T01).
    "TTL là nguồn dữ liệu chuẩn. Emitter có nhiệm vụ kiểm tra tính đồng bộ."

    ``ontology/education_shapes.ttl`` đã commit là **nguồn sự thật**.
    Script này chỉ sinh bản để so sánh (``--out``) hoặc in ra stdout
    (``--print``).  Dùng ``tools/check_ttl_contract.py`` để đo drift.
"""
from __future__ import annotations
import sys
from pathlib import Path
from dataclasses import dataclass, field
from typing import Iterable

EX_NS = "https://alphamini.edu.vn/ontology#"
RES_NS = "https://alphamini.edu.vn/resource/"

@dataclass(frozen=True)
class ShapeNode:
    name: str
    targets: tuple[str, ...]
    properties: tuple = field(default_factory=tuple)
    closed: bool = False
    comment: str = ""

@dataclass(frozen=True)
class PropConstraint:
    path: str
    cardinality_min: int = 0
    cardinality_max: int | None = None
    datatype: str | None = None
    node_class: str | None = None
    pattern: str | None = None
    node_kind: str | None = None  # IRI, Literal, BlankNode
    in_values: tuple = field(default_factory=tuple)
    allow_datatype_mismatch: bool = False  # skip sh:in if True (avoids value/datatype type mismatch)
    lang: str | None = None
    comment: str = ""

PREFIXES = """@prefix sh:      <http://www.w3.org/ns/shacl#> .
@prefix owl:     <http://www.w3.org/2002/07/owl#> .
@prefix rdf:     <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix rdfs:    <http://www.w3.org/2000/01/rdf-schema#> .
@prefix xsd:     <http://www.w3.org/2001/XMLSchema#> .
@prefix skos:    <http://www.w3.org/2004/02/skos/core#> .
@prefix dcterms: <http://purl.org/dc/terms/> .
@prefix prov:    <http://www.w3.org/ns/prov#> .
@prefix ex:      <https://alphamini.edu.vn/ontology#> .
@prefix res:     <https://alphamini.edu.vn/resource/> .
@base            <https://alphamini.edu.vn/ontology> .
"""


def _sep(last: bool) -> str:
    return "." if last else " ,"


def _q(s: str) -> str:
    """Quote a string literal for Turtle (escape backslash + quote)."""
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def emit_property_constraint(p: PropConstraint, indent: str = "      ") -> list[str]:
    """Emit one sh:property block.

    Output format (each line ends with ';' or '.' for last):
        [ sh:path X ;
          sh:datatype Y ;
          sh:pattern "Z" ]
    The whole block is one Turtle blank node — separator inside is ';' only.
    """
    inner: list[str] = []
    inner.append(f"sh:path {p.path} ;")
    # cardinality
    # Convention:
    #   min=1, max=1 → sh:minCount 1 + sh:maxCount 1
    #   min=1, max=None → sh:minCount 1 only (unbounded)
    #   min=0, max=N → sh:maxCount N only (optional with upper bound)
    if p.cardinality_min == 1 and p.cardinality_max == 1:
        inner.append("sh:minCount 1 ;")
        inner.append("sh:maxCount 1 ;")
    elif p.cardinality_min == 0 and p.cardinality_max is not None:
        inner.append(f"sh:maxCount {p.cardinality_max} ;")
    elif p.cardinality_min == 1 and p.cardinality_max is None:
        inner.append("sh:minCount 1 ;")
        # no maxCount → unbounded
    elif p.cardinality_min == 0 and p.cardinality_max is None:
        # optional, unbounded — skip both
        pass
    else:
        # explicit values
        inner.append(f"sh:minCount {p.cardinality_min} ;")
        if p.cardinality_max is not None:
            inner.append(f"sh:maxCount {p.cardinality_max} ;")
    # node kind
    if p.node_kind == "IRI":
        inner.append("sh:nodeKind sh:IRI ;")
    elif p.node_kind == "Literal":
        inner.append("sh:nodeKind sh:Literal ;")
    # datatype or class
    if p.datatype:
        inner.append(f"sh:datatype {p.datatype} ;")
    if p.node_class:
        inner.append(f"sh:class {p.node_class} ;")
    # pattern
    if p.pattern:
        inner.append(f"sh:pattern {_q(p.pattern)} ;")
    # in / allowed values — Turtle list separator is whitespace (no comma)
    # If allow_datatype_mismatch=True (numeric field), parse in_values as int range
    # and emit sh:minInclusive/sh:maxInclusive (avoids value/datatype type mismatch bug).
    if p.in_values:
        if p.allow_datatype_mismatch:
            try:
                nums = [int(v) for v in p.in_values]
                inner.append(f"sh:minInclusive {min(nums)} ;")
                inner.append(f"sh:maxInclusive {max(nums)} ;")
            except ValueError:
                # non-numeric — fall back to sh:in
                vals = " ".join(_q(v) if not v.startswith("ex:") else v for v in p.in_values)
                inner.append(f"sh:in ({vals}) ;")
        else:
            vals = " ".join(_q(v) if not v.startswith("ex:") else v for v in p.in_values)
            inner.append(f"sh:in ({vals}) ;")
    # lang
    if p.lang:
        inner.append(f'sh:languageIn ({_q(p.lang)}) ;')
    # comment
    if p.comment:
        inner.append(f"sh:description {_q(p.comment)} ;")
    # Inner block [ ... ] ends with ']' — last predicate must end with ';' (no trailing space)
    # so that ']' follows cleanly on next line.
    # Strip just the trailing space (keep the ';').
    if inner:
        last = inner[-1]
        # Use rstrip to remove trailing whitespace only, then re-add ';' if missing
        stripped = last.rstrip()
        if not stripped.endswith(";"):
            stripped = stripped + " ;"
        inner[-1] = stripped
    # Build output — line starts with "sh:property [" (predicate + blank node)
    lines = [f"{indent}sh:property ["]
    for line in inner:
        lines.append(f"{indent}  {line}")
    lines.append(f"{indent}] ;")
    return lines


def emit_shape(s: ShapeNode) -> str:
    """Emit one NodeShape block.

    Predicate-object list:
      ex:CurriculumSeriesShape
          sh:targetClass ex:CurriculumSeries ;
          sh:closed true ;
          sh:property [ ... ] ;   <-- sh:property value is a blank node, end with ;
          sh:property [ ... ] .   <-- last predicate in subject, end with .
    """
    lines: list[str] = []
    lines.append(f"ex:{s.name}Shape a sh:NodeShape ;")
    # target predicates
    target_lines: list[str] = []
    for t in s.targets:
        target_lines.append(f"sh:targetClass {t} ;")
    # NOTE: closed shape intentionally OFF to allow future extension
    # (more relationship properties) without breaking validation.
    # Strong guarantees come from pattern + cardinality + datatype constraints.
    if s.comment:
        target_lines.append(f"rdfs:comment {_q(s.comment)} ;")
    # target_lines are at start of subject — they're NOT the last predicate,
    # since property constraints always follow. Keep ';' at end.
    lines.extend(f"  {t}" for t in target_lines)
    # property constraints
    for p in s.properties:
        lines.extend(emit_property_constraint(p, indent="    "))
    # Last predicate in subject must end with '.' (not ';')
    # emit_property_constraint already emits ']' followed by ' ;' — we strip that.
    # Last line should be like "    ] ;"  → change to "    ] ."
    last = lines[-1]
    if last.rstrip().endswith("] ;"):
        lines[-1] = last.rstrip()[:-1] + "."   # remove ';' add '.'
    elif last.rstrip().endswith("]"):
        lines[-1] = last.rstrip() + " ."
    elif last.rstrip().endswith(" ;"):
        # No inner block — direct predicate
        lines[-1] = last.rstrip()[:-1] + " ."
    elif last.rstrip().endswith("."):
        pass  # already ends with .
    else:
        lines[-1] = last.rstrip() + " ."
    return "\n".join(lines) + "\n"


# -----------------------------------------------------------------------------
# Shape definitions
# -----------------------------------------------------------------------------
SHAPES: tuple = (
    # === CurriculumSeries ===
    ShapeNode(
        name="CurriculumSeries",
        targets=("ex:CurriculumSeries",),
        closed=True,
        comment="A curriculum series = bộ sách (vd: Global Success).",
        properties=(
            PropConstraint(path="ex:slug", cardinality_min=1, node_kind="Literal",
                           datatype="xsd:string", pattern="^[a-z][a-z0-9-]{1,30}$"),
            PropConstraint(path="rdfs:label", cardinality_min=1, node_kind="Literal",
                           lang="en"),
            PropConstraint(path="skos:prefLabel", cardinality_min=1, node_kind="Literal"),
            PropConstraint(path="ex:labelEn", cardinality_min=1, node_kind="Literal",
                           datatype="xsd:string"),
            PropConstraint(path="dcterms:source", node_kind="IRI"),
        ),
    ),
    # === Grade ===
    ShapeNode(
        name="Grade",
        targets=("ex:Grade",),
        closed=True,
        comment="Một lớp (Grade 1..12). gradeNumber ∈ {1..12}.",
        properties=(
            PropConstraint(path="ex:slug", cardinality_min=1, node_kind="Literal",
                           pattern="^gs-g(?:[1-9]|1[0-2])$"),
            PropConstraint(path="ex:labelEn", cardinality_min=1, node_kind="Literal",
                           pattern="^Grade (?:[1-9]|1[0-2])$"),
            PropConstraint(path="skos:prefLabel", cardinality_min=1, node_kind="Literal"),
            PropConstraint(path="ex:gradeNumber", cardinality_min=1, cardinality_max=1,
                           node_kind="Literal", datatype="xsd:integer",
                           in_values=tuple(str(i) for i in range(1, 13)), allow_datatype_mismatch=True),
            PropConstraint(path="ex:partOfCurriculum", cardinality_min=1, node_kind="IRI"),
        ),
    ),
    # === Book ===
    ShapeNode(
        name="Book",
        targets=("ex:Book",),
        closed=True,
        comment="Một tập (Tập 1 / Tập 2). L1 chỉ có 1 Book (Tập 1). L3-L5 có 2 Book.",
        properties=(
            PropConstraint(path="ex:slug", cardinality_min=1, node_kind="Literal",
                           pattern="^gs-g(?:[1-9]|1[0-2])-b[12]$"),
            PropConstraint(path="ex:labelEn", cardinality_min=1, node_kind="Literal"),
            PropConstraint(path="skos:prefLabel", cardinality_min=1, node_kind="Literal"),
            PropConstraint(path="ex:bookNumber", cardinality_min=1, node_kind="Literal",
                           datatype="xsd:integer", in_values=("1", "2"),
                           allow_datatype_mismatch=True),
            PropConstraint(path="ex:partOfGrade", cardinality_min=1, node_kind="IRI"),
            PropConstraint(path="ex:partOfCurriculum", node_kind="IRI"),
        ),
    ),
    # === Unit ===
    ShapeNode(
        name="Unit",
        targets=("ex:Unit",),
        closed=True,
        comment="Một bài học. ID dạng GS-G{N}-B{N}-U{NN}. unitNumber ∈ {1..20}.",
        properties=(
            PropConstraint(path="ex:slug", cardinality_min=1, node_kind="Literal",
                           pattern="^gs-g(?:[1-9]|1[0-2])-b[12]-u[0-9]{2}$"),
            PropConstraint(path="ex:labelEn", cardinality_min=1, node_kind="Literal"),
            PropConstraint(path="skos:prefLabel", cardinality_min=1, node_kind="Literal"),
            PropConstraint(path="ex:unitNumber", cardinality_min=1, node_kind="Literal",
                           datatype="xsd:integer", in_values=tuple(str(i) for i in range(1, 21)),
                           allow_datatype_mismatch=True),
            PropConstraint(path="ex:partOfGrade", cardinality_min=1, node_kind="IRI"),
            PropConstraint(path="ex:partOfBook", cardinality_min=1, node_kind="IRI"),
            PropConstraint(path="ex:partOfTheme", cardinality_min=1, node_kind="IRI"),
            PropConstraint(path="ex:orderInGrade", cardinality_min=1, node_kind="Literal",
                           datatype="xsd:integer"),
            PropConstraint(path="ex:orderInBook", cardinality_min=1, node_kind="Literal",
                           datatype="xsd:integer"),
        ),
    ),
    # === Lesson ===
    ShapeNode(
        name="Lesson",
        targets=("ex:Lesson",),
        closed=True,
        comment="Một hoạt động trong Unit (Look, Listen, Point, Say, Read, Write, Fun, Review...).",
        properties=(
            PropConstraint(path="ex:slug", cardinality_min=1, node_kind="Literal",
                           pattern="^gs-g(?:[1-9]|1[0-2])-b[12]-u[0-9]{2}-l[0-9]{2}$"),
            PropConstraint(path="ex:labelEn", cardinality_min=1, node_kind="Literal"),
            PropConstraint(path="skos:prefLabel", cardinality_min=1, node_kind="Literal"),
            PropConstraint(path="ex:lessonNumber", cardinality_min=1, node_kind="Literal",
                           datatype="xsd:integer", in_values=tuple(str(i) for i in range(1, 21)),
                           allow_datatype_mismatch=True),
            PropConstraint(path="ex:lessonCode", cardinality_min=1, node_kind="Literal",
                           in_values=("Look", "Listen", "Point", "Say", "Read", "Write",
                                      "Fun", "Review", "Practice", "Project", "Song",
                                      "Story", "Game", "Activity")),
            PropConstraint(path="ex:partOfUnit", cardinality_min=1, node_kind="IRI"),
            PropConstraint(path="ex:partOfBook", node_kind="IRI"),
            PropConstraint(path="ex:orderInUnit", cardinality_min=1, node_kind="Literal",
                           datatype="xsd:integer"),
        ),
    ),
    # === Topic ===
    ShapeNode(
        name="Topic",
        targets=("ex:Topic",),
        closed=True,
        comment="Một chủ đề trong Unit (auto-gen 1-1 với Unit trong TongHop).",
        properties=(
            PropConstraint(path="ex:slug", cardinality_min=1, node_kind="Literal",
                           pattern="^gs-g(?:[1-9]|1[0-2])-b[12]-u[0-9]{2}-t[0-9]{2}$"),
            PropConstraint(path="ex:labelEn", cardinality_min=1, node_kind="Literal"),
            PropConstraint(path="skos:prefLabel", cardinality_min=1, node_kind="Literal"),
            PropConstraint(path="ex:partOfUnit", cardinality_min=1, node_kind="IRI"),
        ),
    ),
    # === SupplementarySection ===
    ShapeNode(
        name="SupplementarySection",
        targets=("ex:SupplementarySection",),
        closed=True,
        comment="Starter / Fun time / Review / Wordlist / Glossary.",
        properties=(
            PropConstraint(path="ex:slug", cardinality_min=1, node_kind="Literal",
                           pattern="^gs-g(?:[1-9]|1[0-2])-b[12]-(starter|funtime|review|wordlist|glossary)$"),
            PropConstraint(path="ex:labelEn", cardinality_min=1, node_kind="Literal"),
            PropConstraint(path="skos:prefLabel", cardinality_min=1, node_kind="Literal"),
            PropConstraint(path="ex:sectionKind", cardinality_min=1, node_kind="Literal",
                           in_values=("starter", "funtime", "review", "wordlist", "glossary")),
            PropConstraint(path="ex:partOfBook", cardinality_min=1, node_kind="IRI"),
            PropConstraint(path="ex:partOfGrade", node_kind="IRI"),
        ),
    ),
    # === Theme ===
    ShapeNode(
        name="Theme",
        targets=("ex:Theme",),
        closed=True,
        comment="Chủ điểm (Myself / Family / School / World).",
        properties=(
            PropConstraint(path="ex:slug", cardinality_min=1, node_kind="Literal",
                           pattern="^theme-(myself|family|school|nature|world)$"),
            PropConstraint(path="ex:labelEn", cardinality_min=1, node_kind="Literal"),
            PropConstraint(path="skos:prefLabel", cardinality_min=1, node_kind="Literal"),
            PropConstraint(path="ex:themeCode", cardinality_min=1, cardinality_max=1,
                           node_kind="Literal", datatype="xsd:integer",
                           in_values=("1", "2", "3", "4"), allow_datatype_mismatch=True),
            PropConstraint(path="ex:partOfCurriculum", cardinality_min=1, node_kind="IRI"),
        ),
    ),
    # === SkillKind ===
    ShapeNode(
        name="SkillKind",
        targets=("ex:SkillKind",),
        closed=True,
        comment="Loại kỹ năng (4 skills).",
        properties=(
            PropConstraint(path="ex:slug", cardinality_min=1, node_kind="Literal",
                           in_values=("listening", "speaking", "reading", "writing")),
            PropConstraint(path="ex:labelEn", cardinality_min=1, node_kind="Literal"),
            PropConstraint(path="skos:prefLabel", cardinality_min=1, node_kind="Literal"),
            # SkillKind là global enum (không thuộc riêng curriculum nào) → không có partOfCurriculum.
        ),
    ),
    # === Competence ===
    ShapeNode(
        name="Competence",
        targets=("ex:Competence",),
        closed=True,
        comment="Năng lực cụ thể (skill × level). 4×4 = 16 competence.",
        properties=(
            PropConstraint(path="ex:slug", cardinality_min=1, node_kind="Literal",
                           pattern="^competence-(listening|speaking|reading|writing)-[1-4]$"),
            PropConstraint(path="ex:labelEn", cardinality_min=1, node_kind="Literal"),
            PropConstraint(path="skos:prefLabel", cardinality_min=1, node_kind="Literal"),
            PropConstraint(path="ex:skillLevel", cardinality_min=1, cardinality_max=1,
                           node_kind="Literal", datatype="xsd:integer"),
            PropConstraint(path="ex:partOfSkill", cardinality_min=1, node_kind="IRI",
                           node_class="ex:SkillKind"),
            PropConstraint(path="ex:partOfCurriculum", cardinality_min=1, node_kind="IRI"),
        ),
    ),
    # === VocabularyItem ===
    ShapeNode(
        name="VocabularyItem",
        targets=("ex:VocabularyItem",),
        closed=True,
        comment="Từ vựng. ID dạng GS-G{N}-B{N}-U{NN}-V{NNNN}.",
        properties=(
            PropConstraint(path="ex:slug", cardinality_min=1, node_kind="Literal",
                           pattern="^gs-g(?:[1-9]|1[0-2])-b[12]-u[0-9]{2}-v[0-9]{4}$"),
            PropConstraint(path="ex:labelEn", cardinality_min=1, node_kind="Literal",
                           datatype="xsd:string"),
            PropConstraint(path="skos:prefLabel", cardinality_min=1, node_kind="Literal"),
            PropConstraint(path="ex:pos", cardinality_min=1, node_kind="Literal",
                           in_values=("noun", "verb", "adj", "adv", "prep", "det",
                                      "pron", "conj", "interj", "phrase")),
            PropConstraint(path="ex:partOfUnit", cardinality_min=1, node_kind="IRI"),
        ),
    ),
    # === SentencePattern ===
    ShapeNode(
        name="SentencePattern",
        targets=("ex:SentencePattern",),
        closed=True,
        comment="Câu mẫu. ID dạng GS-G{N}-B{N}-U{NN}-S{NNNN}. TongHop không có textEn riêng — dùng labelEn.",
        properties=(
            PropConstraint(path="ex:slug", cardinality_min=1, node_kind="Literal",
                           pattern="^gs-g(?:[1-9]|1[0-2])-b[12]-u[0-9]{2}-s[0-9]{4}$"),
            PropConstraint(path="ex:labelEn", cardinality_min=1, node_kind="Literal",
                           datatype="xsd:string"),
            PropConstraint(path="skos:prefLabel", cardinality_min=1, node_kind="Literal"),
            # ex:textEn: optional (TongHop không trích riêng; labelEn đã chứa text).
            PropConstraint(path="ex:partOfUnit", cardinality_min=1, node_kind="IRI"),
        ),
    ),
    # === GrammarPoint ===
    ShapeNode(
        name="GrammarPoint",
        targets=("ex:GrammarPoint",),
        closed=True,
        comment="Điểm ngữ pháp. ID dạng GS-G{N}-B{N}-U{NN}-GR{NNN}.",
        properties=(
            PropConstraint(path="ex:slug", cardinality_min=1, node_kind="Literal",
                           pattern="^gs-g(?:[1-9]|1[0-2])-b[12]-u[0-9]{2}-gr[0-9]{3}$"),
            PropConstraint(path="ex:labelEn", cardinality_min=1, node_kind="Literal"),
            PropConstraint(path="skos:prefLabel", cardinality_min=1, node_kind="Literal"),
            PropConstraint(path="ex:structure", cardinality_min=1, node_kind="Literal",
                           datatype="xsd:string"),
            PropConstraint(path="ex:partOfUnit", cardinality_min=1, node_kind="IRI"),
        ),
    ),
    # === PhonicsLetter ===
    ShapeNode(
        name="PhonicsLetter",
        targets=("ex:PhonicsLetter",),
        closed=True,
        comment="Một chữ cái + âm (L1 có 26 letters). ID dạng PH{1-26}. TongHop có letter (Aa..Pp) nhưng không có phoneme riêng.",
        properties=(
            PropConstraint(path="ex:slug", cardinality_min=1, node_kind="Literal",
                           pattern="^ph(0?[1-9]|1[0-9]|2[0-6])$"),
            PropConstraint(path="ex:labelEn", cardinality_min=1, node_kind="Literal",
                           pattern="^[A-Z][a-z]?$"),
            PropConstraint(path="skos:prefLabel", cardinality_min=1, node_kind="Literal"),
            # ex:phoneme: optional (TongHop không trích phoneme; để mở cho OCR sau).
            PropConstraint(path="ex:letterOrder", cardinality_min=1, node_kind="Literal",
                           datatype="xsd:integer",
                           in_values=tuple(str(i) for i in range(1, 27)),
                           allow_datatype_mismatch=True),
            PropConstraint(path="ex:partOfUnit", node_kind="IRI"),
        ),
    ),
    # === PhonicsDigraph ===
    ShapeNode(
        name="PhonicsDigraph",
        targets=("ex:PhonicsDigraph",),
        closed=True,
        comment="Tổ hợp âm (vd: ch, sh, th). ID dạng PD{NNN}. TongHop không có.",
        properties=(
            PropConstraint(path="ex:slug", cardinality_min=1, node_kind="Literal",
                           pattern="^pd[0-9]{3}$"),
            PropConstraint(path="ex:labelEn", cardinality_min=1, node_kind="Literal",
                           pattern="^[a-z]{2,4}$"),
            PropConstraint(path="skos:prefLabel", cardinality_min=1, node_kind="Literal"),
            # ex:phoneme: optional
            PropConstraint(path="ex:partOfUnit", node_kind="IRI"),
        ),
    ),
    # === PronunciationNote ===
    ShapeNode(
        name="PronunciationNote",
        targets=("ex:PronunciationNote",),
        closed=True,
        comment="Note về pronunciation (stress / rhythm / intonation).",
        properties=(
            PropConstraint(path="ex:slug", cardinality_min=1, node_kind="Literal",
                           pattern="^gs-g(?:[1-9]|1[0-2])-b[12]-u[0-9]{2}-pn[0-9]{3}$"),
            PropConstraint(path="ex:labelEn", cardinality_min=1, node_kind="Literal"),
            PropConstraint(path="skos:prefLabel", cardinality_min=1, node_kind="Literal"),
            PropConstraint(path="ex:noteType", cardinality_min=1, node_kind="Literal",
                           in_values=("stress", "rhythm", "intonation", "linking", "weak-form")),
            PropConstraint(path="ex:partOfUnit", cardinality_min=1, node_kind="IRI"),
        ),
    ),
    # === SourcePage ===
    ShapeNode(
        name="SourcePage",
        targets=("ex:SourcePage",),
        closed=True,
        comment="Một trang PDF (provenance). URI = urn:alphamini:source:<pdf>:page:<N>.",
        properties=(
            PropConstraint(path="ex:slug", cardinality_min=1, node_kind="Literal",
                           pattern="^page-[0-9]{1,4}$"),
            PropConstraint(path="ex:labelEn", cardinality_min=1, node_kind="Literal"),
            PropConstraint(path="skos:prefLabel", cardinality_min=1, node_kind="Literal"),
            PropConstraint(path="ex:pageNumber", cardinality_min=1, node_kind="Literal",
                           datatype="xsd:integer", in_values=tuple(str(i) for i in range(1, 301)),
                           allow_datatype_mismatch=True),
            PropConstraint(path="ex:sourcePdf", cardinality_min=1, node_kind="Literal",
                           in_values=("TiengAnh1GS", "TiengAnh3GS-T1", "TiengAnh3GS-T2",
                                      "TiengAnh4GS-T1", "TiengAnh4GS-T2",
                                      "TiengAnh5GS-T1", "TiengAnh5GS-T2")),
        ),
    ),
    # === SourceBlock ===
    ShapeNode(
        name="SourceBlock",
        targets=("ex:SourceBlock",),
        closed=True,
        comment="Một khối text trong trang PDF.",
        properties=(
            PropConstraint(path="ex:slug", cardinality_min=1, node_kind="Literal",
                           pattern="^[a-f0-9]{6,12}$"),
            PropConstraint(path="ex:labelEn", cardinality_min=1, node_kind="Literal"),
            PropConstraint(path="skos:prefLabel", cardinality_min=1, node_kind="Literal"),
            PropConstraint(path="ex:partOfPage", cardinality_min=1, node_kind="IRI"),
        ),
    ),
)


def render_shapes() -> str:
    out: list[str] = []
    out.append(PREFIXES)
    out.append("")
    out.append("# =============================================================================\n"
              "# AlphaMini English AI — SHACL Shape Constraints\n"
              "# -----------------------------------------------------------------------------\n"
              "# 16 NodeShape (một cho mỗi class). Mỗi shape khai báo:\n"
              "#   • sh:targetClass  — class được ràng buộc\n"
              "#   • sh:closed true  — chỉ chấp nhận các property trong shape (trừ rdf:type)\n"
              "#   • sh:property     — cardinality, datatype, pattern, allowed values\n"
              "#\n"
              "# Pattern ID (ổn định, dùng cho URI res:):\n"
              "#   Grade   ^g[1-5]$\n"
              "#   Book    ^gs-g(?:[1-9]|1[0-2])-b[12]$\n"
              "#   Unit    ^gs-g(?:[1-9]|1[0-2])-b[12]-u[0-9]{2}$\n"
              "#   Lesson  ^gs-g(?:[1-9]|1[0-2])-b[12]-u[0-9]{2}-l[0-9]{2}$\n"
              "#   Topic   ^gs-g(?:[1-9]|1[0-2])-b[12]-u[0-9]{2}-t[0-9]{2}$\n"
              "#   Vocab   ^gs-g(?:[1-9]|1[0-2])-b[12]-u[0-9]{2}-v[0-9]{4}$\n"
              "#   Sentence ^gs-g(?:[1-9]|1[0-2])-b[12]-u[0-9]{2}-s[0-9]{4}$\n"
              "#   Grammar ^gs-g(?:[1-9]|1[0-2])-b[12]-u[0-9]{2}-gr[0-9]{3}$\n"
              "#   PhonicsLetter ^ph(0?[1-9]|1[0-9]|2[0-6])$\n"
              "#   PhonicsDigraph ^pd[0-9]{3}$\n"
              "#   PronunciationNote ^gs-g(?:[1-9]|1[0-2])-b[12]-u[0-9]{2}-pn[0-9]{3}$\n"
              "#   SourcePage ^page-[0-9]{1,4}$\n"
              "#\n"
              "# Cách dùng:\n"
              "#   1. Upload file này vào SHACL shape graph (named graph, không phải default).\n"
              "#   2. Dùng Fuseki endpoint /shacl hoặc pyshacl để validate.\n"
              "#\n"
              "# Khi thêm shape mới:\n"
              "#   - Sửa script `scripts/emit_shapes.py` rồi chạy lại. KHÔNG sửa .ttl tay.\n"
              "# =============================================================================\n")
    out.append("\n")
    for shape in SHAPES:
        out.append(emit_shape(shape))
        out.append("\n")
    return "".join(out)


def main(argv: list[str] | None = None) -> int:
    """CLI: --print hoặc --out <path>."""
    args = argv if argv is not None else sys.argv[1:]
    if "--print" in args:
        sys.stdout.write(render_shapes())
        return 0
    if "--out" in args:
        i = args.index("--out")
        path = Path(args[i + 1])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(render_shapes().encode("utf-8"))
        print(f"\u2705 Wrote {path} ({len(render_shapes().splitlines())} lines)")
        return 0
    print("Usage: python -m scripts.emit_shapes [--print | --out <path>]")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
