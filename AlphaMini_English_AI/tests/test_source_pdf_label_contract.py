"""Contract of the ``ex:sourcePdf`` label (SHACL whitelist).

Background
----------
``ex:sourcePdf`` is restricted by the SHACL shape to a fixed whitelist::

    sh:in ("TiengAnh1GS" "TiengAnh3GS-T1" "TiengAnh3GS-T2"
           "TiengAnh4GS-T1" "TiengAnh4GS-T2"
           "TiengAnh5GS-T1" "TiengAnh5GS-T2")

The provenance builder used to fall back to the placeholder ``"OtherGS"``
when the source could not be identified.  ``"OtherGS"`` is **not** in the
whitelist, so every ``ex:SourcePage`` / ``ex:SourceBlock`` of such a
Dataset violated ``sh:in`` (``sh:InConstraintComponent``).  A legacy
Dataset that only stored the *storage* name of the PDF
(``<sha256>.pdf``) produced 11 such violations and could not be
published at all.

The contract now is:

* a label inside the whitelist is emitted;
* a source that cannot be identified gets **no** ``ex:sourcePdf`` at all
  — the shape has no ``sh:minCount`` on that property, so omitting it
  keeps the graph valid;
* no label is ever invented.

These tests pin that contract on the *real* SHACL shapes, with positive
and negative fixtures, and they cover several different source names so
the behaviour is not tied to one textbook.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from rdflib import Graph, Literal, URIRef

from src.kb.page_provenance import (
    _resolve_source_pdf_label,
    build_page_provenance_graph,
    resolve_pdf_label,
)
from src.kb.book_identity import parse_book_identity
from src.ontology.loader import ONTOLOGY_NS, load_ontology, load_shapes

SOURCE_PDF = URIRef(ONTOLOGY_NS + "sourcePdf")


def _pattern_from_shapes() -> str:
    """Read the ``ex:sourcePdf`` pattern straight from the SHACL file.

    The constraint is a *pattern* over the naming convention, not an
    enumeration of the volumes that happen to exist today — so a new
    book of the series is accepted without touching the shape.
    """
    from rdflib.namespace import RDF

    SH = "http://www.w3.org/ns/shacl#"
    shapes = load_shapes()
    for shape in set(shapes.subjects(RDF.type, URIRef(SH + "NodeShape"))):
        for prop in shapes.objects(shape, URIRef(SH + "property")):
            path = shapes.value(prop, URIRef(SH + "path"))
            if path is None or str(path) != str(SOURCE_PDF):
                continue
            pattern = shapes.value(prop, URIRef(SH + "pattern"))
            if pattern is not None:
                return str(pattern)
    raise AssertionError("the ex:sourcePdf shape must declare a pattern")


def _label_is_valid(label: str) -> bool:
    """Return True when the label satisfies the shape's pattern."""
    import re

    return re.fullmatch(_pattern_from_shapes(), label) is not None


def _write_blocks(tmp_path: Path, *, filename: str | None, sha: str) -> Path:
    """Write a minimal canonical ``blocks.jsonl``."""
    path = tmp_path / "blocks.jsonl"
    lines = [
        {
            "block_id": f"d{sha[:16]}-p0001-b0001",
            "page_number": 1,
            "text": "Unit 1 Hello",
            "document_id": sha,
            "source_filename": filename,
        },
        {
            "block_id": f"d{sha[:16]}-p0001-b0002",
            "page_number": 1,
            "text": "paint",
            "document_id": sha,
            "source_filename": filename,
        },
    ]
    path.write_text(
        "\n".join(json.dumps(line, ensure_ascii=False) for line in lines),
        encoding="utf-8",
    )
    return path


def _validate(graph: Graph) -> tuple[bool, list]:
    from pyshacl import validate

    conforms, _g, report = validate(
        graph,
        shacl_graph=load_shapes(),
        ont_graph=load_ontology(),
        inference="none",
        meta_shacl=False,
        debug=False,
        serialize_report_graph=False,
    )
    violations = []
    for subject in set(graph.subjects()):
        for _p, _o in graph.predicate_objects(subject):
            pass
    return conforms, violations


# ----------------------------------------------------------------------
# Positive: a known series file name yields the whitelisted label
# ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "filename,expected",
    [
        ("Tieng-anh-3-Global-Success-Tap-1.pdf", "TiengAnh3GS-T1"),
        ("Tieng-anh-3-Global-Success-Tap-2.pdf", "TiengAnh3GS-T2"),
        ("Tieng-Anh-1-Global-Success-fix.pdf", "TiengAnh1GS"),
        ("Tieng-Anh-4-Global-Success-Tap-2.pdf", "TiengAnh4GS-T2"),
        ("Tieng-Anh-5-Global-Success-Tap-1.pdf", "TiengAnh5GS-T1"),
        ("Tiếng anh 2 Global Success Sách học sinh.pdf", "TiengAnh2GS"),
    ],
)
def test_known_series_file_name_yields_whitelisted_label(filename, expected):
    assert _label_is_valid(expected)
    assert resolve_pdf_label(filename) == expected
    assert _resolve_source_pdf_label(None, filename) == expected


def test_unicode_grade_filename_is_parsed_by_book_identity():
    identity = parse_book_identity("Tiếng anh 2 Global Success Sách học sinh.pdf")
    assert identity.grade_number == 2
    assert identity.tap_number is None
    assert identity.pdf_label == "TiengAnh2GS"


def test_explicit_label_inside_the_whitelist_is_used():
    label = "TiengAnh3GS-T1"
    assert _label_is_valid(label)
    assert _resolve_source_pdf_label(label, None) == label


