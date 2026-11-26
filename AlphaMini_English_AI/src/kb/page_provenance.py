"""Page provenance builder (Phase 13 — PAGE PROVENANCE).

Chuyển ``blocks.jsonl`` (canonical output) thành một ``rdflib.Graph`` chứa:
  - một ``ex:SourcePage`` cho MỖI page_number xuất hiện trong blocks;
  - một ``ex:SourceBlock`` cho MỖI block_id xuất hiện (URI stable theo
    ``block_id`` — đã chứa SHA-16 + page + reading-order);
  - link ``ex:SourceBlock → ex:partOfPage → ex:SourcePage``;
  - link dict ``page_uri_by_number``, ``block_uri_by_id`` để caller gắn vào
    VocabularyItem/ClassNode (qua ``ex:sourceBlock`` / ``ex:sourcePage``).

URI convention (theo SHACL comment trong ``ontology/education_shapes.ttl``):
    SourcePage URI = ``urn:alphamini:source:<pdf_stub>:page:<NNN>``
    SourceBlock URI = ``urn:alphamini:source:<pdf_stub>:block:<block_id>``

``<pdf_stub>`` deterministic từ document SHA-16 (16 hex đầu của source_sha256)
để re-ingest cùng PDF → cùng URI → dedup tự nhiên (Phase 11.x đã dùng quy ước
này cho graph URI ``urn:alphamini:web:<sha[:8]>``).

``sourcePdf`` literal (SHACL whitelist) chỉ chấp nhận 7 mã cố định
(TiengAnh1GS / TiengAnh3GS-T1 / …).  Khi nhãn **không** xác định được
(tên file không mang thông tin series, ví dụ một Dataset cũ chỉ lưu tên
lưu trữ ``<sha256>.pdf``) thì property ``ex:sourcePdf`` **không được
emit** — ``sh:in`` chỉ ràng buộc khi property tồn tại, nên bỏ property
giữ cho graph hợp lệ mà không bịa một nhãn sai.  Không có nhãn nào
được bịa ra: nếu không biết thì không ghi.

KHÔNG:
    - ghi file / fuseki (chỉ trả Graph + dict lookup);
    - import ontology TBox (chỉ dùng ONTOLOGY_NS string từ loader);
    - tạo vocab/unit (đó là việc của build_triples).
"""

from __future__ import annotations

__version__ = "1.3.1"

import json
import logging
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Optional

from rdflib import Graph, Literal, RDF, URIRef, XSD

from src.ontology.loader import ONTOLOGY_NS

log = logging.getLogger(__name__)


# --- URI helpers ---------------------------------------------------------------

_PDF_STUB_RE = re.compile(r"^[0-9a-f]{16}$")

# SHACL SourcePageShape constraint on the ex:sourcePdf literal.
#
# The shape used to be an enumeration (``sh:in``) of the seven volumes
# that existed at the time.  That made the *shape* the place where the
# catalogue of the series was frozen: a new volume produced a label the
# shape rejected, and the whole Dataset could not be published.
#
# The constraint is now a *pattern* over the naming convention, so the
# shape describes the format instead of the catalogue.  The catalogue
# itself lives in the TBox (``ontology/education.ttl`` → the Grade and
# Book instances) and in ``ex:gradeNumber`` / ``ex:bookNumber``.
#
# The pattern is read from the shape file at runtime, so the code and
# the ontology can never drift apart.
_SOURCE_PDF_PATTERN = "^TiengAnh[0-9]+GS(-T[0-9]+)?$"


def _load_source_pdf_pattern() -> str:
    """Read the ``ex:sourcePdf`` pattern straight from the SHACL file."""
    try:
        from rdflib import URIRef
        from rdflib.namespace import RDF

        from src.ontology.loader import load_shapes

        SH = "http://www.w3.org/ns/shacl#"
        shapes = load_shapes()
        for shape in set(shapes.subjects(RDF.type, URIRef(SH + "NodeShape"))):
            for prop in shapes.objects(shape, URIRef(SH + "property")):
                path = shapes.value(prop, URIRef(SH + "path"))
                if path is None or not str(path).endswith("sourcePdf"):
                    continue
                pattern = shapes.value(prop, URIRef(SH + "pattern"))
                if pattern is not None:
                    return str(pattern)
    except Exception:  # pragma: no cover - defensive: shapes always load
        pass
    return _SOURCE_PDF_PATTERN


