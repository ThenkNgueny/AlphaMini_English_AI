"""Build/publish a source-evidence-only bridge inside the primary Fuseki KB.

The bridge uses full PDF SHA and exact SourcePage/SourceBlock URI matches;
it never infers Word Sense or owl:sameAs. It is a *separate named graph* in
/AlphaminiEnglishAi so old RDF remains intact and the link is revocable.

Without --execute: read-only report. Execute requires the same scoped
ALPHAMINI_PRODUCTION_PUBLISH_APPROVED=1 guard as primary RDF ingestion.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import os

from rdflib import Graph
from rdflib.compare import isomorphic

from src.ingestion.grade_collections import build_collections
from src.kb.incremental_v3 import file_sha256
from src.mapping.refresh_lexical_v3 import _input_signature
from src.kb.fuseki_client import FusekiClient
from src.kb.legacy_v3_bridge import BRIDGE_URI, SOURCE_PREFIX, build_bridge
from src.kb.publication_guard import (
    PRODUCTION_DATASET, require_production_publish_approval,
)
from scripts.migrate_v3_to_primary import (
    BASE, BACKUP_ROOT, _counts, _get_rdf, _graph,
)
from scripts.sync_v3_isolated import (
    CATALOGUE_URI, LEXICAL_URI, _rdf11_equivalent_form,
)


def _same(left: Graph, right: Graph) -> bool:
    return isomorphic(_rdf11_equivalent_form(left), _rdf11_equivalent_form(right))


def build_primary_bridge() -> tuple[Graph, dict]:
    cat = build_collections()
    hashes = {
        child["source_sha256"]: (group["grade"], child["volume"])
        for group in cat["collections"] for child in group["children"]
        if child["physical_dataset_present"] and not child["missing_pages"]
    }
    inventory = _counts(PRODUCTION_DATASET)
    if CATALOGUE_URI not in inventory:
        raise RuntimeError("Missing v3 primary catalogue")
    catalogue = _graph(_get_rdf(PRODUCTION_DATASET, CATALOGUE_URI))
    sources = {}
    for sha in sorted(hashes):
        uri = SOURCE_PREFIX + sha
        if uri not in inventory:
            raise RuntimeError("Missing published SHA graph: " + uri)
        graph = _graph(_get_rdf(PRODUCTION_DATASET, uri))
        if len(graph) != inventory[uri]:
            raise RuntimeError("Published graph count mismatch: " + uri)
        sources[uri] = graph
    if LEXICAL_URI not in inventory:
        raise RuntimeError("Primary lexical evidence graph is missing")
    lexical_file = Path("data/rdf/v3/semantic/lexical_forms.ttl")
    lexical_state_file = Path("data/rdf/v3/semantic/state.json")
    if not lexical_file.is_file() or not lexical_state_file.is_file():
        raise RuntimeError("Locally validated lexical source proof missing")
    lexical_state = json.loads(lexical_state_file.read_text(encoding="utf-8"))
    expected_signature = _input_signature(
        Path("data/datasets"), Path("data/rdf/v3/sources"),
        Path("ontology/education_shapes.ttl"),
    )
    if (lexical_state.get("input_signature") != expected_signature
            or lexical_state.get("rdf_sha256") != file_sha256(lexical_file)
            or lexical_state.get("shacl_conforms") is not True
            or lexical_state.get("source_sha_inventory") != sorted(hashes)):
        raise RuntimeError("Lexical evidence is stale or source provenance unverified")
    lexical = _graph(_get_rdf(PRODUCTION_DATASET, LEXICAL_URI))
    offline_lexical = Graph().parse(lexical_file, format="turtle")
    if len(lexical) != inventory[LEXICAL_URI] or not _same(lexical, offline_lexical):
        raise RuntimeError("Primary lexical evidence differs from current validated source RDF")
    legacy = {}
    for uri, expected in sorted(inventory.items()):
        if uri.startswith("urn:alphamini:kb-v3:") or \
                uri.startswith("urn:alphamini:shacl:"):
            continue
        graph = _graph(_get_rdf(PRODUCTION_DATASET, uri))
        if len(graph) != expected:
            raise RuntimeError("Legacy graph changed during evidence collection: " + uri)
        legacy[uri] = graph
    bridge, report = build_bridge(
        legacy, sources, catalogue, full_hashes=hashes, lexical=lexical,
    )
    report["lexical_graph_exact_verified"] = True
    report["lexical_rdf_sha256"] = file_sha256(lexical_file)
    report["legacy_graphs_examined"] = len(legacy)
    report["target_dataset"] = PRODUCTION_DATASET
    report["target_fuseki"] = BASE
    report["source_graphs_examined"] = len(sources)
    report["timestamp_utc"] = datetime.now(timezone.utc).isoformat()
    return bridge, report


def publish_bridge(*, execute: bool = False, candidate_rdf: Path | None = None) -> dict:
    bridge, report = build_primary_bridge()
    if candidate_rdf is not None:
        # Save a reproducible candidate without writing any Fuseki graph.
        candidate_rdf = Path(candidate_rdf)
        candidate_rdf.parent.mkdir(parents=True, exist_ok=True)
        pending = candidate_rdf.with_suffix(".ttl.pending")
        pending.write_text(bridge.serialize(format="turtle"), encoding="utf-8")
        if not _same(Graph().parse(pending, format="turtle"), bridge):
            pending.unlink(missing_ok=True)
            raise RuntimeError("Local source-lexical bridge roundtrip failed")
        os.replace(pending, candidate_rdf)
        report["local_candidate_rdf"] = str(candidate_rdf)
        report["local_candidate_sha256"] = file_sha256(candidate_rdf)
    current = _counts(PRODUCTION_DATASET)
    previous = _get_rdf(PRODUCTION_DATASET, BRIDGE_URI) if BRIDGE_URI in current else None
    if previous is not None and _same(_graph(previous), bridge):
        report["publish_status"] = "ALREADY_EXACT_VERIFIED"
        report["writes"] = False
        return report
    report["publish_status"] = "READ_ONLY_PLAN" if not execute else "PUBLISH_PENDING"
    report["writes"] = False
    if not execute:
        return report

    client = FusekiClient(endpoint=BASE, dataset=PRODUCTION_DATASET, timeout=180)
    require_production_publish_approval(client)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder = BACKUP_ROOT / ("legacy_source_bridge_" + stamp)
    folder.mkdir(parents=True, exist_ok=False)
    manifest = folder / "manifest.json"
    backup = folder / "previous_bridge.nt.gz"
    if previous is not None:
        with gzip.open(backup, "wb") as stream:
            stream.write(previous)
        with gzip.open(backup, "rb") as stream:
            if stream.read() != previous:
                raise RuntimeError("Bridge rollback backup failed readback")
    report["old_graph_present"] = previous is not None
    report["old_graph_sha256"] = hashlib.sha256(previous).hexdigest() if previous else None
    report["backup_path"] = str(backup) if previous else None
    report["publish_status"] = "BACKUP_VERIFIED"
    manifest.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")

    # Verify no concurrent edit to the bridge or any other named graph count.
    if _counts(PRODUCTION_DATASET) != current:
        raise RuntimeError("Concurrent primary KB update during bridge generation")
    require_production_publish_approval(client)
    if not bridge:
        raise RuntimeError("Refuse to publish empty bridge")
    client.upload_turtle(bridge.serialize(format="turtle"), graph=BRIDGE_URI, replace=True)
    observed = _graph(_get_rdf(PRODUCTION_DATASET, BRIDGE_URI))
    if not _same(observed, bridge):
        raise RuntimeError("Primary legacy-v3 bridge exact RDF read-back mismatch")
    after = _counts(PRODUCTION_DATASET)
    if after.get(BRIDGE_URI) != len(bridge):
        raise RuntimeError("Bridge triple count mismatch")
    for uri, size in current.items():
        if uri != BRIDGE_URI and after.get(uri) != size:
            raise RuntimeError("Unexpected pre-existing primary KB graph changed: " + uri)
    report["publish_status"] = "COMPLETE_EXACT_VERIFIED"
    report["writes"] = True
    report["bridge_triples"] = len(bridge)
    report["manifest"] = str(manifest)
    manifest.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--candidate-rdf", type=Path, default=None,
                        help="Save source-backed candidate Turtle locally; no Fuseki write")
    parser.add_argument("--report", default="data/reports/legacy_v3_bridge_20261112.json")
    args = parser.parse_args()
    result = publish_bridge(execute=args.execute, candidate_rdf=args.candidate_rdf)
    path = Path(args.report)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf8")
    print(json.dumps({
        "publish_status": result["publish_status"],
        "legacy_examined": result["legacy_graphs_examined"],
        "legacy_linked": len(result["linked_legacy_graphs"]),
        "legacy_unmapped": len(result["unmapped_legacy_graphs"]),
        "verified_block_links": result["verified_block_links"],
        "verified_page_links": result["verified_page_links"],
        "verified_entity_links": result["verified_entity_links"],
        "verified_lexical_evidence_links": result["verified_lexical_evidence_links"],
        "lexical_candidates_rejected": result["lexical_source_block_candidates_rejected"],
        "lexical_alternate_forms_ignored": result["lexical_alternate_forms_ignored"],
        "lexical_source_verified_possessive_pairs": result["lexical_source_verified_possessive_pairs"],
        "unmatched_lexical_candidates_for_review": len(result["lexical_rejection_review_queue"]),
        "lexical_exact_verified": result["lexical_graph_exact_verified"],
        "name_scope_mismatches": result["name_scope_mismatches"],
        "triples": result["bridge_triples"],
        "report_path": str(path),
    }, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
