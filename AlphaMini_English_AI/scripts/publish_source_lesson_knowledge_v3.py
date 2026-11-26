"""Publish source-backed lesson evidence into the existing primary Fuseki ONLY.

Graph: urn:alphamini:kb-v3:lesson-source-knowledge
Dataset: http://127.0.0.1:3030/AlphaminiEnglishAi

Builds source WORDLIST IPA+Vietnamese OCR rows, typed sentence pattern/
grammar excerpts and references to the existing LexicalEvidence graph. These
are explicitly unreviewed ORIGINAL SOURCE OCR, NOT reviewed meanings or senses.

By default DRY RUN and local RDF output. --execute requires the same scoped
operator authorization as all primary publishers. Makes a complete compressed
snapshot of ALL existing named and default graphs before ONE graph PUT, then
checks exact RDF graph isomorphism and unchanged counts of other graphs.

No server creation, no Dataset creation, no PDF/JSON/source graph overwrite,
no owl:sameAs, WordSense merge or human Gold certification.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from rdflib import Graph, RDF, URIRef
from rdflib.compare import isomorphic
from rdflib.namespace import OWL

from scripts.migrate_v3_to_primary import (
    BASE, BACKUP_ROOT, _backup, _counts, _default_count, _get_rdf, _graph,
)
from scripts.primary_v3_readonly import (
    PRIMARY_DATASET, PRIMARY_ENDPOINT, verify_primary_exact_rdf_readback,
)
from scripts.sync_v3_isolated import (
    CATALOGUE_URI, LEXICAL_URI, SOURCE_URI_PREFIX, _rdf11_equivalent_form,
)
from scripts.sync_v3_primary import _validated_candidates
from src.ingestion.grade_collections import build_collections
from src.kb.fuseki_client import FusekiClient
from src.kb.incremental_v3 import file_sha256
from src.kb.publication_guard import require_production_publish_approval
from src.kb.source_lesson_knowledge_v3 import EX, GRAPH_URI, build

CANDIDATE_RDF = Path("data/rdf/v3/semantic/lesson_source_knowledge.ttl")
REPORT = Path("data/reports/source_lesson_knowledge_primary_20261112.json")
DATASETS = Path("data/datasets")


def _same(left: Graph, right: Graph) -> bool:
    return isomorphic(_rdf11_equivalent_form(left), _rdf11_equivalent_form(right))


def _local_graph() -> tuple[Graph, dict, dict]:
    validated = _validated_candidates()
    catalogue = build_collections()
    books = {
        child["source_sha256"]: (group["grade"], child["volume"])
        for group in catalogue["collections"]
        for child in group["children"]
        if child["physical_dataset_present"] and not child["missing_pages"]
    }
    if len(books) != 8 or LEXICAL_URI not in validated or CATALOGUE_URI not in validated:
        raise ValueError("Incomplete primary validated physical book index")
    source_uris = {SOURCE_URI_PREFIX + sha for sha in books}
    if set(validated) != source_uris | {CATALOGUE_URI, LEXICAL_URI}:
        raise ValueError("Unexpected source/lexical candidate graph")
    datasets = {}
    for sha in books:
        path = DATASETS / ("ds-" + sha[:16]) / "dataset.json"
        if not path.is_file():
            raise ValueError("Missing physical source Dataset JSON")
        datasets[sha] = json.loads(path.read_text(encoding="utf-8"))
    graph, counts = build(
        datasets=datasets,
        sources={sha: validated[SOURCE_URI_PREFIX + sha] for sha in books},
        lexical=validated[LEXICAL_URI],
        books=books,
    )
    if (counts["vocabulary_occurrences"] != 2751
            or counts["wordlist_rows"] < 500
            or counts["sentence_pattern_excerpts"] != 709
            or counts["grammar_excerpts"] != 179
            or counts["exercise_excerpts"] != 338
            or counts["review_excerpts"] < 10
            or counts["instruction_excerpts"] < 966
            or counts["shacl_conforms"] is not True
            or not graph):
        raise ValueError("Evidence coverage unexpectedly changed; review source revisions")
    if (next(graph.triples((None, OWL.sameAs, None)), None) is not None
            or next(graph.triples((None, RDF.type, EX.WordSense)), None) is not None):
        raise PermissionError("Cannot publish unreviewed semantic identity")
    return graph, counts, validated


def _save_candidate(graph: Graph, output: Path) -> str:
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_suffix(output.suffix + ".pending")
    tmp.write_text(graph.serialize(format="turtle"), encoding="utf-8")
    proof = Graph().parse(tmp, format="turtle")
    if not _same(proof, graph):
        tmp.unlink(missing_ok=True)
        raise RuntimeError("Offline Turtle exact RDF roundtrip mismatch")
    os.replace(tmp, output)
    return file_sha256(output)


def publish(*, execute: bool = False,
            candidate: Path = CANDIDATE_RDF,
            report_path: Path = REPORT) -> dict:
    if BASE != PRIMARY_ENDPOINT or PRIMARY_DATASET != "AlphaminiEnglishAi":
        raise PermissionError("Only one existing Fuseki 3030 primary Dataset allowed")
    graph, stats, validated = _local_graph()
    sha = _save_candidate(graph, candidate)
    client = FusekiClient(endpoint=PRIMARY_ENDPOINT, dataset=PRIMARY_DATASET, timeout=185)
    if not client.ping():
        raise ConnectionError("Fuseki localhost:3030 unavailable")
    current = _counts(PRIMARY_DATASET)
    default_count = _default_count(PRIMARY_DATASET)
    if len(current) < 10 or any(uri not in current for uri in validated):
        raise RuntimeError("Primary source/lexical graphs not present")
    # Strong pre-publication guard: exact every SHA/lexical/catalogue graph.
    # This is much stronger than comparing graph triple counts.
    for uri, expected in sorted(validated.items()):
        if current[uri] != len(expected):
            raise RuntimeError("Source graph count unexpectedly changed: " + uri)
        verify_primary_exact_rdf_readback(client, uri, expected)
    previous = _get_rdf(PRIMARY_DATASET, GRAPH_URI) if GRAPH_URI in current else None
    identical = previous is not None and _same(_graph(previous), graph)
    plan = {
        "dataset": PRIMARY_DATASET, "endpoint": PRIMARY_ENDPOINT,
        "target_graph": GRAPH_URI, "candidate_triples": len(graph),
        "candidate_turtle": str(candidate), "candidate_sha256": sha,
        "validated_source_graphs": 8, "verified_primary_graphs": len(validated),
        "before_named_graphs": len(current),
        "before_named_triples": sum(current.values()),
        "before_default_triples": default_count,
        "source_evidence_counts": stats, "semantic_word_sense_approved": False,
        "ocr_ipa_and_meaning_reviewed": False, "human_gold_qa_approved": False,
        "production_modified": False,
        "status": ("ALREADY_EXACT_VERIFIED" if identical else
                   "READ_ONLY_READY_TO_PUBLISH"),
    }
    if not execute or identical:
        return plan

    require_production_publish_approval(client)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder = BACKUP_ROOT / ("source_lesson_knowledge_" + stamp)
    folder.mkdir(parents=True, exist_ok=False)
    manifest = folder / "manifest.json"
    plan["status"] = "FULL_BACKUP_PENDING"
    plan["backup_directory"] = str(folder)
    manifest.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

    # Full primary copy, including all historical graphs and default RDF,
    # before any new GSP PUT. The helper validates every compressed NT.
    snapshot = _backup(PRIMARY_DATASET, current, folder, default_count)
    plan["backup_graph_count"] = len(snapshot["graphs"])
    plan["backup_manifest"] = str(manifest)
    plan["snapshot"] = snapshot
    plan["status"] = "FULL_BACKUP_EXACT_VERIFIED"
    manifest.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    if (_counts(PRIMARY_DATASET) != current
            or _default_count(PRIMARY_DATASET) != default_count):
        raise RuntimeError("Concurrent Fuseki mutation during complete backup")
    if previous is not None and not _same(_graph(_get_rdf(PRIMARY_DATASET, GRAPH_URI)), _graph(previous)):
        raise RuntimeError("Concurrent target graph mutation")
    require_production_publish_approval(client)
    plan["status"] = "SINGLE_GRAPH_PUT_PENDING"
    manifest.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    client.upload_turtle(graph.serialize(format="turtle"), graph=GRAPH_URI, replace=True)
    verify_primary_exact_rdf_readback(client, GRAPH_URI, graph)
    after = _counts(PRIMARY_DATASET)
    if after.get(GRAPH_URI) != len(graph):
        raise RuntimeError("Published source-knowledge graph count mismatch")
    for uri, count in current.items():
        if uri != GRAPH_URI and after.get(uri) != count:
            raise RuntimeError("Unrelated primary graph changed: " + uri)
    if _default_count(PRIMARY_DATASET) != default_count:
        raise RuntimeError("Default RDF unexpectedly changed")
    if set(after) - set(current) != ({GRAPH_URI} if GRAPH_URI not in current else set()):
        raise RuntimeError("Unexpected new named graph in primary")
    plan.update({
        "status": "COMPLETE_EXACT_VERIFIED",
        "production_modified": True,
        "after_named_graphs": len(after),
        "after_named_triples": sum(after.values()),
        "after_default_triples": default_count,
    })
    manifest.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    return plan


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--candidate", type=Path, default=CANDIDATE_RDF)
    parser.add_argument("--report", type=Path, default=REPORT)
    args = parser.parse_args()
    outcome = publish(execute=args.execute, candidate=args.candidate,
                      report_path=args.report)
    if outcome["status"] != "COMPLETE_EXACT_VERIFIED":
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(outcome, ensure_ascii=False, indent=2) +
                               "\n", encoding="utf-8")
    print(json.dumps({
        k: outcome[k] for k in (
            "status", "target_graph", "candidate_triples", "candidate_sha256",
            "verified_primary_graphs", "before_named_graphs",
            "source_evidence_counts", "production_modified"
        )
    }, ensure_ascii=False))
    return 0 if outcome["status"] in (
        "COMPLETE_EXACT_VERIFIED", "ALREADY_EXACT_VERIFIED",
        "READ_ONLY_READY_TO_PUBLISH") else 2


if __name__ == "__main__":
    raise SystemExit(main())
