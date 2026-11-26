"""One OWL and one SHACL authoritative file; no duplicate Turtle contracts.

Legacy cross-grade RDF publication state must remain verifiable against the
exact embedded bytes, without keeping the small duplicate Turtle sources.
"""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile

from rdflib import Graph, RDF
from rdflib.namespace import OWL, SH

from src.ontology.loader import (
    load_bundle, load_prefixes, read_cross_grade_fragment,
)
from scripts.verify_ontology import verify_ontology


ROOT = Path(__file__).resolve().parents[1]


def test_exactly_one_ontology_and_one_shapes_file_are_active():
    ontology = ROOT / "ontology"
    assert {x.name for x in ontology.glob("*.ttl")} == {
        "education.ttl", "education_shapes.ttl"
    }
    assert (ontology / "catalog-v001.xml").is_file()
    assert verify_ontology(ontology)["contract_ok"] is True
    bundle = load_bundle(ontology)
    assert len(bundle.ontology) == 1601
    assert len(bundle.shapes) == 1321
    assert len(bundle.prefixes) == 0
    classes = set(bundle.ontology.subjects(RDF.type, OWL.Class))
    targets = set(bundle.shapes.objects(None, SH.targetClass))
    assert classes == targets and len(classes) == 52


def test_merged_fragments_match_verified_archive_and_old_publication_state():
    archive = ROOT / ".runtime/archives/ontology-consolidation-before-20261121.zip"
    assert archive.is_file()
    rows = [
        ("education.ttl", "cross_grade_index_v1.ttl", "CROSS_GRADE_TBOX",
         "schema_sha256"),
        ("education_shapes.ttl", "cross_grade_index_shapes_v1.ttl",
         "CROSS_GRADE_SHACL", "shapes_sha256"),
    ]
    state_path = ROOT / "data/rdf/v3/cross_grade/state.json"
    state = json.loads(state_path.read_text("utf8"))
    with ZipFile(archive) as z:
        for new, old, label, sha_key in rows:
            data = read_cross_grade_fragment(ROOT / "ontology" / new, label)
            assert data == z.read("ontology/" + old)
            assert sha256(data).hexdigest() == state[sha_key]
            assert len(Graph().parse(data=data, format="turtle")) > 0


def test_one_schema_config_does_not_redeclare_classes_or_prefixes():
    import yaml

    cfg = yaml.safe_load((ROOT / "config/ontology.yaml").read_text("utf8"))
    assert cfg["files"] == {
        "tbox": "ontology/education.ttl",
        "shapes": "ontology/education_shapes.ttl",
    }
    assert "classes" not in cfg
    from src.ontology.loader import ONTOLOGY_NS
    prefixes = dict(load_prefixes().namespaces())
    assert any(str(v) == ONTOLOGY_NS for v in prefixes.values())