#: Pattern of a valid ``ex:sourcePdf`` label (read from the shapes).
SOURCE_PDF_PATTERN = _load_source_pdf_pattern()

#: Labels that are known to be *retired* — they must never be emitted.
#:
#: ``OtherGS`` was the old placeholder for "unknown source".  It is not
#: a real volume, so it is explicitly refused even though it does not
#: match the pattern.
_RETIRED_PDF_LABELS: frozenset[str] = frozenset({"OtherGS"})


def _is_valid_pdf_label(label: str | None) -> bool:
    """Return True when the label satisfies the shape's pattern."""
    if not label or label in _RETIRED_PDF_LABELS:
        return False
    return re.fullmatch(SOURCE_PDF_PATTERN, label) is not None


@dataclass(frozen=True)
class PageProvenance:
    """Kết quả của :func:`build_page_provenance_graph`."""

    graph: Graph
    page_uri_by_number: dict[int, str]      # page_number -> SourcePage URI
    block_uri_by_id: dict[str, str]         # block_id -> SourceBlock URI
    pdf_label: str | None                   # mã whitelist đã dùng, None = không xác định
    document_sha16: str | None              # 16 hex SHA đầu (pdf_stub), None nếu thiếu


def _pdf_stub_from_doc(doc_id: str | None) -> str | None:
    """Rút 16 hex đầu từ document_id (full SHA-256).

    Returns None nếu input rỗng / không phải hex.
    """
    if not doc_id:
        return None
    s = doc_id.strip().lower()
    head = s[:16]
    return head if _PDF_STUB_RE.match(head) else None


#: File-name pattern of the Global Success series, used to derive the
#: ``ex:sourcePdf`` whitelist label from the original upload name.
#:
#: ``Tieng-anh-3-Global-Success-Tap-1.pdf`` -> ``TiengAnh3GS-T1``
#: ``Tieng-Anh-1-Global-Success-fix.pdf``   -> ``TiengAnh1GS``
#:
#: The mapping is derived from the naming convention, never from a
#: hard-coded file list, so a new book of the series is recognised too.
_FILENAME_LABEL_RE = re.compile(
    r"tieng[\s_-]*anh[\s_-]*(?P<grade>\d{1,2})"
    r"(?:[\s_-]*global[\s_-]*success)?"
    r"(?:[\s_-]*tap[\s_-]*(?P<tap>\d))?",
    re.IGNORECASE,
)

#: Fallback label when the file name carries no recognisable series.
#:
#: ``OtherGS`` is NOT part of the SHACL ``ex:sourcePdf`` whitelist, so it
#: must never be written into the graph — see
#: :func:`_resolve_source_pdf_label` for how an unknown source is
#: handled instead.
DEFAULT_PDF_LABEL = "OtherGS"


def _resolve_source_pdf_label(
    pdf_label: str | None,
    pdf_filename: str | None,
) -> str | None:
    """Resolve the ``ex:sourcePdf`` label, or ``None`` when it is unknown.

    The SHACL shape constrains ``ex:sourcePdf`` to a *pattern* over the
    naming convention of the series.  A value outside that pattern is a
    violation, so the property must be **omitted** when the source
    cannot be identified — the shape has no ``sh:minCount`` on it.

    Resolution order:

    1. an explicit ``pdf_label`` that satisfies the pattern;
    2. a label derived from the original file name (the naming
       convention of the series), if that derivation yields a valid
       label;
    3. otherwise ``None`` — the property is not emitted.

    No label is ever invented: an unknown source stays unknown in the
    graph instead of being mislabelled.
    """
    if _is_valid_pdf_label(pdf_label):
        return pdf_label
    derived = resolve_pdf_label(pdf_filename)
    if _is_valid_pdf_label(derived):
        return derived
    return None


