"""Build ABox cho toàn bộ 7 PDF (1 L1 + 6 L3/L4/L5 Tap 1+2).

Pipeline:
  1. Render PDF pages → PNG bytes (pypdfium2, scale=2.0).
  2. PaddleOCR v6 medium EN+VI → text + bbox.
  3. Parse text theo heuristic:
     - Unit title: dòng bắt đầu "Unit N"
     - Topic: tiêu đề sau "Unit N"
     - Vocab: danh sách từ vựng (1 từ/dòng, có thể kèm POS)
     - Sentence: các câu mẫu (đặt sau "Sentence:" hoặc cuối unit)
     - Phonics: 1 chữ cái cho L1
  4. Emit Turtle ABox (URIs khớp TBox mới).

Output:
  Named graph `urn:alphamini:pdf-full:global-success` chứa ABox + SourcePage.

Time estimate: ~57s/page CPU × 556 pages = ~8.8 giờ (PaddleOCR v6 medium).

Usage:
  python -m scripts.build_abox_full --pdf TaiLieu/Tieng-Anh-1-Global-Success-fix.pdf --grade 1 --book 1
  python -m scripts.build_abox_full --all     # full 7 PDFs
  python -m scripts.build_abox_full --dry-run --out tmp.ttl
"""
from __future__ import annotations

import argparse
import io
import logging
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.kb.fuseki_client import FusekiClient  # noqa: E402

GRAPH_URI = "urn:alphamini:pdf-full:global-success"

PREFIX_TTL = """\
@prefix owl:     <http://www.w3.org/2002/07/owl#> .
@prefix rdf:     <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix rdfs:    <http://www.w3.org/2000/01/rdf-schema#> .
@prefix xsd:     <http://www.w3.org/2001/XMLSchema#> .
@prefix skos:    <http://www.w3.org/2004/02/skos/core#> .
@prefix ex:      <https://alphamini.edu.vn/ontology#> .
@prefix res:     <https://alphamini.edu.vn/resource/> .
@base            <https://alphamini.edu.vn/resource/> .

"""

log = logging.getLogger("build_abox_full")


@dataclass
class ExtractedUnit:
    grade: int
    book_number: int
    unit_number: int
    title: str
    theme: str = "ThemeMyself"
    vocab: list[tuple[str, str]] = field(default_factory=list)  # (word, pos)
    sentences: list[str] = field(default_factory=list)
    phonics: list[str] = field(default_factory=list)
    page_start: int = 0
    page_end: int = 0


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

def render_page_bytes(pdf, page_index: int, scale: float = 2.0) -> bytes:
    """Render 1 PDF page → PNG bytes (pypdfium2)."""
    import pypdfium2 as pdfium

    page = pdf[page_index]
    pil = page.render(scale=scale).to_pil()
    buf = io.BytesIO()
    pil.save(buf, format="PNG")
    return buf.getvalue()


# ---------------------------------------------------------------------------
# OCR
# ---------------------------------------------------------------------------

def ocr_page(backend, image_bytes: bytes, page_number: int) -> list[str]:
    """OCR 1 page → list of text lines (in reading order)."""
    from src.ingestion.ocr_backend import OcrResult

    result: OcrResult = backend.recognize(image_bytes, page_number=page_number)
    # Group words into lines by Y-coordinate (cheap heuristic).
    lines: list[list[str]] = []
    if not result.words:
        return []
    # Words are already in reading order from PaddleOCR.
    # Group: same y-band (within 20px) → same line.
    cur_words: list[str] = []
    cur_y: float | None = None
    for w in result.words:
        if w.bbox and len(w.bbox) >= 4:
            # bbox is 4-corner polygon; take top-left y.
            try:
                y = float(w.bbox[0][1]) if isinstance(w.bbox[0], (list, tuple)) else float(w.bbox[1])
            except (TypeError, IndexError, ValueError):
                y = cur_y if cur_y is not None else 0.0
        else:
            y = cur_y if cur_y is not None else 0.0
        if cur_y is None or abs(y - cur_y) < 25:
            cur_words.append(w.text)
            cur_y = y if cur_y is None else cur_y
        else:
            if cur_words:
                lines.append(cur_words)
            cur_words = [w.text]
            cur_y = y
    if cur_words:
        lines.append(cur_words)
    return [" ".join(ws) for ws in lines]


