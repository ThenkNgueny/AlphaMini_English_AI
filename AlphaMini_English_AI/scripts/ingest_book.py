"""Incremental ingestion với canonical cache + auto entity linking.

Pipeline:
  1. Hash PDF content (SHA256) → check canonical cache.
  2. (Cache miss) Load existing entities in KB → build slug index.
  3. Extract blocks từ PDF (PaddleOCR v6 medium) hoặc load từ canonical mock.
  4. Convert blocks → Turtle ABox (URIs match TBox).
  5. **Lookup-first merge**: for mỗi entity → query KB by slug → nếu tồn tại
     thì UPDATE (add triples), không INSERT duplicate.
  6. Thêm PROV-O triples cho provenance (sourcePage, pageNumber, confidence).
  7. Upload vào named graph ``urn:alphamini:source:<book-id>``.
  8. Run scoped SHACL validation chỉ trên graph mới.
  9. Auto cross-link shared slugs (vd: vocab giống nhau ở 2 books).

Usage:
    python -m scripts.ingest_book --mock --book-id gs-g1-b1
    python -m scripts.ingest_book --pdf TaiLieu/X.pdf --book-id gs-g1-b1 --grade 1 --book 1
    python -m scripts.ingest_book --pdf X.pdf --book-id gs-g1-b1 --no-cross-link
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.kb.fuseki_client import FusekiClient  # noqa: E402

log = logging.getLogger("ingest_book")

# ---- Namespaces ----
EX = "https://alphamini.edu.vn/ontology#"
RES = "https://alphamini.edu.vn/resource/"
PROV = "http://www.w3.org/ns/prov#"
XSD = "http://www.w3.org/2001/XMLSchema#"

PREFIX_TTL = """\
@prefix owl:     <http://www.w3.org/2002/07/owl#> .
@prefix rdf:     <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix rdfs:    <http://www.w3.org/2000/01/rdf-schema#> .
@prefix xsd:     <http://www.w3.org/2001/XMLSchema#> .
@prefix skos:    <http://www.w3.org/2004/02/skos/core#> .
@prefix prov:    <http://www.w3.org/ns/prov#> .
@prefix ex:      <https://alphamini.edu.vn/ontology#> .
@prefix res:     <https://alphamini.edu.vn/resource/> .

"""


# ===========================================================================
# Data model — canonical blocks
# ===========================================================================

@dataclass
class CanonicalBlock:
    """Một block trích từ PDF (1 vocab, 1 unit header, 1 sentence, ...)."""
    kind: str              # 'unit_header' | 'vocab_word' | 'sentence_pattern' | 'phonics_letter' | 'theme'
    page: int
    block_id: str
    confidence: float = 1.0
    unit_number: int | None = None
    title: str | None = None
    lemma: str | None = None
    pos: str | None = None
    ipa: str | None = None
    pattern: str | None = None
    example: str | None = None
    theme: str | None = None
    letter: str | None = None

    def to_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v is not None}

    @property
    def slug(self) -> str:
        """Stable slug cho entity. Lookup key cho merge."""
        if self.kind == "unit_header":
            return f"unit-u{self.unit_number:02d}"
        if self.kind == "vocab_word":
            return _slugify(self.lemma or "")
        if self.kind == "sentence_pattern":
            return _slugify(self.pattern or "")
        if self.kind == "phonics_letter":
            return f"phonics-{_slugify(self.letter or '')}"
        if self.kind == "theme":
            return f"theme-{_slugify(self.theme or '')}"
        return f"misc-{self.block_id}"


def _slugify(s: str) -> str:
    """Normalize text → URL-safe slug. Dùng làm lookup key chính."""
    s = s.lower().strip()
    # Vietnamese diacritics → ASCII (đơn giản, không cover hết nhưng đủ unique)
    vn_map = {
        "á": "a", "à": "a", "ả": "a", "ã": "a", "ạ": "a",
        "ă": "a", "ắ": "a", "ằ": "a", "ẳ": "a", "ẵ": "a", "ặ": "a",
        "â": "a", "ấ": "a", "ầ": "a", "ẩ": "a", "ẫ": "a", "ậ": "a",
        "đ": "d",
        "é": "e", "è": "e", "ẻ": "e", "ẽ": "e", "ẹ": "e",
        "ê": "e", "ế": "e", "ề": "e", "ể": "e", "ễ": "e", "ệ": "e",
        "í": "i", "ì": "i", "ỉ": "i", "ĩ": "i", "ị": "i",
        "ó": "o", "ò": "o", "ỏ": "o", "õ": "o", "ọ": "o",
        "ô": "o", "ố": "o", "ồ": "o", "ổ": "o", "ỗ": "o", "ộ": "o",
        "ơ": "o", "ớ": "o", "ờ": "o", "ở": "o", "ỡ": "o", "ợ": "o",
        "ú": "u", "ù": "u", "ủ": "u", "ũ": "u", "ụ": "u",
        "ư": "u", "ứ": "u", "ừ": "u", "ử": "u", "ữ": "u", "ự": "u",
        "ý": "y", "ỳ": "y", "ỷ": "y", "ỹ": "y", "ỵ": "y",
    }
    for k, v in vn_map.items():
        s = s.replace(k, v)
    s = re.sub(r"[^a-z0-9]+", "-", s)
    return s.strip("-")


# ===========================================================================
# Canonical cache
# ===========================================================================

def hash_pdf(path: Path) -> str:
    """SHA256 of file content. Stable key cho cache lookup."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical_path(data_dir: Path, book_id: str, pdf_hash: str) -> Path:
    """Layout: data/processed/<book_id>/canonical/<pdf_hash>/blocks.jsonl"""
    return data_dir / "processed" / book_id / "canonical" / pdf_hash[:16] / "blocks.jsonl"


