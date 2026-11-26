"""Safely publish the one cross-grade evidence index into the EXISTING Fuseki.

No source/lexical/catalogue graph is modified. Exact-RDF readback verifies
the new named graph and preserves unrelated graph cardinalities. Caller must
explicitly set ALPHAMINI_PRODUCTION_PUBLISH_APPROVED=1. Safe to rerun.
"""
from __future__ import annotations

import gzip
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from rdflib import Graph
from rdflib.compare import isomorphic

from src.ingestion.grade_collections import build_collections
from src.kb.fuseki_client import FusekiClient
from src.kb.incremental_v3 import file_sha256
from src.kb.publication_guard import PRODUCTION_DATASET, require_production_publish_approval
from src.mapping.cross_grade_evidence_v1 import URI, ROOT
from src.ontology.shacl_validator import validate_graph
from scripts.migrate_v3_to_primary import BASE, BACKUP_ROOT, _counts, _get_rdf, _graph
from scripts.sync_v3_isolated import _rdf11_equivalent_form

REPORT = Path("data/reports/gs_1_12_cross_grade_linking_v1.json")


def publish(*, execute: bool = False) -> dict:
    state = json.loads((ROOT / "state.json").read_text("utf8"))
    expected = ROOT / "cross_grade_links.ttl"
    if (state.get("graph_uri") != URI or
            state.get("shacl_conforms") is not True or
            file_sha256(expected) != state.get("rdf_sha256") or
            state.get("grade_count") != 12 or
            state.get("counts", {}).get("units") != 170 or
            state.get("counts", {}).get("source_blocks") != 89088):
        raise ValueError("Cross-grade graph not complete and SHACL validated")
    inventory = {
        c["source_sha256"]
        for g in build_collections()["collections"] for c in g["children"]
    }
    if len(inventory) != 16 or inventory != set(state["source_sha_inventory"]):
        raise ValueError("Published corpus source SHA identity changed")
    for sha, digest in state["source_graph_sha256"].items():
        if file_sha256(Path("data/rdf/v3/sources")/sha/"source.ttl") != digest:
            raise ValueError("Source RDF changed since cross-grade index construction")
    if file_sha256(Path("data/rdf/v3/semantic/lexical_forms.ttl")) != state["lexical_graph_sha256"]:
        raise ValueError("Lexical evidence changed since index construction")
    from src.ontology.loader import read_cross_grade_fragment
    # Existing publication state hashes the two historical small files,
    # while new builds hash the single canonical OWL/SHACL pair. Verify
    # either form with the original extension bytes preserved in-place.
    for name, digest, section in (
        ("ontology/education.ttl", "schema_sha256", "CROSS_GRADE_TBOX"),
        ("ontology/education_shapes.ttl", "shapes_sha256", "CROSS_GRADE_SHACL"),
    ):
        path = Path(name)
        legacy_bytes = read_cross_grade_fragment(path, section)
        actuals = {file_sha256(path), hashlib.sha256(legacy_bytes).hexdigest()}
        if state[digest] not in actuals:
            raise ValueError("Ontology or SHACL changed since index construction")
    rdf = Graph().parse(expected, format="turtle")
    shape = Graph().parse(
        data=read_cross_grade_fragment(
            "ontology/education_shapes.ttl", "CROSS_GRADE_SHACL"),
        format="turtle")
    verdict = validate_graph(rdf, shapes_graph=shape)
    if not verdict.conforms or len(rdf) != state["triple_count"]:
        raise ValueError("Publication graph failed SHACL or triple integrity check")

    before_counts = _counts(PRODUCTION_DATASET)
    full_source = "urn:alphamini:kb-v3:source:"
    if sum(x.startswith(full_source) for x in before_counts) != 16:
        raise ValueError("Missing authoritative source named graphs in production")
    existing = _get_rdf(PRODUCTION_DATASET, URI) if URI in before_counts else None
    unchanged = (existing is not None and
                 isomorphic(_rdf11_equivalent_form(_graph(existing)),
                            _rdf11_equivalent_form(rdf)))
    report = {
        "status": "ALREADY_EXACT_VERIFIED" if unchanged else "READY_TO_PUBLISH",
        "graph_uri": URI,
        "dataset": PRODUCTION_DATASET,
        "rdf_sha256": state["rdf_sha256"],
        "triples": len(rdf),
        "preserved_source_graphs": 16,
        "source_books": 16,
        "grades": 12,
        "units": 170,
        "unit_sections": 1429,
        "block_keys": 89088,
        "semantic_wordsense_certified": False,
        "approved_word_senses_inferred": 0,
        "no_owl_sameas_inferred": True,
        "execute": bool(execute),
    }
    if not execute:
        return report
    client = FusekiClient(endpoint=BASE,dataset=PRODUCTION_DATASET,timeout=190)
    require_production_publish_approval(client)

    if unchanged:
        report["status"] = "ALREADY_EXACT_VERIFIED"
        REPORT.parent.mkdir(parents=True,exist_ok=True)
        REPORT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n","utf8")
        return report

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup = BACKUP_ROOT / ("cross_grade_evidence_" + stamp)
    backup.mkdir(parents=True,exist_ok=False)
    backup_file = backup / ("prior_index.nt.gz" if existing else "new_graph.marker")
    if existing is not None:
        with gzip.open(backup_file,"wb") as f:
            f.write(existing)
        with gzip.open(backup_file,"rb") as f:
            if f.read() != existing:
                raise RuntimeError("Cross-grade original graph backup hash mismatch")
    else:
        backup_file.write_text("ABSENT: graph not previously in Fuseki\n",encoding="utf8")
    report.update(backup_directory=str(backup),
                  backup_file=str(backup_file),
                  backup_was_present=bool(existing),
                  status="BACKUP_VERIFIED")
    (backup/"manifest.json").write_text(
        json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")

    if _counts(PRODUCTION_DATASET) != before_counts:
        raise RuntimeError("Concurrent Fuseki modifications before publishing")
    require_production_publish_approval(client)
    http = client.upload_turtle(rdf.serialize(format="turtle"),
                                graph=URI,replace=True)
    after_bytes = _get_rdf(PRODUCTION_DATASET, URI)
    actual = _graph(after_bytes)
    if not isomorphic(_rdf11_equivalent_form(actual),
                      _rdf11_equivalent_form(rdf)):
        raise RuntimeError(
            f"Cross-grade graph exact readback mismatch after HTTP {http}")
    after_counts = _counts(PRODUCTION_DATASET)
    for graph_uri, size in before_counts.items():
        if graph_uri != URI and after_counts.get(graph_uri) != size:
            raise RuntimeError("Other published graph modified: " + graph_uri)
    if after_counts.get(URI) != len(rdf):
        raise RuntimeError("Cross-grade index triple-count discrepancy after readback")
    report.update(status="COMPLETE_EXACT_VERIFIED",
                  publish_http_status=http,readback_triples=len(actual),
                  published_graph_count=len(after_counts),
                  backup_directory=str(backup))
    (backup/"manifest.json").write_text(
        json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    REPORT.parent.mkdir(parents=True,exist_ok=True)
    REPORT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",
                      encoding="utf8")
    return report


if __name__ == "__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--execute",action="store_true")
    args=parser.parse_args()
    outcome=publish(execute=args.execute)
    print("CROSS_GRADE_PUBLISH",outcome["status"],
          "TRIPLES",outcome["triples"],"URI",outcome["graph_uri"],
          "BACKUP",outcome.get("backup_directory"),flush=True)
