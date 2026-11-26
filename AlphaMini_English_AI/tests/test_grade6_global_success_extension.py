"""Grade 6 is a *new* Global Success source, never a replacement of G1–G5.

Tests use temporary tiny PDFs and temporary SHA dataset JSONs. None of the
real 8 source Datasets or staged/production Fuseki graphs are modified.
"""
import json
from pathlib import Path

import pymupdf
import pytest

import src.ingestion.grade_collections as collection
from src.kb.book_identity import parse_book_identity
from src.kb.grade_collection_graph import build_grade_collection_graph, EX
from src.question_answering.grade_collection_scope import build_v3_graph_index
from src.question_answering.entity_linker import link_entities


@pytest.fixture
def grade6_workspace(tmp_path, monkeypatch):
    source = tmp_path / "TaiLieu"
    source.mkdir()
    dataset_root = tmp_path / "data" / "datasets"
    dataset_root.mkdir(parents=True)
    monkeypatch.setattr(collection, "BASELINE_VOLUMES", {})
    return source, dataset_root


def _create_grade6(source_root: Path, datasets_root: Path, volume: int) -> tuple[Path, dict]:
    name = f"Tieng-Anh-6-Global-Success-Tap-{volume}.pdf"
    pdf = source_root / ("uploaded-" + str(volume) + ".pdf")
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), f"Global Success Grade 6 - Volume {volume}")
    doc.save(pdf)
    doc.close()
    sha = collection.sha256_file(pdf)
    dsid = "ds-" + sha[:16]
    folder = datasets_root / dsid
    folder.mkdir()
    (folder / "dataset.json").write_text(json.dumps({
        "dataset_id": dsid, "source_sha256": sha, "source_filename": name,
        "total_pages": 1, "pages": [{
            "page_number": 1, "block_count": 1, "blocks": [
                {"block_id": f"{dsid}-page-001-b01", "content_type": "vocabulary",
                 "normalized_text": f"lesson {volume}"}
            ],
        }],
    }), encoding="utf-8")
    return pdf, {"source_filename": name, "dataset_id": dsid, "sha": sha}


def test_filename_and_book_identity_grade6():
    assert collection.grade_volume("Tiếng Anh 6 Global Success Tập 1.pdf") == (6, 1)
    assert collection.grade_volume("Tieng-Anh-6-Global-Success-Tap-2.pdf") == (6, 2)
    assert collection.grade_volume("Tieng Anh 6 Test Book.pdf") is None
    # The same authenticated series now supports all extension grades 6-12.
    assert collection.grade_volume("Tieng Anh 7 Global Success Tap 1.pdf") == (7, 1)
    assert collection.grade_volume("Tieng Anh 12 Global Success Tap 2.pdf") == (12, 2)
    assert collection.grade_volume("Tieng Anh 13 Global Success Tap 1.pdf") is None
    identity = parse_book_identity("Tieng-Anh-6-Global-Success-Tap-2.pdf")
    assert identity.grade_number == 6
    assert identity.book_uri.endswith("GS-G6-B2")
    assert link_entities("Từ vựng lớp 6 tập 1 trang 10").grades == [6]
    assert link_entities("Which dialogues are in grade 6 volume 2?").grades == [6]


def test_register_grade6_uploaded_pdf_same_sha_no_duplicate_and_partial_collection(grade6_workspace):
    src, root = grade6_workspace
    pdf, info = _create_grade6(src, root, 1)
    registry = root.parent / "collections" / "source_registry.json"
    result = collection.register_uploaded_source(info["source_filename"], pdf, datasets_root=root)
    assert result["dataset_id"] == info["dataset_id"]
    before = registry.read_bytes()
    again = collection.register_uploaded_source(info["source_filename"], pdf, datasets_root=root)
    assert again == result
    assert registry.read_bytes() == before
    cat = collection.build_collections(src, root)
    assert len(cat["collections"]) == 1
    grade = cat["collections"][0]
    assert grade["grade"] == 6
    assert grade["missing_volumes"] == [2]
    assert grade["status"] == "PARTIAL"
    assert len(grade["children"]) == 1
    assert grade["children"][0]["physical_dataset_present"] is True
    assert grade["children"][0]["source_sha256"] == info["sha"]
    idx = build_v3_graph_index(cat)
    assert len(idx.dataset_graphs) == 1
    assert idx.books[0].grade == 6 and idx.books[0].volume == 1
    graph = build_grade_collection_graph(cat)
    assert any(str(obj) == "6" for obj in graph.objects(None, EX.gradeCollectionNumber))
    from rdflib import URIRef
    resource = "https://alphamini.edu.vn/resource/"
    assert (URIRef(resource + "GlobalSuccess"), EX.hasGrade,
            URIRef(resource + "GS-G6")) in graph


def test_both_uploaded_volumes_complete_one_logical_grade(grade6_workspace):
    src, root = grade6_workspace
    for volume in (1, 2):
        pdf, info = _create_grade6(src, root, volume)
        collection.register_uploaded_source(info["source_filename"], pdf, datasets_root=root)
    cat = collection.build_collections(src, root)
    assert len(cat["collections"]) == 1
    grade = cat["collections"][0]
    assert grade["missing_volumes"] == []
    assert grade["status"] == "COMPLETE"
    assert len(grade["children"]) == 2
    assert len({c["source_sha256"] for c in grade["children"]}) == 2


def test_duplicate_slot_and_source_tampering_refused(grade6_workspace):
    src, root = grade6_workspace
    pdf, info = _create_grade6(src, root, 1)
    collection.register_uploaded_source(info["source_filename"], pdf, datasets_root=root)
    different = src / "different.pdf"
    doc = pymupdf.open()
    doc.new_page().insert_text((70, 70), "DIFFERENT ISBN, SAME GRADE SLOT")
    doc.save(different)
    doc.close()
    other_sha = collection.sha256_file(different)
    ds = root / ("ds-" + other_sha[:16])
    ds.mkdir()
    (ds / "dataset.json").write_text(json.dumps({
        "dataset_id": ds.name, "source_sha256": other_sha, "source_filename": info["source_filename"],
        "total_pages": 1, "pages": [{"page_number": 1, "blocks": []}],
    }), encoding="utf-8")
    with pytest.raises(ValueError, match="Different PDF SHA"):
        collection.register_uploaded_source(info["source_filename"], different, datasets_root=root)
    pdf.write_bytes(pdf.read_bytes() + b"tampered")
    with pytest.raises(ValueError, match="changed"):
        collection.build_collections(src, root)


def test_grade1_to_5_existing_inventory_unchanged():
    catalogue = collection.build_collections()
    baseline = [c for c in catalogue["collections"] if c["grade"] <= 5]
    assert len(baseline) == 5
    assert {c["grade"]: len(c["children"]) for c in baseline} == {
        1: 1, 2: 1, 3: 2, 4: 2, 5: 2
    }
    assert len({x["source_sha256"] for c in baseline for x in c["children"]}) == 8
    assert sum(len(x["processed_pages"]) for c in baseline for x in c["children"]) == 630