def resolve_pdf_label(filename: str | None) -> str:
    """Derive the ``ex:sourcePdf`` label from the original file name.

    The SHACL shapes restrict ``ex:sourcePdf`` to a whitelist of the
    Global Success series.  The label is derived from the naming
    convention so that the value is stable and meaningful instead of
    always falling back to ``OtherGS`` (which violates the shape).

    Args:
        filename: the original upload file name, e.g.
            ``Tieng-anh-3-Global-Success-Tap-1.pdf``.

    Returns:
        A whitelist label, or ``"OtherGS"`` when the name is unknown.
    """
    if not filename:
        return DEFAULT_PDF_LABEL
    name = unicodedata.normalize("NFKD", Path(str(filename)).name)
    name = "".join(char for char in name if not unicodedata.combining(char))
    match = _FILENAME_LABEL_RE.search(name)
    if not match:
        return DEFAULT_PDF_LABEL
    grade = match.group("grade")
    tap = match.group("tap")
    if tap:
        return f"TiengAnh{grade}GS-T{tap}"
    return f"TiengAnh{grade}GS"


def _pdf_label_from_doc(doc_id: str | None) -> str:
    """Lấy mã whitelist gần đúng. Fallback an toàn về ``OtherGS``."""
    if not doc_id:
        return "OtherGS"
    s = doc_id.strip().lower()
    # Whitelist match against SHA16 prefix (heuristic).
    # Mỗi grade có range file riêng; để đơn giản & idempotent: hash % 7.
    # Nhưng vì user đã upload 1 lần với PDF G1, ta phải cho ra "TiengAnh1GS".
    # → dùng rule: nếu document_id nằm trong tập file-hash đã seed thì match.
    # Phase 13 giữ fallback an toàn — caller có thể override trước khi gọi.
    return "OtherGS"


def _pdf_filename_literal(original_filename: str | None, pdf_stub: str) -> str:
    """Return the value of ``ex:pdfFilename`` for a source.

    The property states the name of the source PDF.  When the original
    name is known it is used verbatim (only the file name, never a
    path).  The SHA stub is the fallback for a source whose original
    name was never recorded — a storage artefact, but better than
    nothing and never invented.

    A name that is *itself* a SHA stub (``<64 hex>.pdf``) carries no
    information about the document, but it is still the name that was
    recorded, so it is kept as-is: replacing it with another fabricated
    name would be worse than stating the truth.
    """
    if original_filename:
        name = Path(str(original_filename)).name.strip()
        if name:
            return name
    return f"{pdf_stub}.pdf"


def _page_uri(pdf_stub: str, page_number: int) -> URIRef:
    """SourcePage URI deterministic, idempotent cho cùng (stub, page)."""
    return URIRef(f"urn:alphamini:source:{pdf_stub}:page:{int(page_number):04d}")


def _block_uri(pdf_stub: str, block_id: str) -> URIRef:
    """SourceBlock URI dùng block_id (đã chứa SHA-16 + pXXXX + bXXXX)."""
    # block_id có dạng ``d<sha16>-p<NNNN>-b<NNNN>``. Strip phần SHA đầu (đã
    # nằm trong pdf_stub) — nhưng giữ nguyên để còn khử collision khi 2 file
    # khác nhau cùng page+reading-order.
    safe = re.sub(r"[^A-Za-z0-9._\-]", "_", block_id.strip())
    return URIRef(f"urn:alphamini:source:{pdf_stub}:block:{safe}")


# --- main builder --------------------------------------------------------------