# ---------------------------------------------------------------------------
# Parsing heuristics
# ---------------------------------------------------------------------------

_UNIT_RE = re.compile(
    r"^\s*Unit\s+(\d+)\s*[:\-–—]?\s*(.*)$",
    re.IGNORECASE,
)
_SECTION_RE = re.compile(
    r"^\s*(?:Sentence Patterns?|M[ẫa]u c[âa]u|Vocabulary|T[ừv] v[ựu]ng|Phonics|Letters?|Ch[ủu] c[áa]i|Look|Listen|Point|Say|Read|Write|Fun|Review|Practice|Project|Song|Wordlist|Glossary)\b",
    re.IGNORECASE,
)
_WORD_RE = re.compile(r"^[A-Za-z][A-Za-z'\-]*$")


def parse_unit_from_pages(text_lines: list[list[str]]) -> ExtractedUnit | None:
    """Heuristic parse of pages → ExtractedUnit (one unit per chunk)."""
    if not text_lines:
        return None
    full_text = "\n".join(text_lines)

    # Find Unit header
    unit_no: int | None = None
    title: str = ""
    for line in text_lines:
        m = _UNIT_RE.match(line.strip())
        if m:
            unit_no = int(m.group(1))
            tail = m.group(2).strip().strip(":").strip()
            if tail:
                title = tail
            break

    if unit_no is None:
        return None

    # Extract vocab list: lines after "Vocabulary" / "Từ vựng" header
    vocab: list[tuple[str, str]] = []
    in_vocab = False
    for line in text_lines:
        s = line.strip()
        if not s:
            continue
        if re.match(r"^\s*(Vocabulary|T[ừv] v[ựu]ng)\b", s, re.IGNORECASE):
            in_vocab = True
            continue
        if _SECTION_RE.match(s):
            in_vocab = False
            continue
        if in_vocab:
            # Vocab line = comma-separated words, optional POS in (n)/(v)/(adj)
            for piece in re.split(r"[,;]", s):
                word = piece.strip().strip(".")
                # Strip POS marker
                word = re.sub(r"\s*\(([^)]+)\)\s*$", "", word)
                if _WORD_RE.match(word):
                    pos = "noun"  # default
                    vocab.append((word, pos))

    # Extract sentence patterns
    sentences: list[str] = []
    in_sent = False
    for line in text_lines:
        s = line.strip()
        if not s:
            continue
        if re.match(r"^\s*(Sentence Patterns?|M[ẫa]u c[âa]u)\b", s, re.IGNORECASE):
            in_sent = True
            continue
        if _SECTION_RE.match(s):
            in_sent = False
            continue
        if in_sent and len(s) > 3 and re.search(r"[.!?]", s):
            sentences.append(s)

    # Phonics (L1 only): find single letter tokens
    phonics: list[str] = []
    if re.search(r"\bPhonics\b|\bCh[ữu] c[áa]i\b", full_text, re.IGNORECASE):
        for line in text_lines:
            for w in line.split():
                if _WORD_RE.match(w) and len(w) <= 3 and w[0].isupper():
                    if w not in phonics:
                        phonics.append(w)

    return ExtractedUnit(
        grade=0, book_number=0, unit_number=unit_no,
        title=title or f"Unit {unit_no}",
        vocab=vocab, sentences=sentences, phonics=phonics,
    )


# ---------------------------------------------------------------------------
# PDF → ExtractedUnits
# ---------------------------------------------------------------------------

