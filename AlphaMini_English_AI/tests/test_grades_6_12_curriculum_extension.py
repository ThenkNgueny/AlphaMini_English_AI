"""Global Success grades 6–12: safe SHA ingestion, shared OWL links and QA scope.

All new source PDFs and physical Datasets in this suite are synthetic and live
under pytest tmp_path. No real RDF production graph is written or replaced.
"""
from __future__ import annotations

import json
from pathlib import Path

import pymupdf
import pytest
from rdflib import Graph, Literal, RDF, URIRef
from rdflib.namespace import OWL, XSD

from src.ingestion import grade_collections as collection
from src.kb.book_identity import parse_book_identity
from src.kb.grade_collection_graph import EX, RES, build_grade_collection_graph
from src.question_answering.entity_linker import link_entities
from src.question_answering.source_unit_count_v3 import parse_source_unit_count
from src.question_answering.source_unit_sampling_v3 import parse_unit_sample_request
from src.web.new_grade_ingest_v3 import (
    is_new_grade_global_success, is_global_success_source,
)


@pytest.mark.parametrize("grade,volume", [
    (6, 1), (7, 2), (8, 1), (9, 2), (10, 1), (11, 2), (12, 2),
])
def test_identity_and_registration_scope_for_high_grades(grade, volume):
    name = f"Tieng-Anh-{grade}-Global-Success-Tap-{volume}.pdf"
    assert collection.grade_volume(name) == (grade, volume)
    book = parse_book_identity(name)
    assert book.is_known
    assert (book.grade_number, book.tap_number) == (grade, volume)
    assert book.grade_uri == f"https://alphamini.edu.vn/resource/GS-G{grade}"
    assert book.book_uri == f"https://alphamini.edu.vn/resource/GS-G{grade}-B{volume}"
    assert is_new_grade_global_success(name)
    assert is_global_success_source(name)
    assert link_entities(f"Từ vựng lớp {grade} tập {volume} trang 10").grades == [grade]
    assert link_entities(f"Global Success {grade} volume {volume}").grades == [grade]
    assert link_entities(f"GS-G{grade}-B{volume}").grades == [grade]


def test_recover_actual_upload_filename_with_sgk_prefix():
    # This is the original name stored in the local Web Upload database.
    name = "SGK Tiếng Anh 6 tập 1 - Global Success-mau.pdf"
    assert collection.grade_volume(name) == (6, 1)
    identity = parse_book_identity(name)
    assert identity.is_known
    assert (identity.grade_number, identity.tap_number) == (6, 1)
    assert is_new_grade_global_success(name)
    assert is_global_success_source(name)


@pytest.mark.parametrize("name", [
    "Tieng Anh 13 Global Success Tap 1.pdf",
    "Tieng Anh 12 Test Book.pdf",
    "Tieng Anh 8 Another Publisher.pdf",
    "Tieng Anh 12 Global Success Tap 3.pdf",
])
def test_wrong_series_or_invalid_grade_does_not_enter_kb(name):
    assert collection.grade_volume(name) is None or name.endswith("Tap 3.pdf")
    assert not parse_book_identity(name).is_known


def test_qa_scope_distinguishes_grades_6_to_12_from_unit_amount():
    assert link_entities("Grade 12 Unit 3").grades == [12]
    assert link_entities("Lớp 10 Unit 12").grades == [10]
    assert link_entities("GS12").grades == [12]
    count = parse_source_unit_count("Bao nhiêu Unit từ lớp 6 đến lớp 12?")
    assert count is not None and count.grades == tuple(range(6, 13))
    sample = parse_unit_sample_request(
        "Lấy mỗi lớp 3 Unit ngẫu nhiên từ lớp 6 đến lớp 12"
    )
    assert sample is not None and sample.per_grade
    assert sample.count == 3 and sample.grades == tuple(range(6, 13))
    group = parse_unit_sample_request("Lấy mỗi lớp 3 Unit ngẫu nhiên trong 12 lớp")
    assert group is not None
    assert group.declared_groups == 12 and group.grades == ()


def _source(tmp_path: Path, grade: int, volume: int) -> tuple[Path, str]:
    dest = tmp_path / "original"
    dest.mkdir(exist_ok=True)
    filename = f"Tieng-Anh-{grade}-Global-Success-Tap-{volume}.pdf"
    pdf = dest / f"uploaded-{grade}-{volume}.pdf"
    doc = pymupdf.open()
    doc.new_page().insert_text((65, 65), f"Global Success Grade {grade} Volume {volume}")
    doc.save(pdf)
    doc.close()

    root = tmp_path / "data" / "datasets"
    sha = collection.sha256_file(pdf)
    dsid = "ds-" + sha[:16]
    folder = root / dsid
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "dataset.json").write_text(json.dumps({
        "dataset_id": dsid,
        "source_sha256": sha,
        "source_filename": filename,
        "total_pages": 1,
        "pages": [{"page_number": 1, "blocks": [{
            "block_id": f"d{sha[:32]}-p0001-b0001",
            "content_type": "vocabulary",
            "normalized_text": f"grade{grade}",
        }]}],
    }), encoding="utf-8")
    return pdf, filename