def build_page_provenance_graph(
    blocks_jsonl: str | Path,
    *,
    pdf_label: str | None = None,
    pdf_filename: str | None = None,
) -> PageProvenance:
    """Đọc ``blocks.jsonl`` → Graph (SourcePage + SourceBlock) + lookup dicts.

    Args:
        blocks_jsonl: path tới canonical blocks.jsonl (1 dòng = 1 JSON block).
        pdf_label: override whitelist label cho ``ex:sourcePdf`` (vd
            ``"TiengAnh1GS"``).  Nếu None → derive từ ``pdf_filename``.
            Một nhãn không nằm trong whitelist bị bỏ qua.
        pdf_filename: tên file gốc của PDF (vd
            ``"Tieng-anh-3-Global-Success-Tap-1.pdf"``) — dùng để derive
            whitelist label.

    Returns:
        :class:`PageProvenance` chứa graph + 2 dict lookup + pdf_label đã dùng.
        ``pdf_label`` là ``None`` khi nguồn không xác định được — khi đó
        ``ex:sourcePdf`` không được emit (xem
        :func:`_resolve_source_pdf_label`).
    """
    path = Path(blocks_jsonl)
    blocks = _read_blocks(path)
    if not blocks:
        log.warning("page_provenance: no blocks in %s", path)
        return PageProvenance(
            graph=Graph(),
            page_uri_by_number={},
            block_uri_by_id={},
            pdf_label=None,
            document_sha16=None,
        )

    doc_id = _first_nonempty(blocks, "document_id") or ""
    pdf_stub = _pdf_stub_from_doc(doc_id) or "unknown"
    # The whitelist label is derived from the original file name when the
    # caller does not supply a valid one.  Falling back to "OtherGS"
    # unconditionally made every SourcePage/SourceBlock violate the
    # ``ex:sourcePdf`` shape, because "OtherGS" is not in the SHACL
    # whitelist.  An unknown source now stays unknown: the property is
    # simply not emitted.
    original_filename = (
        pdf_filename or _first_nonempty(blocks, "source_filename")
    )
    label = _resolve_source_pdf_label(pdf_label, original_filename)
    if label is None:
        log.info(
            "page_provenance: source PDF label unknown for %s — "
            "ex:sourcePdf is omitted (no label is invented)",
            path,
        )

    # ``ex:pdfFilename`` states the name of the source PDF (see the
    # TBox: "Tên file PDF nguồn").  It used to be the SHA stub
    # (``0d20233d637d6d93.pdf``), which is a storage artefact and not
    # the name of the document: a consumer could not tell which volume
    # a page came from even though the real name was known.  The real
    # name is used when it is available; the stub is only the fallback
    # for a source whose original name was never recorded.
    pdf_filename_literal = _pdf_filename_literal(original_filename, pdf_stub)

    # Group blocks theo (page_number, block_id) — block_id là unique trong file.
    pages_seen: dict[int, set[str]] = defaultdict(set)
    block_meta: dict[str, dict[str, Any]] = {}
    for b in blocks:
        page = b.get("page_number")
        bid = b.get("block_id")
        if not isinstance(page, int) or not bid:
            continue
        pages_seen[page].add(bid)
        if bid not in block_meta:
            block_meta[bid] = {
                "page": page,
                "raw_text": (b.get("raw_text") or "")[:80],
                "block_type": b.get("block_type") or "TextBlock",
            }

    g = Graph()
    page_uri_by_number: dict[int, str] = {}
    block_uri_by_id: dict[str, str] = {}

    # --- SourcePage triples -------------------------------------------------
    for page in sorted(pages_seen):
        uri = _page_uri(pdf_stub, page)
        page_uri_by_number[page] = str(uri)
        g.add((uri, RDF.type, URIRef(ONTOLOGY_NS + "SourcePage")))
        # SHACL SourcePageShape.sh:datatype = xsd:integer (KHÔNG positiveInteger).
        # pyshacl xét strict theo shape nên phải dùng XSD.integer để conforms.
        g.add((uri, URIRef(ONTOLOGY_NS + "pageNumber"),
               Literal(page, datatype=XSD.integer)))
        # labelEn minCount 1 trên SourcePageShape.
        g.add((uri, URIRef(ONTOLOGY_NS + "labelEn"),
               Literal(f"Page {page}", lang="en")))
        # slug phải match pattern ``^page-[0-9]{1,4}$`` theo shape.
        g.add((uri, URIRef(ONTOLOGY_NS + "slug"),
               Literal(f"page-{page:04d}", datatype=XSD.string)))
        # sourcePdf: emit ONLY a whitelisted label.  The shape has no
        # sh:minCount on this property, so an unknown source simply has
        # no sourcePdf — that keeps the graph valid instead of
        # publishing a label that violates sh:in.
        # LƯU: SHACL sh:in so sánh strict — literal KHÔNG được có datatype
        # (các entry whitelist là plain Literal). Dùng rdflib.Literal(value)
        # đơn giản để datatype=None khớp.
        if label is not None:
            g.add((uri, URIRef(ONTOLOGY_NS + "sourcePdf"), Literal(label)))
        g.add((uri, URIRef(ONTOLOGY_NS + "pdfFilename"),
               Literal(pdf_filename_literal)))
        # skos:prefLabel minCount 1.
        g.add((uri, URIRef("http://www.w3.org/2004/02/skos/core#prefLabel"),
               Literal(f"page-{page:04d}", datatype=XSD.string)))

    # --- SourceBlock triples ------------------------------------------------
    for bid, meta in sorted(block_meta.items()):
        uri = _block_uri(pdf_stub, bid)
        page = meta["page"]
        block_uri_by_id[bid] = str(uri)
        page_uri = _page_uri(pdf_stub, page)
        g.add((uri, RDF.type, URIRef(ONTOLOGY_NS + "SourceBlock")))
        g.add((uri, URIRef(ONTOLOGY_NS + "partOfPage"), page_uri))
        # SourceBlockShape, SourcePageShape tương ứng (SourceBlock là
        # subclass của SourcePage → SHACL áp inherited constraints).
        # pageNumber required.
        g.add((uri, URIRef(ONTOLOGY_NS + "pageNumber"),
               Literal(page, datatype=XSD.integer)))
        # sourcePdf (inherited từ SourcePageShape) — chỉ emit khi nhãn
        # nằm trong whitelist; nếu không thì bỏ trống (xem SourcePage).
        if label is not None:
            g.add((uri, URIRef(ONTOLOGY_NS + "sourcePdf"), Literal(label)))
        # blockHash lấy 16 hex đầu từ block_id.
        block_hash_hex = bid[:16] if len(bid) >= 16 else (bid + "0" * 16)[:16]
        # Strip ký tự không phải hex để pass pattern check ở shape
        # (SourceBlockShape.sh:slug pattern ``^[a-f0-9]{6,12}$``).
        block_hash_hex = "".join(
            c if c in "0123456789abcdef" else "0" for c in block_hash_hex.lower()
        ).ljust(6, "0")[:12]
        g.add((uri, URIRef(ONTOLOGY_NS + "blockHash"),
               Literal(block_hash_hex, datatype=XSD.string)))
        # slug SHACL bắt buộc pattern ``^[a-f0-9]{6,12}$`` — dùng block_hash_hex.
        g.add((uri, URIRef(ONTOLOGY_NS + "slug"),
               Literal(block_hash_hex, datatype=XSD.string)))
        # prefLabel + labelEn minCount 1 (SourceBlockShape).
        label_text = (meta["raw_text"] or bid).strip() or bid
        g.add((uri, URIRef("http://www.w3.org/2004/02/skos/core#prefLabel"),
               Literal(label_text, datatype=XSD.string)))
        g.add((uri, URIRef(ONTOLOGY_NS + "labelEn"),
               Literal(label_text, lang="en")))

    log.info(
        "page_provenance: %d pages, %d blocks, pdf=%s stub=%s",
        len(page_uri_by_number), len(block_uri_by_id), label, pdf_stub,
    )
    return PageProvenance(
        graph=g,
        page_uri_by_number=page_uri_by_number,
        block_uri_by_id=block_uri_by_id,
        pdf_label=label,
        document_sha16=pdf_stub,
    )


# --- helpers ------------------------------------------------------------------


def _read_blocks(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        log.warning("page_provenance: blocks file not found %s", path)
        return []
    out: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as exc:
                log.warning("page_provenance: skip bad json line: %s", exc)
                continue
            if isinstance(obj, dict):
                out.append(obj)
    return out


def _first_nonempty(blocks: Iterable[dict[str, Any]], key: str) -> Optional[str]:
    for b in blocks:
        v = b.get(key)
        if v:
            return str(v)
    return None


# Public helpers for callers that need same URI convention outside this module.

__all__ = [
    "PageProvenance",
    "build_page_provenance_graph",
    "_page_uri",
    "_block_uri",
    "_pdf_stub_from_doc",
]