def process_pdf(
    pdf_path: Path, grade: int, book_number: int, ocr_backend,
    volume_rule, max_pages: int | None = None,
) -> list[ExtractedUnit]:
    """Process 1 PDF → list of ExtractedUnit."""
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(str(pdf_path))
    n_pages = len(pdf)
    if max_pages:
        n_pages = min(n_pages, max_pages)
    log.info("Processing %s (%d pages, grade=%d book=%d)",
             pdf_path.name, n_pages, grade, book_number)

    units: list[ExtractedUnit] = []
    page_chunk_lines: list[list[str]] = []
    cur_unit_no: int | None = None
    t0 = time.time()

    for pi in range(n_pages):
        img_bytes = render_page_bytes(pdf, pi, scale=2.0)
        lines = ocr_page(ocr_backend, img_bytes, page_number=pi + 1)
        page_chunk_lines.append(lines)

        # Check if this page starts a new unit
        page_text = "\n".join(lines)
        m = _UNIT_RE.search(page_text)
        if m and (cur_unit_no is None or int(m.group(1)) != cur_unit_no):
            # Flush previous chunk as a unit (if any)
            if cur_unit_no is not None:
                flat_lines = [l for chunk in page_chunk_lines[:-1] for l in chunk]
                eu = parse_unit_from_pages(flat_lines)
                if eu:
                    eu.grade = grade
                    eu.book_number = book_number
                    eu.page_start = pi  # approx
                    eu.page_end = pi
                    units.append(eu)
            # Start new chunk from this page
            cur_unit_no = int(m.group(1))
            page_chunk_lines = [lines]
        # Progress
        if (pi + 1) % 10 == 0 or pi == n_pages - 1:
            elapsed = time.time() - t0
            rate = (pi + 1) / elapsed if elapsed > 0 else 0
            eta = (n_pages - pi - 1) / rate if rate > 0 else 0
            log.info("  page %d/%d (%.1f s/page, ETA %.0f s)",
                     pi + 1, n_pages, 1 / rate if rate > 0 else 0, eta)

    # Flush last chunk
    if page_chunk_lines and cur_unit_no is not None:
        flat_lines = [l for chunk in page_chunk_lines for l in chunk]
        eu = parse_unit_from_pages(flat_lines)
        if eu:
            eu.grade = grade
            eu.book_number = book_number
            eu.page_start = n_pages
            eu.page_end = n_pages
            units.append(eu)

    # Apply volume rule (L1 → V1; L3-5 U01-10 → V1, U11-20 → V2)
    for eu in units:
        eu.book_number = volume_rule(eu.grade, eu.unit_number)

    log.info("Extracted %d units from %s", len(units), pdf_path.name)
    return units


# ---------------------------------------------------------------------------
# Turtle emission (reuse build_abox structure)
# ---------------------------------------------------------------------------

def emit_all(units: list[ExtractedUnit]) -> str:
    """Emit ABox Turtle from ExtractedUnit list. Same structure as build_abox."""
    from scripts.build_abox import (
        CURRICULUM_URI, PREFIX_TTL as _PT,
        emit_curriculum, emit_grade, emit_book, emit_theme,
        emit_unit_and_topic, emit_vocab_item, emit_sentence,
        emit_phonics_letter, vocab_uri, sentence_uri, phonics_uri,
    )
    out: list[str] = [_PT]
    out.extend(["# === Curriculum ===", *emit_curriculum(), ""])

    grades = sorted({u.grade for u in units})
    out.append("# === Grades ===")
    for g in grades:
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

    out.append("# === Books ===")
    books = sorted({(u.grade, u.book_number) for u in units})
    for g, v in books:
        out.extend(emit_book(g, v))
        out.append("")

    out.append("# === Units + Topics ===")
    for u in units:
        # Build a Unit dataclass-like proxy for emit_unit_and_topic
        from scripts.build_abox import Unit as _Unit
        proxy = _Unit(grade=u.grade, number=u.unit_number, title=u.title,
                      book_number=u.book_number, theme=u.theme)
        out.extend(emit_unit_and_topic(proxy))
        out.append("")

    out.append("# === Vocabulary / Sentences / Phonics ===")
    voc_count: dict[tuple[int, int], int] = {}
    sent_count: dict[tuple[int, int], int] = {}
    phon_seen: set[str] = set()
    phon_idx = 0
    for u in units:
        key_v = (u.grade, u.book_number)
        voc_count[key_v] = voc_count.get(key_v, 0)
        sent_count[key_v] = sent_count.get(key_v, 0)

        for word, pos in u.vocab:
            voc_count[key_v] += 1
            n = voc_count[key_v]
            uri = vocab_uri(u.grade, u.book_number, u.unit_number, n)
            out.extend(emit_vocab_item(uri, word, pos,
                                       u.grade, u.book_number, u.unit_number, n))
            out.append("")
        for sent in u.sentences:
            sent_count[key_v] += 1
            n = sent_count[key_v]
            uri = sentence_uri(u.grade, u.book_number, u.unit_number, n)
            out.extend(emit_sentence(uri, sent,
                                     u.grade, u.book_number, u.unit_number, n))
            out.append("")
        for letter in u.phonics:
            if letter in phon_seen:
                continue
            phon_seen.add(letter)
            phon_idx += 1
            out.extend(emit_phonics_letter(phon_idx, letter))
            out.append("")

    return "\n".join(out)