def test_extension_catalogue_idempotent_and_linked_to_single_global_success(tmp_path, monkeypatch):
    monkeypatch.setattr(collection, "BASELINE_VOLUMES", {})
    root = tmp_path / "data" / "datasets"
    sources = {}
    for grade, volume in ((6, 1), (7, 2), (12, 1), (12, 2)):
        pdf, name = _source(tmp_path, grade, volume)
        entry = collection.register_uploaded_source(name, pdf, datasets_root=root)
        assert entry["dataset_id"] == "ds-" + entry["sha256"][:16]
        assert collection.register_uploaded_source(name, pdf, datasets_root=root) == entry
        sources[grade, volume] = entry

    catalogue = collection.build_collections(
        tmp_path / "original", root
    )
    # Names of SHA-named blobs MUST NOT be auto-detected from content: only
    # the registered original file name is valid.
    assert [row["grade"] for row in catalogue["collections"]] == [6, 7, 12]
    by_grade = {row["grade"]: row for row in catalogue["collections"]}
    assert by_grade[6]["missing_volumes"] == [2]
    assert by_grade[7]["missing_volumes"] == [1]
    assert by_grade[12]["missing_volumes"] == []
    assert by_grade[12]["status"] == "COMPLETE"
    assert len({child["source_sha256"] for group in catalogue["collections"]
                for child in group["children"]}) == 4
    from src.question_answering.grade_collection_scope import build_v3_graph_index
    index = build_v3_graph_index(catalogue)
    assert len(index.dataset_graphs) == 4
    assert sorted({book.grade for book in index.books}) == [6, 7, 12]

    metadata = build_grade_collection_graph(catalogue)
    for grade, volume in sources:
        sha = sources[grade, volume]["sha256"]
        grade_uri = RES[f"GS-G{grade}"]
        book_uri = RES[f"GS-G{grade}-B{volume}"]
        source_uri = RES[f"GS-SOURCE-DATASET-{sha}"]
        assert (RES.GlobalSuccess, EX.hasGrade, grade_uri) in metadata
        assert (grade_uri, EX.partOfCurriculum, RES.GlobalSuccess) in metadata
        assert (grade_uri, RDF.type, EX.Grade) in metadata
        assert (book_uri, RDF.type, EX.Book) in metadata
        assert (book_uri, EX.bookNumber, Literal(volume, datatype=XSD.integer)) in metadata
        assert (grade_uri, EX.hasBook, book_uri) in metadata
        assert (book_uri, EX.partOfGrade, grade_uri) in metadata
        assert (source_uri, EX.describesBook, book_uri) in metadata
        assert (source_uri, EX.sourceSha256, Literal(sha)) in metadata
    # Different textbooks sharing a headword must NEVER become owl:sameAs.
    assert not list(metadata.triples((None, OWL.sameAs, None)))


def test_source_collision_conflict_rejected_before_registration(tmp_path):
    root = tmp_path / "data" / "datasets"
    pdf, name = _source(tmp_path, 12, 1)
    collection.register_uploaded_source(name, pdf, datasets_root=root)
    other = tmp_path / "different.pdf"
    doc = pymupdf.open()
    doc.new_page().insert_text((65, 65), "Different textbook same slot")
    doc.save(other)
    doc.close()
    with pytest.raises(ValueError, match="original SHA Dataset"):
        collection.register_uploaded_source(name, other, datasets_root=root)


def test_single_unsplit_high_grade_book_is_not_missing_fictitious_volume(tmp_path, monkeypatch):
    monkeypatch.setattr(collection, "BASELINE_VOLUMES", {})
    root = tmp_path / "data" / "datasets"
    pdf, original = _source(tmp_path, 11, 1)
    unsplit = "Tieng-Anh-11-Global-Success-Student-Book.pdf"
    collection.register_uploaded_source(unsplit, pdf, datasets_root=root)
    cat = collection.build_collections(tmp_path / "original", root)
    grade = next(c for c in cat["collections"] if c["grade"] == 11)
    assert grade["source_format"] == "unsplit_full_book"
    assert grade["expected_volumes"] == [1]
    assert grade["missing_volumes"] == []
    assert grade["status"] == "COMPLETE"


def test_existing_owl_plus_source_catalogue_passes_shacl_without_duplicate_book_labels():
    from src.ontology.shacl_validator import validate_graph
    ontology = Graph().parse("ontology/education.ttl", format="turtle")
    catalogue = build_grade_collection_graph(collection.build_collections())
    shapes = Graph().parse("ontology/education_shapes.ttl", format="turtle")
    assert validate_graph(catalogue, shapes_graph=shapes).conforms
    assert validate_graph(ontology + catalogue, shapes_graph=shapes).conforms


def test_owl_grade_entities_share_series_without_fabricated_books():
    ontology = Graph().parse("ontology/education.ttl", format="turtle")
    for grade in range(1, 13):
        uri = RES[f"GS-G{grade}"]
        assert (uri, RDF.type, EX.Grade) in ontology
        assert (uri, EX.gradeNumber, Literal(grade, datatype=XSD.integer)) in ontology
        assert (RES.GlobalSuccess, EX.hasGrade, uri) in ontology
        assert (uri, EX.partOfCurriculum, RES.GlobalSuccess) in ontology
    # Grade 6-12 have conceptual identities, not asserted Book ABox before
    # their genuine PDF has been registered/mapped and published.
    for grade in range(6, 13):
        assert not list(ontology.objects(RES[f"GS-G{grade}"], EX.hasBook))
    shapes = Graph().parse("ontology/education_shapes.ttl", format="turtle")
    from rdflib.namespace import SH
    # A valid grade upper-bound keeps the two-digit grades representable.
    grade_bounds = list(shapes.subjects(SH.path, EX.gradeNumber))
    assert grade_bounds
    assert any((s, SH.maxInclusive, Literal(12)) in shapes for s in grade_bounds)
