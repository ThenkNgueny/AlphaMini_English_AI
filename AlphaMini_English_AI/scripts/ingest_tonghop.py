"""DEPRECATED — Parse `TaiLieu/TongHop-Global-Success.md` thành Turtle, upload lên Fuseki.

⚠ Script này đã DEPRECATED sau khi `scripts/ingest_book.py` (Phase 5/6)
ra đời (2026-09-13). Hiện KHÔNG còn được dùng trong base; giữ lại làm
historical record cho Phase 4 pipeline.

Lộ trình A (TongHop nhanh) — không cần OCR PDF. Nguồn duy nhất:
    TaiLieu/TongHop-Global-Success.md (710 dòng, đã được tác giả tổng hợp).

Schema tham chiếu (đã có, KHÔNG sửa):
    ontology/education.ttl
        Class:   ex:CurriculumSeries, ex:Grade, ex:Volume, ex:Section,
                 ex:Unit, ex:Topic, ex:Theme,
                 ex:PedagogicalEntity, ex:PhonicsLetter, ex:VocabularyItem,
                 ex:SentencePattern, ex:Competence
        Property: ex:partOfCurriculum, ex:partOfGrade, ex:partOfVolume,
                  ex:hasSection, ex:partOfUnit,
                  ex:hasTopic, ex:partOfTheme,
                  ex:teachesVocabulary, ex:teachesPattern, ex:teachesPhonics,
                  ex:developsCompetence
        Data:     ex:labelEn (xsd:string), ex:labelVi (xsd:string)
                  ex:slug (xsd:string)
                  ex:partOfSpeech (xsd:string)

URI policy:
    TBox:  https://alphamini.edu.vn/ontology#X       (dùng CURIE `ex:`)
    ABox:  https://alphamini.edu.vn/resource/X     (dùng CURIE `res:`)

Named graph output:
    urn:alphamini:tonghop:global-success

Usage:
    python -m scripts.ingest_tonghop                       # upload
    python -m scripts.ingest_tonghop --dry-run --out tmp.ttl   # chỉ build
    python -m scripts.ingest_tonghop --reset                  # drop graph trước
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

# === Prefix block (Turtle) =============================================
PREFIX_TTL = """\
@prefix owl:     <http://www.w3.org/2002/07/owl#> .
@prefix rdf:     <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix rdfs:    <http://www.w3.org/2000/01/rdf-schema#> .
@prefix xsd:     <http://www.w3.org/2001/XMLSchema#> .
@prefix skos:    <http://www.w3.org/2004/02/skos/core#> .
@prefix ex:      <https://alphamini.edu.vn/ontology#> .
@prefix res:     <https://alphamini.edu.vn/resource/> .

