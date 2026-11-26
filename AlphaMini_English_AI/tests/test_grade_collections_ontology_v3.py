"""Grade collections and candidate OWL v3 structural contracts."""
from pathlib import Path
import json

from rdflib import BNode, Graph, RDF, RDFS, URIRef
from rdflib.namespace import OWL, SH

from src.ingestion.grade_collections import build_collections, grade_volume, write_collections

ROOT = Path(__file__).resolve().parents[1]
EX = "https://alphamini.edu.vn/ontology#"


def test_grade_and_volume_names_are_inferred_from_actual_source_files():
    assert grade_volume("Tieng-Anh-1-Global-Success.pdf") == (1, 1)
    assert grade_volume("Tiếng anh 2 Global Success Sách học sinh.pdf") == (2, 1)
    assert grade_volume("Tieng-anh-4-Global-Success-Tap-2.pdf") == (4, 2)
    assert grade_volume("Tieng-Anh-1-Global-Success-3-trang-test.pdf") is None


def test_all_five_parent_collections_have_eight_unique_source_children():
    catalogue = build_collections(ROOT / "TaiLieu", ROOT / "data/datasets")
    baseline = [c for c in catalogue["collections"] if c["grade"] <= 5]
    assert len(baseline) == 5
    counts = {c["grade"]: len(c["children"]) for c in baseline}
    assert counts == {1: 1, 2: 1, 3: 2, 4: 2, 5: 2}
    children = [child for c in baseline for child in c["children"]]
    assert len({c["source_sha256"] for c in children}) == 8
    assert len({c["dataset_id"] for c in children}) == 8
    # An expanded workspace may also contain 6-12 books or unregistered
    # OCR pilot datasets; these must not alter the eight legacy identities.
    physical_baseline = [
        ROOT / "data/datasets" / child["dataset_id"] / "dataset.json"
        for child in children
    ]
    assert all(p.is_file() for p in physical_baseline)
    actual_pages = sum(len(json.loads(p.read_text(encoding="utf-8"))["pages"])
                       for p in physical_baseline)
    assert sum(c["physical_dataset_present"] for c in children) == 8
    assert sum(len(c["processed_pages"]) for c in children) == actual_pages
    assert sum(c["pdf_total_pages"] for c in children) == 630
    for child in children:
        assert child["dataset_id"] == "ds-" + child["source_sha256"][:16]
        assert not (set(child["processed_pages"]) & set(child["missing_pages"]))
        assert len(child["processed_pages"]) + len(child["missing_pages"]) == child["pdf_total_pages"]


def test_collection_manifest_write_does_not_touch_physical_datasets(tmp_path):
    catalogue = build_collections(ROOT / "TaiLieu", ROOT / "data/datasets")
    out = tmp_path / "collections"
    paths = write_collections(catalogue, out)
    assert len(paths) == len(catalogue["collections"])
    baseline = [p.read_bytes() for p in paths]
    again = write_collections(catalogue, out)
    assert paths == again
    assert baseline == [p.read_bytes() for p in paths]


def test_one_authoritative_ontology_and_shapes_for_all_versions():
    # One canonical name; no stale v3 candidate shadows the default loader.
    assert not (ROOT / "ontology/education_v3.ttl").exists()
    assert not (ROOT / "ontology/education_v3_shapes.ttl").exists()
    from src.ontology.loader import load_bundle
    bundle = load_bundle()
    classes = set(bundle.ontology.subjects(RDF.type, OWL.Class))
    targets = set(bundle.shapes.objects(None, SH.targetClass))
    # G6-12 UnitSection adds one OWL class to the 44 baseline classes.
    assert len(classes) == 52
    assert URIRef(EX + "UnitSection") in classes
    assert targets == classes
    assert (URIRef(EX + "Review"), OWL.disjointWith, URIRef(EX + "Unit")) in bundle.ontology
    assert (URIRef(EX + "WordSense"), RDF.type, OWL.Class) in bundle.ontology
    # Global Success has English-only Unit titles; do not invent Vietnamese titles.
    assert (URIRef(EX + "UnitShape"), SH.property, URIRef(EX + "LabelViShape")) not in bundle.shapes
    assert (URIRef(EX + "ReviewShapeV3"), SH.targetClass, URIRef(EX + "Review")) in bundle.shapes