# ---------------------------------------------------------------------------
# PDF → grade/book mapping
# ---------------------------------------------------------------------------

def pdf_grade_book(filename: str) -> tuple[int, int | None]:
    """Map PDF filename → (grade, book_number).

    book_number is None if not deterministic (L1).
    """
    n = filename.lower()
    m_g = re.search(r"tieng[- ]?anh[- ]?(\d)", n)
    if not m_g:
        raise ValueError(f"Cannot infer grade from {filename}")
    grade = int(m_g.group(1))
    if grade == 1:
        return grade, 1
    if "tap-1" in n or "tap 1" in n or "tap1" in n:
        return grade, 1
    if "tap-2" in n or "tap 2" in n or "tap2" in n:
        return grade, 2
    raise ValueError(f"Cannot infer book from {filename}")


PDF_VOLUME_RULE = lambda grade, unit_no: 1 if grade == 1 else (1 if unit_no <= 10 else 2)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Build ABox cho toàn bộ 7 PDF bằng PaddleOCR v6.")
    ap.add_argument("--pdf", type=Path, help="Single PDF to process")
    ap.add_argument("--grade", type=int, help="Grade (required if --pdf)")
    ap.add_argument("--book", type=int, help="Book 1|2 (required if --pdf)")
    ap.add_argument("--all", action="store_true", help="Process all 7 PDFs")
    ap.add_argument("--max-pages", type=int, help="Limit pages per PDF (for testing)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--out", type=Path, help="Save Turtle to file")
    ap.add_argument("--fuseki", default="http://localhost:3030")
    ap.add_argument("--dataset", default="AlphaminiEnglishAi")
    ap.add_argument("--graph", default=GRAPH_URI)
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--verbose", "-v", action="store_true")
    args = ap.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if not args.pdf and not args.all:
        log.error("Either --pdf or --all required")
        return 1

    pdfs: list[tuple[Path, int, int]] = []
    if args.pdf:
        if not args.grade or not args.book:
            log.error("--pdf requires --grade and --book")
            return 1
        pdfs.append((args.pdf, args.grade, args.book))
    else:
        for f in sorted((ROOT / "TaiLieu").glob("Tieng-*.pdf")):
            if "3-trang-test" in f.name:
                continue
            try:
                g, b = pdf_grade_book(f.name)
                pdfs.append((f, g, b))
                log.info("Queued: %s → grade=%d book=%d", f.name, g, b)
            except ValueError as e:
                log.warning("Skip: %s (%s)", f.name, e)

    if not pdfs:
        log.error("No PDFs to process")
        return 1

    # Init OCR backend
    log.info("Initializing PaddleOCR v6 medium...")
    from src.ingestion.ocr_backend import PaddleOcrBackend
    backend = PaddleOcrBackend(
        text_detection_model="PP-OCRv6_medium_det",
        text_recognition_model="PP-OCRv6_medium_rec",
        device="cpu",
    )

    # Process PDFs
    all_units: list[ExtractedUnit] = []
    for path, grade, book in pdfs:
        try:
            units = process_pdf(path, grade, book, backend,
                                PDF_VOLUME_RULE,
                                max_pages=args.max_pages)
            all_units.extend(units)
        except Exception as exc:
            log.error("FAIL %s: %s", path.name, exc)
            continue

    log.info("Total extracted: %d units from %d PDFs",
             len(all_units), len(pdfs))

    if not all_units:
        log.error("No units extracted — check OCR")
        return 2

    ttl = emit_all(all_units)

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
        return 3

    if args.reset:
        log.info("DROP graph %s", args.graph)
        fc.drop_named_graph(args.graph)

    log.info("Uploading (%d bytes) → %s",
             len(ttl.encode("utf-8")), args.graph)
    status = fc.upload_turtle(ttl, graph=args.graph)
    log.info("Upload HTTP %d", status)
    if status not in (200, 201, 204):
        log.error("Upload failed: HTTP %d", status)
        return 4

    n = fc.count_triples(graph=args.graph)
    log.info("Graph %s now contains %d triples", args.graph, n)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
