"""SHACL validator — Phase 4 (RDF candidate → SHACL validate → PASS/FAIL).

Theo spec §13:
    RDF Candidate
    ↓
    SHACL Validate
    ↓
    VALID → Staging Graph → Fuseki
    INVALID → Review Queue

Dùng pyshacl. KHÔNG import fact lỗi vào KB production.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from rdflib import Graph

from src.ontology.loader import load_shapes

try:
    from pyshacl import validate as _pyshacl_validate
except Exception:  # pragma: no cover — fallback nếu pyshacl lỗi import
    _pyshacl_validate = None  # type: ignore[assignment]


@dataclass
class ShaclReport:
    """Kết quả validate."""

    conforms: bool
    n_violations: int
    violations_text: str
    graph: Graph

    def to_dict(self) -> dict:
        return {
            "conforms": self.conforms,
            "n_violations": self.n_violations,
            "violations": self.violations_text,
        }


def validate_graph(
    candidate: Graph,
    *,
    shapes_graph: Optional[Graph] = None,
    base_dir: Optional[Path] = None,
) -> ShaclReport:
    """Validate candidate graph against SHACL shapes.

    Args:
        candidate: Graph RDF cần validate.
        shapes_graph: Graph chứa SHACL NodeShapes; nếu None sẽ load từ
            ``ontology/education_shapes.ttl``.
        base_dir: thư mục chứa ontology/ nếu muốn override path.

    Returns:
        ShaclReport với conforms=True/False.
    """
    if _pyshacl_validate is None:
        return ShaclReport(
            conforms=False,
            n_violations=0,
            violations_text="pyshacl not available",
            graph=candidate,
        )

    if shapes_graph is None:
        shapes_graph = load_shapes(base=base_dir)

    try:
        result = _pyshacl_validate(
            candidate,
            shacl_graph=shapes_graph,
            inference="none",
            abort_on_first=False,
            meta_shacl=False,
            debug=False,
            serialize_report_graph=False,
        )
    except Exception as exc:  # pragma: no cover
        return ShaclReport(
            conforms=False,
            n_violations=0,
            violations_text=f"pyshacl exception: {exc}",
            graph=candidate,
        )

    # pyshacl returns (conforms, results_graph, results_text)
    conforms, _results_graph, results_text = result

    n_violations = results_text.count("sh:ViolationResult") if results_text else 0
    if not conforms and n_violations == 0 and results_text:
        # Fallback count: any "Violation" string occurrences.
        n_violations = results_text.count("Violation")

    return ShaclReport(
        conforms=bool(conforms),
        n_violations=int(n_violations),
        violations_text=results_text or "",
        graph=candidate,
    )


__all__ = ["ShaclReport", "validate_graph"]