def find_canonical_any_book(data_dir: Path, pdf_hash: str) -> Path | None:
    """Global cache lookup: scan tất cả book_id folders cho pdf_hash.

    Nếu cùng nội dung PDF đã được extract cho 1 book khác → reuse.
    Returns path tới blocks.jsonl nếu tìm thấy.
    """
    proc_dir = data_dir / "processed"
    if not proc_dir.exists():
        return None
    short = pdf_hash[:16]
    for cand in proc_dir.glob(f"*/canonical/{short}/blocks.jsonl"):
        return cand
    return None


def save_canonical(blocks: list[CanonicalBlock], data_dir: Path, book_id: str, pdf_hash: str) -> Path:
    """Persist blocks → JSONL. Idempotent (skip if exists + hash match)."""
    p = canonical_path(data_dir, book_id, pdf_hash)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        for b in blocks:
            f.write(json.dumps(b.to_dict(), ensure_ascii=False) + "\n")
    # Manifest
    manifest = {
        "book_id": book_id,
        "pdf_hash": pdf_hash,
        "block_count": len(blocks),
        "schema_version": "2.0",
    }
    (p.parent / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return p


def load_canonical(p: Path) -> list[CanonicalBlock]:
    blocks: list[CanonicalBlock] = []
    with open(p, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            blocks.append(CanonicalBlock(**json.loads(line)))
    return blocks


# ===========================================================================
# Mock block generation (test fixture, không cần OCR thật)
# ===========================================================================

def mock_blocks_gs_g1_b1() -> list[CanonicalBlock]:
    """Canonical blocks giả lập cho GS G1-B1. Dùng để test ingest/merge/PROV."""
    return [
        CanonicalBlock(kind="unit_header", page=14, block_id="p14-b1", confidence=0.97,
                       unit_number=1, title="Hello"),
        CanonicalBlock(kind="vocab_word", page=14, block_id="p14-b2", confidence=0.94,
                       unit_number=1, lemma="hello", pos="interjection", ipa="həˈloʊ"),
        CanonicalBlock(kind="vocab_word", page=14, block_id="p14-b3", confidence=0.92,
                       unit_number=1, lemma="goodbye", pos="interjection"),
        CanonicalBlock(kind="sentence_pattern", page=15, block_id="p15-b1", confidence=0.88,
                       unit_number=1, pattern="Hello, my name is ___.",
                       example="Hello, my name is Nam."),
        CanonicalBlock(kind="phonics_letter", page=16, block_id="p16-b1", confidence=0.99,
                       unit_number=1, letter="a"),
        CanonicalBlock(kind="theme", page=14, block_id="p14-t1", confidence=0.95,
                       theme="ThemeMyself"),
    ]


def mock_blocks_gs_g2_b1() -> list[CanonicalBlock]:
    """GS G2-B1 — share vocab `hello` với G1-B1 → test cross-linking."""
    return [
        CanonicalBlock(kind="unit_header", page=18, block_id="p18-b1", confidence=0.96,
                       unit_number=1, title="Back to School"),
        CanonicalBlock(kind="vocab_word", page=18, block_id="p18-b2", confidence=0.93,
                       unit_number=1, lemma="hello", pos="interjection"),  # DUPLICATE slug
        CanonicalBlock(kind="vocab_word", page=18, block_id="p18-b3", confidence=0.91,
                       unit_number=1, lemma="school", pos="noun"),
        CanonicalBlock(kind="sentence_pattern", page=19, block_id="p19-b1", confidence=0.87,
                       unit_number=1, pattern="I go to ___.",
                       example="I go to school."),
    ]


# ===========================================================================
# Turtle emission
# ===========================================================================

@dataclass
class EmitResult:
    created: int = 0
    merged: int = 0
    skipped: int = 0
    triples: int = 0


def blocks_to_turtle(
    blocks: list[CanonicalBlock],
    fc: FusekiClient,
    book_id: str,
    graph_uri: str,
) -> tuple[str, EmitResult]:
    """Convert blocks → Turtle, merge với existing entities trong KB.

    Strategy:
      - Trước khi INSERT: SELECT ?existing WHERE { ?s ex:slug "..." } across ALL graphs.
      - Nếu tồn tại: thêm `ex:alsoCovers` cross-link tới existing URI → merge.
      - Nếu chưa: INSERT new entity với PROV-O triples.
    """
    out: list[str] = [PREFIX_TTL]
    res = EmitResult()

    # 1. Book node (1 lần)
    book_iri = f"{RES}Book-{_slugify(book_id)}"
    out.append(f'<{book_iri}> a ex:Book ;')
    out.append(f'    ex:bookId "{_esc(book_id)}" ;')
    out.append(f'    ex:sourceBook "{_esc(book_id)}" .')

    for b in blocks:
        slug = b.slug
        kind_uri = _kind_to_class(b.kind)
        local = _kind_to_local(b.kind)
        iri = f"{RES}{local}-{slug}"

        # 2. Lookup existing entity by slug, scoped to OTHER graphs (re-ingest safe).
        existing = _lookup_slug(fc, slug, graph_uri)

        # Dedup guard: nếu slug đã tồn tại trong CHÍNH graph hiện tại
        # (re-ingest lần 2+), skip — không tạo duplicate.
        if not existing and _slug_exists_in_graph(fc, slug, graph_uri):
            res.skipped += 1
            continue

        if existing:
            res.merged += 1
            # Vẫn emit local entity (để có URI trong graph hiện tại cho cross-link
            # + provenance) + add ex:alsoCovers → existing canonical URI.
            out.append(f'<{iri}> a {kind_uri} ;')
            out.append(f'    ex:slug "{_esc(slug)}" ;')
            out.append(f'    rdfs:label "{_esc(_label_of(b))}"@{_lang_of(b)} ;')
            out.append(f'    ex:sourceBook <{book_iri}> ;')
            out.append(f'    ex:alsoCovers <{existing}> .')
            target_iri = iri
        else:
            res.created += 1
            target_iri = iri
            # 3. New entity — emit full Turtle
            out.append(f'<{iri}> a {kind_uri} ;')
            out.append(f'    ex:slug "{_esc(slug)}" ;')
            out.append(f'    rdfs:label "{_esc(_label_of(b))}"@{_lang_of(b)} ;')

            if b.kind == "unit_header":
                out.append(f'    ex:unitNumber "{b.unit_number}"^^xsd:positiveInteger ;')
                out.append(f'    ex:unitTitle "{_esc(b.title or "")}" ;')
                out.append(f'    ex:partOfBook <{book_iri}> ;')
            elif b.kind == "vocab_word":
                out.append(f'    ex:lemma "{_esc(b.lemma or "")}" ;')
                if b.pos:
                    out.append(f'    ex:pos "{_esc(b.pos)}" ;')
                if b.ipa:
                    out.append(f'    ex:ipa "{_esc(b.ipa)}" ;')
            elif b.kind == "sentence_pattern":
                out.append(f'    ex:pattern "{_esc(b.pattern or "")}" ;')
                if b.example:
                    out.append(f'    ex:example "{_esc(b.example)}" ;')
            elif b.kind == "phonics_letter":
                out.append(f'    ex:letter "{_esc(b.letter or "")}" ;')
            elif b.kind == "theme":
                out.append(f'    ex:themeName "{_esc(b.theme or "")}" ;')

            out.append(f'    ex:sourceBook <{book_iri}> .')

        # 4. PROV-O triples cho MỌI block (cả merged lẫn created)
        page_iri = f"{RES}SourcePage-{_slugify(book_id)}-p{b.page:03d}"
        out.append(f'<{page_iri}> a ex:SourcePage ;')
        out.append(f'    ex:sourceBook <{book_iri}> ;')
        out.append(f'    ex:pageNumber "{b.page}"^^xsd:positiveInteger ;')
        out.append(f'    ex:extractionConfidence "{b.confidence:.2f}"^^xsd:decimal ;')
        out.append(f'    ex:hasBlock "{_esc(b.block_id)}" .')

        out.append(f'<{target_iri}> prov:wasDerivedFrom <{page_iri}> .')

    res.triples = sum(1 for _ in out) - 6  # rough count (exclude prefixes)
    return "\n".join(out), res


def _esc(s: str) -> str:
    """Escape Turtle string literal."""
    return s.replace("\\", "\\\\").replace('"', '\\"')


def _kind_to_class(kind: str) -> str:
    return {
        "unit_header": "ex:Unit",
        "vocab_word": "ex:VocabularyItem",
        "sentence_pattern": "ex:SentencePattern",
        "phonics_letter": "ex:PhonicsLetter",
        "theme": "ex:Theme",
    }.get(kind, "ex:SourceBlock")


def _kind_to_local(kind: str) -> str:
    return {
        "unit_header": "Unit",
        "vocab_word": "Vocab",
        "sentence_pattern": "Pattern",
        "phonics_letter": "Phonics",
        "theme": "Theme",
    }.get(kind, "Block")


def _label_of(b: CanonicalBlock) -> str:
    if b.kind == "unit_header":
        return f"Unit {b.unit_number}: {b.title or ''}"
    if b.kind == "vocab_word":
        return b.lemma or ""
    if b.kind == "sentence_pattern":
        return b.pattern or ""
    if b.kind == "phonics_letter":
        return f"Letter {b.letter or ''}"
    if b.kind == "theme":
        return b.theme or ""
    return b.block_id


def _lang_of(b: CanonicalBlock) -> str:
    return "en"


def _lookup_slug(
    fc: FusekiClient,
    slug: str,
    graph_uri: str | None = None,
) -> str | None:
    """Query existing entity by slug, optionally excluding the current graph.

    Args:
        fc: Fuseki client.
        slug: Entity slug (e.g. ``g1b1-unit-01-hello``).
        graph_uri: Nếu có, skip matches trong CHÍNH graph đó (re-ingest safe).

    Fuseki TDB2 endpoint /query KHÔNG auto-union named graphs cho query
    dạng ``?s ex:slug "..."`` — phải dùng ``GRAPH ?g`` scope. Khi có
    graph_uri, exclude graph đó để tránh self-ref khi re-ingest.
    """
    if graph_uri:
        # Scan named graphs nhưng loại trừ graph hiện tại
        q = (
            f'PREFIX ex: <{EX}> '
            f'SELECT ?s WHERE {{ '
            f'  GRAPH ?g {{ ?s ex:slug "{_esc(slug)}" }} '
            f'  FILTER (?g != <{graph_uri}>) '
            f'}} LIMIT 1'
        )
    else:
        # Scan all named graphs
        q = (
            f'PREFIX ex: <{EX}> '
            f'SELECT ?s WHERE {{ GRAPH ?g {{ ?s ex:slug "{_esc(slug)}" }} }} LIMIT 1'
        )
    try:
        res = fc.query(q)
        rows = res.get("results", {}).get("bindings", [])
        if rows:
            return rows[0]["s"]["value"]
    except Exception as e:
        log.warning("Slug lookup '%s' failed: %s", slug, e)
    return None


def _slug_exists_in_graph(fc: FusekiClient, slug: str, graph_uri: str) -> bool:
    """Check xem slug đã có trong CHÍNH graph hiện tại hay chưa.

    Dùng cho dedup guard: nếu True → skip emit (đã có từ lần ingest trước).
    """
    q = (
        f'PREFIX ex: <{EX}> '
        f'ASK {{ GRAPH <{graph_uri}> {{ ?s ex:slug "{_esc(slug)}" }} }}'
    )
    try:
        res = fc.query(q)
        return bool(res.get("boolean", False))
    except Exception as e:
        log.warning("Slug exists-in-graph check '%s' failed: %s", slug, e)
        return False


# ===========================================================================
# Cross-linking
# ===========================================================================

def cross_link_shared_slugs(fc: FusekiClient, graph_uri: str | None = None) -> int:
    """Tìm entities cùng slug ở 2 graphs khác nhau → thêm ex:alsoCovers link.

    Args:
        graph_uri: Nếu có, chỉ link TỪ graph này tới entities ở graph KHÁC
            (khi ingest 1 book mới). Nếu None, link all-vs-all (cho re-link pass).

    Idempotent: dùng INSERT WHERE — chỉ add nếu chưa có. Không tạo self-ref.
    """
    # Step 1: lấy (slug, URI, graph) tuples qua tất cả named graphs.
    # Fuseki TDB2 endpoint /query KHÔNG auto-union named graphs khi query
    # kiểu ``?s ex:slug ?slug`` — phải dùng GRAPH ?g scope cho cả slug lookup
    # và graph lookup.
    q = (
        f'PREFIX ex: <{EX}> '
        f'SELECT ?s ?slug ?g WHERE {{ GRAPH ?g {{ ?s ex:slug ?slug }} }}'
    )
    graph_rows = fc.query(q).get("results", {}).get("bindings", [])

    # Map URI -> set of graphs, slug -> list of URIs
    uri_to_graphs: dict[str, set[str]] = {}
    by_slug: dict[str, list[str]] = {}
    for row in graph_rows:
        uri = row["s"]["value"]
        slug = row["slug"]["value"]
        graph = row["g"]["value"]
        uri_to_graphs.setdefault(uri, set()).add(graph)
        by_slug.setdefault(slug, []).append(uri)

    added = 0
    for slug, uris_list in by_slug.items():
        # unique by URI
        seen: set[str] = set()
        uris: list[str] = []
        for u in uris_list:
            if u not in seen:
                seen.add(u)
                uris.append(u)
        if len(uris) < 2:
            continue

        def graphs_of(u: str) -> set[str]:
            return uri_to_graphs.get(u, set())

        # Phân nhóm src vs target theo graph_uri
        if graph_uri:
            src_candidates = [u for u in uris if graph_uri in graphs_of(u)]
            target_candidates = [u for u in uris if graph_uri not in graphs_of(u)]
        else:
            src_candidates = list(uris)
            target_candidates = list(uris)
        if not src_candidates or not target_candidates:
            continue

        # Pick canonical target (TongHop preferred)
        target = next(
            (u for u in target_candidates if "tonghop" in u.lower()),
            target_candidates[0],
        )

        for src in src_candidates:
            if src == target:
                continue
            added += _try_link(fc, src, target)
    return added


def _try_link(fc: FusekiClient, src: str, target: str) -> int:
    """Insert cross-link idempotent. Trả 1 nếu insert, 0 nếu skip/error."""
    src_graphs = _src_graphs(fc, src)
    if not src_graphs:
        return 0
    src_graph = next(iter(src_graphs))

    # Idempotent guard
    ask_q = (
        f"PREFIX ex: <{EX}> "
        f"ASK {{ GRAPH <{src_graph}> {{ <{src}> ex:alsoCovers <{target}> }} }}"
    )
    try:
        if fc.query(ask_q).get("boolean", False):
            return 0
    except Exception:
        pass

    upd = (
        f"PREFIX ex: <{EX}> "
        f"WITH <{src_graph}> "
        f"INSERT {{ <{src}> ex:alsoCovers <{target}> }} "
        f"WHERE {{ <{src}> ex:slug ?slug . "
        f"FILTER (NOT EXISTS {{ <{src}> ex:alsoCovers <{target}> }}) }}"
    )
    try:
        fc.update(upd)
        return 1
    except Exception as e:
        log.warning("Cross-link failed %s → %s: %s", src, target, e)
        return 0


def _src_graphs(fc: FusekiClient, uri: str) -> set[str]:
    """List graphs chứa 1 URI (helper cho _try_link)."""
    q = f"PREFIX ex: <{EX}> SELECT DISTINCT ?g WHERE {{ GRAPH ?g {{ <{uri}> ?p ?o }} }}"
    try:
        rows = fc.query(q).get("results", {}).get("bindings", [])
        return {r["g"]["value"] for r in rows}
    except Exception:
        return set()


# ===========================================================================
# Scoped SHACL
# ===========================================================================

def validate_turtle_shacl(turtle: str, shape_path: Path) -> tuple[bool, str]:
    """Validate a Turtle payload against the shapes **before** it is uploaded.

    The scoped variant (:func:`validate_scoped_shacl`) validates the
    graph *after* it was written, which is too late: a graph that
    violates its shape is already in Fuseki and has to be cleaned up
    by hand.  This function works on the payload in memory, so the
    upload can be refused before anything is published.

    The ontology is loaded alongside the shapes, exactly like
    ``src.kb.pipeline._run_shacl`` does: a shape that constrains a
    value with ``sh:class`` can only be evaluated when the class
    hierarchy is known.
    """
    try:
        from pyshacl import validate
    except ImportError:
        return True, "pyshacl not installed — skip"

    from rdflib import Graph

    data_g = Graph()
    try:
        data_g.parse(data=turtle, format="turtle")
    except Exception as exc:  # noqa: BLE001
        return False, f"Turtle parse failed: {exc}"

    shacl_g = Graph()
    try:
        shacl_g.parse(str(shape_path), format="turtle")
    except Exception as exc:  # noqa: BLE001
        return False, f"SHACL shape file unreadable: {exc}"

    onto_g = None
    onto_path = Path(shape_path).parent / "education.ttl"
    if onto_path.is_file():
        onto_g = Graph()
        try:
            onto_g.parse(str(onto_path), format="turtle")
        except Exception:  # noqa: BLE001 - a broken ontology must not
            # turn a *valid* payload into a failure
            onto_g = None

    conforms, _, report_text = validate(
        data_g,
        shacl_graph=shacl_g,
        ont_graph=onto_g,
        meta_shacl=False,
        debug=False,
    )
    return bool(conforms), report_text


def validate_scoped_shacl(fc: FusekiClient, graph_uri: str, shape_path: Path) -> tuple[bool, str]:
    """Validate CHỈ graph mới thêm (không re-validate TongHop)."""
    try:
        from pyshacl import validate
    except ImportError:
        return True, "pyshacl not installed — skip"

    from rdflib import Graph

    # Load data graph
    data_g = Graph()
    sparql = (
        f'CONSTRUCT {{ ?s ?p ?o }} '
        f'WHERE {{ GRAPH <{graph_uri}> {{ ?s ?p ?o }} }}'
    )
    # Use Fuseki CONSTRUCT
    status_url = f"{fc.base}/query?query=" + sparql.replace(" ", "+").replace("\n", "")
    # Simpler: use query to get turtle
    gsp_url = f"{fc.base}/get?graph={graph_uri}"
    try:
        import urllib.request
        req = urllib.request.Request(gsp_url)
        with urllib.request.urlopen(req, timeout=fc.timeout) as resp:
            ttl_bytes = resp.read()
        data_g.parse(data=ttl_bytes.decode("utf-8"), format="turtle")
    except Exception as e:
        return False, f"GSP fetch failed: {e}"

    shacl_g = Graph()
    shacl_g.parse(str(shape_path), format="turtle")

    conforms, _, report_text = validate(
        data_g, shacl_graph=shacl_g, meta_shacl=False, debug=False
    )
    return bool(conforms), report_text


# ===========================================================================
# Main pipeline
# ===========================================================================

@dataclass
class IngestResult:
    book_id: str
    pdf_hash: str | None
    cache_hit: bool
    canonical_path: Path | None
    graph_uri: str
    triples_uploaded: int
    entities_created: int
    entities_merged: int
    shacl_conforms: bool
    cross_links_added: int
    duration_sec: float


def ingest(
    book_id: str,
    pdf_path: Path | None,
    blocks: list[CanonicalBlock] | None,
    fc: FusekiClient,
    data_dir: Path,
    grade: int = 1,
    book_number: int = 1,
    dry_run: bool = False,
    run_shacl: bool = True,
    run_cross_link: bool = True,
) -> IngestResult:
    import time
    t0 = time.monotonic()

    graph_uri = f"urn:alphamini:source:{book_id}"
    pdf_hash = None
    cache_hit = False
    canon_p = None

    # ---- Step 1: Cache check ----
    if pdf_path and pdf_path.exists():
        pdf_hash = hash_pdf(pdf_path)
        canon_p = canonical_path(data_dir, book_id, pdf_hash)
        if canon_p.exists():
            log.info("CACHE HIT (local): %s", canon_p)
            blocks = load_canonical(canon_p)
            cache_hit = True
        else:
            # Check global cache (cùng nội dung PDF đã extract cho book khác)
            global_p = find_canonical_any_book(data_dir, pdf_hash)
            if global_p:
                log.info("CACHE HIT (global): %s", global_p)
                blocks = load_canonical(global_p)
                cache_hit = True
                # Mirror to current book_id folder for future
                canon_p = save_canonical(blocks, data_dir, book_id, pdf_hash)
            else:
                log.info("CACHE MISS: %s — extracting...", pdf_hash[:16])
                blocks = _extract_from_pdf(pdf_path, grade, book_number)
                canon_p = save_canonical(blocks, data_dir, book_id, pdf_hash)
    elif blocks is None and pdf_path is not None:
        log.warning("PDF not found: %s — falling back to mock", pdf_path)
        blocks = mock_blocks_gs_g1_b1()
    elif blocks is None:
        raise ValueError("Must provide either pdf_path or blocks")

    # ---- Step 2: Emit Turtle ----
    ttl, emit_res = blocks_to_turtle(blocks, fc, book_id, graph_uri)
    log.info("Emit: %d created, %d merged, ~%d triples",
             emit_res.created, emit_res.merged, emit_res.triples)

    # ---- Step 3: SHACL gate (BEFORE the upload) ----
    # The validation used to run *after* the upload, which meant a
    # graph that violated its shape was already in Fuseki: the caller
    # saw ``shacl_conforms=False`` on a graph that was published
    # anyway.  The payload is now validated in memory first, so an
    # invalid graph never reaches the store.
    shacl_ok = True
    shacl_msg = "skipped"
    shape = ROOT / "ontology" / "education_shapes.ttl"
    if run_shacl and not dry_run:
        if shape.exists():
            shacl_ok, shacl_msg = validate_turtle_shacl(ttl, shape)
            log.info("SHACL (pre-upload): conforms=%s", shacl_ok)
            if not shacl_ok:
                log.error(
                    "SHACL validation failed — the graph was NOT uploaded. "
                    "Report head:\n%s",
                    "\n".join(str(shacl_msg).splitlines()[:20]),
                )
                return IngestResult(
                    book_id=book_id,
                    pdf_hash=pdf_hash,
                    cache_hit=cache_hit,
                    canonical_path=canon_p,
                    graph_uri=graph_uri,
                    triples_uploaded=0,
                    entities_created=emit_res.created,
                    entities_merged=emit_res.merged,
                    shacl_conforms=False,
                    cross_links_added=0,
                    duration_sec=time.monotonic() - t0,
                )
        else:
            log.warning("SHACL shape file not found: %s", shape)

    # ---- Step 4: Upload (per-book named graph) ----
    if not dry_run:
        # Reset graph trước (idempotent)
        fc.drop_named_graph(graph_uri)
        status = fc.upload_turtle(ttl, graph=graph_uri)
        log.info("Upload to %s → HTTP %d", graph_uri, status)

    # ---- Step 5: Cross-link shared slugs ----
    cross_links = 0
    if run_cross_link and not dry_run:
        cross_links = cross_link_shared_slugs(fc, graph_uri)
        log.info("Cross-links added: %d", cross_links)

    elapsed = time.monotonic() - t0
    return IngestResult(
        book_id=book_id,
        pdf_hash=pdf_hash,
        cache_hit=cache_hit,
        canonical_path=canon_p,
        graph_uri=graph_uri,
        triples_uploaded=emit_res.triples,
        entities_created=emit_res.created,
        entities_merged=emit_res.merged,
        shacl_conforms=shacl_ok,
        cross_links_added=cross_links,
        duration_sec=elapsed,
    )


def _extract_from_pdf(pdf_path: Path, grade: int, book_number: int) -> list[CanonicalBlock]:
    """Bridge sang build_abox_full.extract_blocks_from_pdf nếu có.

    Nếu thiếu thì fallback về mock (dev/test).
    """
    try:
        from scripts.build_abox_full import extract_blocks_from_pdf  # type: ignore
        return extract_blocks_from_pdf(pdf_path, grade=grade, book=book_number)
    except (ImportError, AttributeError):
        log.warning("OCR pipeline unavailable — using mock blocks")
        return mock_blocks_gs_g1_b1()


# ===========================================================================
# CLI
# ===========================================================================

def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--pdf", type=Path, help="PDF file to ingest")
    p.add_argument("--book-id", required=True, help="Unique book id (vd: gs-g1-b1)")
    p.add_argument("--grade", type=int, default=1)
    p.add_argument("--book", type=int, default=1)
    p.add_argument("--mock", action="store_true", help="Use mock blocks (no OCR)")
    p.add_argument("--mock-fixture", default="g1b1",
                   choices=["g1b1", "g2b1"], help="Mock fixture to load")
    p.add_argument("--data-dir", type=Path, default=ROOT / "data",
                   help="Canonical cache root (default: ./data)")
    p.add_argument("--dry-run", action="store_true", help="Skip Fuseki upload")
    p.add_argument("--no-shacl", action="store_true")
    p.add_argument("--no-cross-link", action="store_true")
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    fc = FusekiClient()

    blocks: list[CanonicalBlock] | None = None
    if args.mock or not args.pdf:
        blocks = mock_blocks_gs_g1_b1() if args.mock_fixture == "g1b1" else mock_blocks_gs_g2_b1()

    res = ingest(
        book_id=args.book_id,
        pdf_path=args.pdf,
        blocks=blocks,
        fc=fc,
        data_dir=args.data_dir,
        grade=args.grade,
        book_number=args.book,
        dry_run=args.dry_run,
        run_shacl=not args.no_shacl,
        run_cross_link=not args.no_cross_link,
    )

    print("\n" + "=" * 60)
    print(f"INGEST_RESULT  book_id={res.book_id}")
    print(f"  pdf_hash       = {res.pdf_hash or '(mock)'}")
    print(f"  cache_hit      = {res.cache_hit}")
    print(f"  canonical_path = {res.canonical_path or '(mock)'}")
    print(f"  graph_uri      = {res.graph_uri}")
    print(f"  triples_uploaded = {res.triples_uploaded}")
    print(f"  entities_created = {res.entities_created}")
    print(f"  entities_merged  = {res.entities_merged}")
    print(f"  shacl_conforms   = {res.shacl_conforms}")
    print(f"  cross_links      = {res.cross_links_added}")
    print(f"  duration_sec     = {res.duration_sec:.2f}s")
    print("=" * 60)
    # The exit code must reflect what actually happened: a graph that
    # violated its shape was NOT published, so the run did not
    # succeed.  Returning 0 here told the caller that the book was
    # ingested while the store held no (or an invalid) graph.
    if not res.shacl_conforms:
        print("ERROR: SHACL validation failed — nothing was uploaded.",
              file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