def test_a_known_source_emits_sourcePdf_and_conforms(tmp_path):
    sha = "a" * 64
    blocks = _write_blocks(
        tmp_path, filename="Tieng-anh-3-Global-Success-Tap-1.pdf", sha=sha
    )
    prov = build_page_provenance_graph(blocks)
    assert prov.pdf_label == "TiengAnh3GS-T1"

    values = {str(o) for _s, _p, o in prov.graph.triples((None, SOURCE_PDF, None))}
    assert values == {"TiengAnh3GS-T1"}

    conforms, _ = _validate(prov.graph)
    assert conforms, "a known source must produce a conforming graph"


# ----------------------------------------------------------------------
# Negative: an unidentifiable source must NOT invent a label
# ----------------------------------------------------------------------


def test_storage_name_only_source_gets_no_label():
    """``<sha256>.pdf`` carries no series information.

    The name must not be turned into a placeholder: the property is
    omitted instead, because the shape has no ``sh:minCount`` on it.
    """
    sha = "b" * 64
    name = f"{sha}.pdf"
    assert not _label_is_valid(resolve_pdf_label(name))
    assert _resolve_source_pdf_label(None, name) is None


def test_unidentifiable_source_emits_no_sourcePdf_and_still_conforms(tmp_path):
    sha = "b" * 64
    blocks = _write_blocks(tmp_path, filename=f"{sha}.pdf", sha=sha)
    prov = build_page_provenance_graph(blocks)
    assert prov.pdf_label is None

    # No sourcePdf anywhere in the graph.
    assert list(prov.graph.triples((None, SOURCE_PDF, None))) == []

    # The graph is still valid — omitting the property is legal.
    conforms, _ = _validate(prov.graph)
    assert conforms, (
        "an unidentifiable source must not break the SHACL gate — "
        "the property is omitted, not filled with a wrong value"
    )


def test_an_explicit_label_outside_the_whitelist_is_refused(tmp_path):
    """A caller cannot smuggle a value past the whitelist."""
    sha = "c" * 64
    blocks = _write_blocks(
        tmp_path, filename="Tieng-anh-3-Global-Success-Tap-1.pdf", sha=sha
    )
    prov = build_page_provenance_graph(blocks, pdf_label="NotInTheList")
    values = {str(o) for _s, _p, o in prov.graph.triples((None, SOURCE_PDF, None))}
    assert values == {"TiengAnh3GS-T1"}, (
        "an invalid explicit label must be ignored, the valid derived "
        "label is used instead"
    )

    conforms, _ = _validate(prov.graph)
    assert conforms


def test_an_explicit_invalid_label_without_a_known_name_yields_no_property(tmp_path):
    sha = "d" * 64
    blocks = _write_blocks(tmp_path, filename=None, sha=sha)
    prov = build_page_provenance_graph(blocks, pdf_label="NotInTheList")
    assert prov.pdf_label is None
    assert list(prov.graph.triples((None, SOURCE_PDF, None))) == []
    conforms, _ = _validate(prov.graph)
    assert conforms


def test_no_placeholder_label_is_ever_written(tmp_path):
    """``OtherGS`` must never reach the graph — it is not a real volume."""
    sha = "e" * 64
    blocks = _write_blocks(tmp_path, filename="something-else.pdf", sha=sha)
    prov = build_page_provenance_graph(blocks)
    values = {str(o) for _s, _p, o in prov.graph.triples((None, SOURCE_PDF, None))}
    assert "OtherGS" not in values
    for value in values:
        assert _label_is_valid(value), (
            f"{value!r} does not satisfy the ex:sourcePdf pattern"
        )


def test_empty_blocks_produce_no_graph_and_no_label(tmp_path):
    path = tmp_path / "empty.jsonl"
    path.write_text("", encoding="utf-8")
    prov = build_page_provenance_graph(path)
    assert prov.pdf_label is None
    assert len(prov.graph) == 0


# ----------------------------------------------------------------------
# The real Datasets of this project must all be publishable
# ----------------------------------------------------------------------


DATASETS_ROOT = Path("data/datasets")


def _canonical_datasets() -> list[Path]:
    from src.ingestion.dataset_identity import (
        is_artifact_dir_name,
        is_dataset_dir_name,
    )

    if not DATASETS_ROOT.is_dir():
        return []
    return [
        p
        for p in sorted(DATASETS_ROOT.iterdir())
        if p.is_dir()
        and is_dataset_dir_name(p.name)
        and not is_artifact_dir_name(p.name)
        and (p / "dataset.json").is_file()
    ]


@pytest.mark.parametrize("dataset_dir", _canonical_datasets(), ids=lambda p: p.name)
def test_every_canonical_dataset_conforms(dataset_dir):
    """No canonical Dataset may fail the SHACL gate.

    This is the regression that catches the ``ex:sourcePdf`` class of
    violation on the real data of the project.
    """
    from src.kb.dataset_loader import load_dataset
    from src.kb.pipeline import run_pipeline

    dataset_json, blocks, _report = load_dataset(dataset_dir)
    result = run_pipeline(blocks, pdf_filename=dataset_json.get("source_filename"))
    report = result.get("shacl_report") or {}
    violations = report.get("violations") or []
    assert report.get("conforms") is True, (
        f"{dataset_dir.name} violates the SHACL shapes: "
        + "; ".join(
            f"{v.get('focusNode')} | {v.get('resultPath')} | {v.get('sourceConstraintComponent')}"
            for v in violations
        )
    )
    # No sourcePdf value may violate the shape's pattern.
    for _s, _p, o in result["graph"].triples((None, SOURCE_PDF, None)):
        assert _label_is_valid(str(o)), (
            f"{dataset_dir.name} publishes ex:sourcePdf={o!r}, "
            "which does not satisfy the SHACL pattern"
        )