"""

log = logging.getLogger("ingest_tonghop")


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass
class Vocab:
    label_en: str
    pos: str = "noun"           # default; L3-5 TongHop không gán POS → để 'noun'
    slug: str = ""

@dataclass
class SentencePattern:
    text_en: str
    slug: str = ""

@dataclass
class PhonicsLetter:
    letter: str                 # "Aa"
    slug: str = ""

@dataclass
class Topic:
    label_en: str               # ví dụ "Hello!" (Unit 1 L3) hoặc "Hello" (tùy Unit)
    slug: str = ""

@dataclass
class Unit:
    grade: int                   # 1..5
    volume: int                  # 1 hoặc 2 (L1 = 1)
    number: int                  # 1..20
    title: str                   # "Hello", "My family"
    theme: str = ""              # ThemeMyself/School/Family/World
    topics: list[Topic] = field(default_factory=list)
    vocab: list[Vocab] = field(default_factory=list)
    sentences: list[SentencePattern] = field(default_factory=list)
    phonics: list[PhonicsLetter] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def slugify(text: str, maxlen: int = 32) -> str:
    s = text.strip().lower()
    s = _SLUG_RE.sub("-", s).strip("-")
    if len(s) > maxlen:
        s = s[:maxlen].rstrip("-")
    return s or "x"


def parse_l1_table(md_lines: list[str], themes: dict[int, str] | None = None) -> list[Unit]:
    """Lớp 1: table `| Unit | Chủ đề | Phonics | Từ vựng | Mẫu câu |` (lines 35-52)."""
    units: list[Unit] = []
    if themes is None:
        themes = parse_l1_themes()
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
            unit = Unit(grade=1, volume=1, number=num,
                        title=topic_vi or f"Unit {num}",
                        theme=themes.get(num, "ThemeMyself"))
            # L1: 1 Unit = 1 chủ đề → 1 Topic
            unit.topics.append(Topic(label_en=topic_vi, slug=slugify(topic_vi)))
            # Phonics (1 chữ cái cho mỗi Unit)
            if phonics:
                unit.phonics.append(PhonicsLetter(letter=phonics.strip(),
                                                  slug=phonics.strip().lower()))
            # Vocab (comma list)
            for word in [w.strip() for w in vocab_text.split(",") if w.strip()]:
                unit.vocab.append(Vocab(label_en=word, slug=slugify(word)))
            # Sentence pattern (extract backtick-quoted)
            for sent in re.findall(r"`([^`]+)`", sentence_text):
                unit.sentences.append(SentencePattern(
                    text_en=sent.strip(), slug=slugify(sent)))
            units.append(unit)
    return units


_UNIT_RE = re.compile(r"^### Unit (\d+) [\-–—] ?(.+?)\s*$")


# Theme mapping từ TongHop labels (chủ điểm) → TBox Theme instance
_THEME_MAP = {
    "Me and My Friends": "ThemeMyself",
    "Me and My School": "ThemeSchool",
    "Me and My Family": "ThemeFamily",
    "Me and the World Around": "ThemeWorld",
}
# Sub-section trong TongHop dạng `## N.1. Cấu trúc chương trình` chứa outline.
# L3: `- Chủ điểm \`Me and My Friends\`: Unit 1–5.`
# L4/L5: `- \`Me and My Friends\`: Unit 1-5.`
_THEME_LINE_RE = re.compile(
    r"^- (?:Chủ điểm )?`([^`]+)`:\s*Unit\s+(\d+)[-–](\d+)\s*\.?\s*$"
)


def parse_l35_themes(md_lines: list[str], grade: int) -> dict[int, str]:
    """Trả {unit_number: ThemeXxx} cho L3-5 dựa trên outline `## N.1.`."""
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


def parse_l1_themes() -> dict[int, str]:
    """L1: TongHop không có Theme mapping rõ; fallback tất cả → ThemeMyself."""
    return {n: "ThemeMyself" for n in range(1, 17)}


def parse_l35_units(md_lines: list[str], grade: int,
                     themes: dict[int, str] | None = None) -> list[Unit]:
    """Lớp 3-5: `### Unit N - title` format, volume từ sub-section `## N.2.` / `## N.3.`.

    ``themes`` (optional): precomputed {unit_number: ThemeXxx} — dùng ``parse_l35_themes``.
    """
    units: list[Unit] = []
    if themes is None:
        themes = parse_l35_themes(md_lines, grade)
    current_vol = 1
    current_unit: Unit | None = None
    in_l35_section = False

    for line in md_lines:
        # Phát hiện section L3-5: `## 3.x`, `## 4.x`, `## 5.x`
        # TongHop dùng format `## N.1.` (cấu trúc) + `## N.2. Unit 1–10` + `## N.3. Unit 11–20`.
        # Volume mapping: Unit 1–10 → vol 1, Unit 11–20 → vol 2 (khớp outline Tập 1 / Tập 2).
        m_h = re.match(rf"^## {grade}\.(\d+)\. ", line)
        if m_h:
            in_l35_section = True
            sub = int(m_h.group(1))
            # sub 2 → Unit 1–10 (Tập 1); sub 3 → Unit 11–20 (Tập 2); sub 1 → outline (giữ vol cũ)
            if sub == 2:
                current_vol = 1
            elif sub == 3:
                current_vol = 2
            current_unit = None
            continue
        # Sau khi qua L3-5 section, các heading khác (## 6.x tổng hợp) dừng lại
        if re.match(r"^## \d+\.\d+\. ", line) and not re.match(
                rf"^## {grade}\.\d+\. ", line):
            in_l35_section = False
            current_unit = None
            continue
        if not in_l35_section:
            continue
        # Parse Unit header
        m_unit = _UNIT_RE.match(line)
        if m_unit:
            num = int(m_unit.group(1))
            title = m_unit.group(2).strip()
            current_unit = Unit(grade=grade, volume=current_vol, number=num,
                                title=title,
                                theme=themes.get(num, "ThemeMyself"))
            # L3-5: 1 Unit = 1 Topic với label = title (tách riêng để query theo chủ đề)
            current_unit.topics.append(
                Topic(label_en=title, slug=slugify(title)))
            units.append(current_unit)
            continue
        # Parse bullet trong Unit
        if current_unit is None:
            continue
        stripped = line.lstrip("- ").strip()
        if stripped.startswith("Từ vựng"):
            # "Từ vựng: w1, w2, ..." hoặc "Từ vựng/chủ đề: ..."
            payload = stripped.split(":", 1)[1] if ":" in stripped else ""
            for word in [w.strip().rstrip(".") for w in payload.split(",") if w.strip()]:
                # Bỏ các cụm chứa dấu gạch ngang nhiều từ (vd "Monday–Sunday") → tách
                for sub in re.split(r"[–—;]", word):
                    sub = sub.strip()
                    if sub and len(sub) <= 40 and re.search(r"[A-Za-z]", sub):
                        current_unit.vocab.append(
                            Vocab(label_en=sub, slug=slugify(sub)))
        elif stripped.startswith("Mẫu câu"):
            payload = stripped.split(":", 1)[1] if ":" in stripped else ""
            for sent in re.findall(r"`([^`]+)`", payload):
                sent = sent.strip()
                if sent:
                    current_unit.sentences.append(
                        SentencePattern(text_en=sent, slug=slugify(sent)))
        elif stripped.startswith("Chức năng"):
            # Chức năng: chào hỏi, ... → có thể map sang theme/skill
            # Bỏ qua: gắn Theme sau bằng heuristics
            pass
    return units


# ---------------------------------------------------------------------------
# Turtle emission
# ---------------------------------------------------------------------------

def _esc(s: str) -> str:
    """Escape Turtle string literal."""
    return s.replace("\\", "\\\\").replace('"', '\\"')


def _sep(last: bool) -> str:
    return "." if last else ";"


def emit_units(units: list[Unit]) -> str:
    """Render units list thành Turtle body.

    Property chain ngăn cách bằng `;`, statement cuối cùng bằng `.`
    (đúng Turtle spec — parser reject EOF sau `;`).
    """
    out: list[str] = []
    seen_vocab: dict[str, str] = {}   # slug → res URI
    seen_sent: dict[str, str] = {}
    seen_phon: dict[str, str] = {}

    # Top-level curriculum series instance
    out.append("res:GlobalSuccess a ex:CurriculumSeries ;")
    out.append('    ex:labelEn "Global Success" ;')
    out.append('    ex:labelVi "Global Success" .')
    out.append("")

    # PhonicsLetter L1 master list (15 chữ cái) - xuất đầu để tham chiếu
    out.append("# === Phonics letters (Grade 1 master) ===")
    phon_seen: set[str] = set()
    for u in units:
        if u.grade != 1:
            continue
        for p in u.phonics:
            if p.letter in phon_seen:
                continue
            phon_seen.add(p.letter)
            uri = f"res:phon-{slugify(p.letter)}"
            seen_phon[p.letter] = uri
            out.append(f"{uri} a ex:PhonicsLetter ;")
            out.append(f'    ex:labelEn "{_esc(p.letter)}" ;')
            out.append(f'    ex:labelVi "{_esc(p.letter)}" ;')
            out.append(f'    ex:slug "{_esc(p.letter.lower())}" .')
    out.append("")

    # Unit-level emission
    out.append("# === Units / Topics / Vocabulary / Sentence patterns ===")
    for u in units:
        unit_uri = f"res:GS-G{u.grade}-U{u.number:02d}"
        vol_uri = f"res:GS-G{u.grade}V{u.volume}"
        grade_uri = f"res:Grade{u.grade}"

        # Volume instance (lazy)
        out.append(f"{vol_uri} a ex:Volume ;")
        out.append(f"    ex:partOfGrade {grade_uri} ;")
        out.append(f'    ex:labelEn "Grade {u.grade} Volume {u.volume}" ;')
        out.append(f'    ex:labelVi "Lớp {u.grade} - Tập {u.volume}" .')
        out.append("")

        # Unit — build prop list, separators thống nhất (last = ".")
        unit_props: list[str] = []
        unit_props.append(f"    ex:partOfVolume {vol_uri}")
        unit_props.append(f"    ex:partOfGrade {grade_uri}")
        if u.theme:
            unit_props.append(f"    ex:partOfTheme res:{u.theme}")
        unit_props.append(f'    ex:labelEn "{_esc(u.title)}"')
        unit_props.append(f'    ex:labelVi "{_esc(u.title)}"')
        unit_props.append(f'    ex:slug "{_esc(slugify(u.title))}"')
        if u.topics:
            topic_uri = f"{unit_uri}-T01"
            unit_props.append(f"    ex:hasTopic {topic_uri}")
            unit_props.append(f'    ex:labelEn "{_esc(u.title)}"')
        # Stitch: last prop ends with ".", others end with ";"
        stitched = []
        for i, p in enumerate(unit_props):
            sep = "." if i == len(unit_props) - 1 else ";"
            stitched.append(f"{p} {sep}")
        out.append(f"{unit_uri} a ex:Unit ;")
        out.extend(stitched)
        out.append("")

        # Topic
        if u.topics:
            t = u.topics[0]
            topic_uri = f"{unit_uri}-T01"
            out.append(f"{topic_uri} a ex:Topic ;")
            out.append(f"    ex:partOfUnit {unit_uri} ;")
            out.append(f'    ex:labelEn "{_esc(t.label_en)}" ;')
            out.append(f'    ex:labelVi "{_esc(t.label_en)}" ;')
            out.append(f'    ex:slug "{_esc(t.slug)}" .')
            out.append("")

        # Vocabulary
        for v in u.vocab:
            if v.slug in seen_vocab:
                vocab_uri = seen_vocab[v.slug]
            else:
                vocab_uri = f"res:GS-G{u.grade}-VOC-{v.slug}"
                seen_vocab[v.slug] = vocab_uri
                out.append(f"{vocab_uri} a ex:VocabularyItem ;")
                out.append(f"    ex:partOfUnit {unit_uri} ;")
                out.append(f'    ex:labelEn "{_esc(v.label_en)}" ;')
                out.append(f'    ex:labelVi "{_esc(v.label_en)}" ;')
                out.append(f'    ex:slug "{_esc(v.slug)}" ;')
                out.append(f'    ex:partOfSpeech "{_esc(v.pos)}" .')
                out.append("")
            out.append(f"{unit_uri} ex:teachesVocabulary {vocab_uri} .")

        # Sentence patterns
        for s in u.sentences:
            key = f"{u.grade}-{s.slug}"
            if key in seen_sent:
                sent_uri = seen_sent[key]
            else:
                sent_uri = f"res:GS-G{u.grade}-SENT-{s.slug}"
                seen_sent[key] = sent_uri
                out.append(f"{sent_uri} a ex:SentencePattern ;")
                out.append(f"    ex:partOfUnit {unit_uri} ;")
                out.append(f'    ex:labelEn "{_esc(s.text_en)}" ;')
                out.append(f'    ex:labelVi "{_esc(s.text_en)}" ;')
                out.append(f'    ex:slug "{_esc(s.slug)}" .')
                out.append("")
            out.append(f"{unit_uri} ex:teachesPattern {sent_uri} .")

        # Phonics (chỉ L1)
        for p in u.phonics:
            if p.letter in seen_phon:
                phon_uri = seen_phon[p.letter]
            else:
                phon_uri = f"res:phon-{slugify(p.letter)}"
                seen_phon[p.letter] = phon_uri
                out.append(f"{phon_uri} a ex:PhonicsLetter ;")
                out.append(f'    ex:labelEn "{_esc(p.letter)}" ;')
                out.append(f'    ex:labelVi "{_esc(p.letter)}" ;')
                out.append(f'    ex:slug "{_esc(p.letter.lower())}" .')
                out.append("")
            out.append(f"{unit_uri} ex:teachesPhonics {phon_uri} .")
    return "\n".join(out)


def emit_grade_skeleton() -> str:
    """Emit Grade1..Grade5 skeleton (Grade 2 chừa rỗng theo chốt user)."""
    out = ["# === Grade skeleton ==="]
    for g in (1, 2, 3, 4, 5):
        out.append(f"res:Grade{g} a ex:Grade ;")
        out.append("    ex:partOfCurriculum res:GlobalSuccess ;")
        out.append(f'    ex:labelEn "Grade {g}" ;')
        out.append(f'    ex:labelVi "Lớp {g}" ;')
        out.append(f'    ex:slug "g{g}" .')
        out.append("")
    return "\n".join(out)


_THEMES = [
    ("ThemeMyself", "Myself", "Bản thân"),
    ("ThemeFamily", "Family", "Gia đình"),
    ("ThemeSchool", "School", "Trường học"),
    ("ThemeWorld", "World", "Thế giới xung quanh"),
]


def emit_themes() -> str:
    """Emit ThemeXxx skeleton (Myself/Family/School/World)."""
    out = ["# === Theme skeleton ==="]
    for uri_short, label_en, label_vi in _THEMES:
        out.append(f"res:{uri_short} a ex:Theme ;")
        out.append("    ex:partOfCurriculum res:GlobalSuccess ;")
        out.append(f'    ex:labelEn "{label_en}" ;')
        out.append(f'    ex:labelVi "{label_vi}" ;')
        out.append(f'    ex:slug "{label_en.lower()}" .')
        out.append("")
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Parse TongHop-Global-Success.md → Turtle → Fuseki.",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fuseki", default="http://localhost:3030",
                    help="Fuseki endpoint")
    ap.add_argument("--dataset", default="AlphaminiEnglishAi",
                    help="Fuseki dataset name")
    ap.add_argument("--graph", default=GRAPH_URI,
                    help="Target named graph URI")
    ap.add_argument("--source", type=Path, default=TONGHOP_MD,
                    help="Path to TongHop .md file")
    ap.add_argument("--dry-run", action="store_true",
                    help="Build Turtle only; skip Fuseki upload")
    ap.add_argument("--out", type=Path,
                    help="Save Turtle to file (always written when given)")
    ap.add_argument("--reset", action="store_true",
                    help="DROP target graph before upload")
    ap.add_argument("--verbose", "-v", action="store_true",
                    help="verbose logging")
    args = ap.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if not args.source.exists():
        log.error("TongHop source not found: %s", args.source)
        return 1

    md_lines = args.source.read_text(encoding="utf-8").splitlines()
    log.info("Reading %s (%d lines)", args.source, len(md_lines))

    # Parse all grades
    units_l1 = parse_l1_table(md_lines)
    log.info("L1: %d units", len(units_l1))
    themes_l3 = parse_l35_themes(md_lines, 3)
    themes_l4 = parse_l35_themes(md_lines, 4)
    themes_l5 = parse_l35_themes(md_lines, 5)
    log.info("Themes parsed: L3=%d, L4=%d, L5=%d",
             len(themes_l3), len(themes_l4), len(themes_l5))
    units_l3 = parse_l35_units(md_lines, 3, themes_l3)
    units_l4 = parse_l35_units(md_lines, 4, themes_l4)
    units_l5 = parse_l35_units(md_lines, 5, themes_l5)
    log.info("L3: %d units, L4: %d units, L5: %d units",
             len(units_l3), len(units_l4), len(units_l5))

    units = units_l1 + units_l3 + units_l4 + units_l5
    log.info("Total units: %d", len(units))
    n_vocab = sum(len(u.vocab) for u in units)
    n_sent = sum(len(u.sentences) for u in units)
    n_phon = sum(len(u.phonics) for u in units)
    log.info("Total vocab=%d, sentences=%d, phonics=%d",
             n_vocab, n_sent, n_phon)

    # Build Turtle
    body_parts = [
        PREFIX_TTL,
        emit_grade_skeleton(),
        emit_themes(),
        emit_units(units),
    ]
    ttl = "\n".join(body_parts)

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        # Force LF line endings — rdflib strict-mode rejects bare \r in Turtle.
        args.out.write_bytes(ttl.encode("utf-8"))
        log.info("Wrote Turtle to %s (%d bytes)", args.out, len(ttl))

    if args.dry_run:
        log.info("--dry-run set; skipping upload")
        return 0

    # Upload
    fc = FusekiClient(endpoint=args.fuseki, dataset=args.dataset)
    if not fc.ping():
        log.error("Cannot reach Fuseki at %s", args.fuseki)
        return 2

    if args.reset:
        log.info("DROP graph %s", args.graph)
        fc.drop_named_graph(args.graph)

    log.info("Uploading Turtle (%d bytes) to graph %s",
             len(ttl.encode("utf-8")), args.graph)
    status = fc.upload_turtle(ttl, graph=args.graph)
    log.info("Upload HTTP %d", status)
    if status not in (200, 201, 204):
        log.error("Upload failed: HTTP %d", status)
        return 2

    # Verify by counting
    n = fc.count_triples(graph=args.graph)
    log.info("Graph %s now contains %d triples", args.graph, n)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
