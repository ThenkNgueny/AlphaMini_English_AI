"""AlphaMini ontology loader: exactly one OWL and one SHACL Turtle.

* education.ttl holds the TBox, including cross-grade definitions.
* education_shapes.ttl holds all SHACL constraints.
* load_prefixes() derives namespace bindings from those two files; no
  separate prefixes.ttl file is required.
* read_cross_grade_fragment() extracts a tagged section from the unified
  Turtle to preserve historic SHA provenance for published cross-grade RDF.
"""
from __future__ import annotations

__version__ = "1.2.0"

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from rdflib import Graph

# ---------------------------------------------------------------------------
# Project URIs
# ---------------------------------------------------------------------------
ONTOLOGY_NS = "https://alphamini.edu.vn/ontology#"
RESOURCE_NS = "https://alphamini.edu.vn/resource/"
GRAPH_NS = "https://alphamini.edu.vn/graph/"
OWL = "http://www.w3.org/2002/07/owl#"
RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
RDFS = "http://www.w3.org/2000/01/rdf-schema#"
SH = "http://www.w3.org/ns/shacl#"
SKOS = "http://www.w3.org/2004/02/skos/core#"
XSD = "http://www.w3.org/2001/XMLSchema#"

DEFAULT_BASE = Path(__file__).resolve().parents[2] / "ontology"


@dataclass(frozen=True)
class OntologyBundle:
    """OWL and SHACL graphs; prefixes come from their namespace declarations."""

    ontology: Graph
    shapes: Graph
    prefixes: Graph
    base_dir: Path

    def size_summary(self) -> dict[str, int]:
        """Thống kê số triple cho sanity-check."""
        return {
            "ontology_triples": len(self.ontology),
            "shapes_triples": len(self.shapes),
            "prefixes_triples": len(self.prefixes),
        }


def _resolve(base: Optional[Path], filename: str) -> Path:
    """Ghép đường dẫn: ưu tiên `base`, fallback về repo's `ontology/`."""
    if base is None:
        base = DEFAULT_BASE
    return Path(base) / filename


def load_prefixes(base: Optional[Path] = None) -> Graph:
    """Namespace bindings derived from the canonical OWL/SHACL pair."""
    g = Graph()
    for source in (load_ontology(base), load_shapes(base)):
        for prefix, namespace in source.namespaces():
            g.bind(prefix, namespace, replace=False)
    return g


def read_cross_grade_fragment(path: str | Path, label: str) -> bytes:
    """Exact tagged extension bytes inside a canonical Turtle source.

    Exact original bytes preserve historical provenance SHA after the
    separate cross_grade source files have been retired.
    """
    if label not in ("CROSS_GRADE_TBOX", "CROSS_GRADE_SHACL"):
        raise ValueError(f"Unknown ontology section: {label}")
    contents = Path(path).read_bytes()
    # The two canonical source files can have *mixed* LF/CRLF even in
    # one checkout. Match each delimiter independently without changing a
    # single byte inside the SHA-pinned embedded archival fragment.
    prefix = (f"# BEGIN ALPHAMINI {label} "
              "(legacy section, source-state SHA preserved)").encode()
    suffix = f"# END ALPHAMINI {label}".encode()
    starts = [prefix + line_end for line_end in (b"\n", b"\r\n")
              if contents.count(prefix + line_end) == 1]
    ends = [line_end + suffix + closing for line_end in (b"\n", b"\r\n")
            for closing in (b"\n", b"\r\n")
            if contents.count(line_end + suffix + closing) == 1]
    if not starts or not ends:
        raise ValueError(f"Canonical extension missing or duplicated: {label}")
    # A LF marker may be a suffix of a CRLF marker. The longer match wins.
    start, end = max(starts, key=len), max(ends, key=len)
    if contents.count(start) != 1 or contents.count(end) != 1:
        raise ValueError(f"Canonical extension missing or duplicated: {label}")
    begin = contents.index(start) + len(start)
    finish = contents.index(end, begin)
    fragment = contents[begin:finish]
    if not fragment.strip():
        raise ValueError(f"Canonical extension empty: {label}")
    return fragment


def load_ontology(base: Optional[Path] = None) -> Graph:
    """Parse TBox: `ontology/education.ttl` (classes + properties + seed individuals)."""
    g = Graph()
    g.parse(_resolve(base, "education.ttl"), format="turtle")
    return g


def load_shapes(base: Optional[Path] = None) -> Graph:
    """Parse SHACL shapes: `ontology/education_shapes.ttl`."""
    g = Graph()
    g.parse(_resolve(base, "education_shapes.ttl"), format="turtle")
    return g


def load_bundle(base: Optional[Path] = None) -> OntologyBundle:
    """Tiện: load đủ 3 file, fail-fast nếu một file lỗi."""
    return OntologyBundle(
        prefixes=load_prefixes(base),
        ontology=load_ontology(base),
        shapes=load_shapes(base),
        base_dir=Path(base) if base else DEFAULT_BASE,
    )


def resource_uri(key: str) -> str:
    """Sinh IRI resource từ stable key: ``GS-…`` → ``<https://alphamini.edu.vn/resource/…>``.

    Tham số:
        key: chuỗi stable ID semantic (không trùng), vd ``"GS-G1"``.

    Trả về:
        IRI tuyệt đối, an toàn để dùng trong rdflib Graph.
    """
    if not key or not key.strip():
        raise ValueError("hasKey rỗng; không thể sinh resource URI")
    if key.startswith("urn:") or key.startswith("http"):
        # Cho phép nhận thẳng IRI tuyệt đối để caller linh hoạt.
        return key
    return RESOURCE_NS + key


def class_uri(local: str) -> str:
    """Sinh IRI class ontology: ``ClassLocalName`` → ``<…/ontology#ClassLocalName>``."""
    if local.startswith("http"):
        return local
    return ONTOLOGY_NS + local
