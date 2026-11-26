"""Publish independently reviewed semantic RDF into the ONE primary Fuseki.

This command never reviews, invents labels, creates Datasets, or starts web.
Only TWO fixed reviewed graph URIs are eligible for publication. Before a
write, every source graph and the lexical graph is read back and compared
against the current SHA/SHACL-validated local RDF; reviewed notes are
verified by the existing identity/WordSense candidate validators. Approval,
complete compressed backups and exact RDF readback are mandatory.

Usage:
    .venv/Scripts/python.exe -m scripts.publish_reviewed_semantic_primary_v3
    $env:ALPHAMINI_PRODUCTION_PUBLISH_APPROVED='1'
    .venv/Scripts/python.exe -m scripts.publish_reviewed_semantic_primary_v3 --execute

An approved semantic RDF publication is NOT independent Gold QA acceptance.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from rdflib import Graph
from rdflib.compare import isomorphic
from rdflib.namespace import OWL

from scripts.migrate_v3_to_primary import BASE, BACKUP_ROOT, _counts, _get_rdf, _graph
from scripts.primary_v3_readonly import (
    PRIMARY_DATASET, PRIMARY_ENDPOINT, verify_primary_exact_rdf_readback,
)
from scripts.sync_v3_isolated import LEXICAL_URI, SOURCE_URI_PREFIX, _rdf11_equivalent_form
from src.kb.fuseki_client import FusekiClient
from src.kb.publication_guard import require_production_publish_approval
from src.kb.reviewed_identity_staging_v3 import (
    REVIEWED_IDENTITIES_URI, candidate_identity_resolution,
)
from src.kb.reviewed_staging_validation_v3 import (
    REVIEWED_URI, candidate_reviewed_graph,
)
from scripts.sync_v3_primary import _validated_candidates

SEMANTIC_ROOT = Path("data/rdf/v3/semantic")
DATASETS = Path("data/datasets")
ALLOWED = frozenset((REVIEWED_URI, REVIEWED_IDENTITIES_URI))


def _equal(left: Graph, right: Graph) -> bool:
    return isomorphic(_rdf11_equivalent_form(left), _rdf11_equivalent_form(right))


def reviewed_candidates() -> tuple[dict[str, Graph], dict]:
    """Return *only* fully reviewed evidence graphs; fail closed if pending."""
    needed = {
        "word_sense": (
            SEMANTIC_ROOT / "reviewed_senses.ttl",
            Path("data/reports/semantic_v3_acceptance.json"),
            Path("data/reports/v3_word_sense_review.csv"),
        ),
        "identity": (
            SEMANTIC_ROOT / "reviewed_identities.ttl",
            Path("data/reports/identity_v3_acceptance.json"),
            Path("data/reports/v3_identity_collision_review.csv"),
        ),
    }
    missing = [str(p) for files in needed.values() for p in files if not p.is_file()]
    if missing:
        return {}, {
            "status": "BLOCKED_UNREVIEWED",
            "missing_review_artifacts": missing,
            "ready": False,
        }

    # Include the source/lexical validation gate used by source publication.
    existing = _validated_candidates()
    sources = {uri: graph for uri, graph in existing.items()
               if uri.startswith(SOURCE_URI_PREFIX)}
    lexical = existing.get(LEXICAL_URI)
    if len(sources) != 8 or lexical is None or len(lexical) == 0:
        raise ValueError("Expected eight current SHA sources and a valid lexical graph")
    senses = candidate_reviewed_graph(
        semantic_root=SEMANTIC_ROOT,
        report_path=needed["word_sense"][1],
        reviews_path=needed["word_sense"][2],
        dataset_root=DATASETS, sources=sources, lexical=lexical,
    )
    identity = candidate_identity_resolution(
        source_graphs=sources,
        dataset_root=DATASETS,
        reviewed_ttl=needed["identity"][0],
        report_path=needed["identity"][1],
        review_csv=needed["identity"][2],
    )
    if senses is None or identity is None:
        return {}, {
            "status": "BLOCKED_REVIEW_INCOMPLETE_OR_STALE",
            "word_sense_valid": senses is not None,
            "identity_valid": identity is not None,
            "ready": False,
        }
    result = dict((uri, graph) for uri, graph in (senses, identity))
    if set(result) != ALLOWED or any(not graph for graph in result.values()):
        raise PermissionError("Only the fixed reviewed WordSense/Identity graphs allowed")
    for uri, graph in result.items():
        if list(graph.triples((None, OWL.sameAs, None))):
            raise ValueError(f"Unsafe owl:sameAs in {uri}")
    return result, {"status": "VALID_REVIEWED_LOCAL_RDF", "ready": True}


def publish(*, execute: bool = False) -> dict:
    if BASE != PRIMARY_ENDPOINT or PRIMARY_DATASET != "AlphaminiEnglishAi":
        raise PermissionError("Only read/write existing local primary Fuseki 3030")
    candidates, state = reviewed_candidates()
    plan = {
        "dataset": PRIMARY_DATASET, "endpoint": PRIMARY_ENDPOINT,
        "reviewed_graphs_ready": len(candidates),
        "candidate_status": state["status"], "execute": execute,
        "status": state["status"], "writes": False,
        "reviewed_source_is_not_gold_qa": True,
    }
    if not candidates:
        return {**plan, **state}
    client = FusekiClient(endpoint=BASE, dataset=PRIMARY_DATASET, timeout=185)
    if not client.ping():
        raise ConnectionError("Primary Fuseki :3030 is unavailable")

    # Prevent a well-validated local review from being published over a stale
    # or unrelated source/lexical graph in the actual primary Dataset.
    source_local = _validated_candidates()
    graph_counts = _counts(PRIMARY_DATASET)
    for uri, graph in source_local.items():
        if uri not in graph_counts:
            raise RuntimeError("Primary source/lexical catalogue missing: " + uri)
        verify_primary_exact_rdf_readback(client, uri, graph)

    changes: list[tuple[str, Graph]] = []
    previous: dict[str, bytes | None] = {}
    for uri, graph in sorted(candidates.items()):
        original = _get_rdf(PRIMARY_DATASET, uri) if uri in graph_counts else None
        previous[uri] = original
        if original is None or not _equal(_graph(original), graph):
            changes.append((uri, graph))
    plan["status"] = "READY_TO_PUBLISH" if changes else "ALREADY_EXACT_VERIFIED"
    plan["updates"] = [uri for uri, _ in changes]
    plan["source_graphs_verified"] = len(source_local)
    plan["reviewed_graphs_exact"] = len(candidates) - len(changes)
    if not execute or not changes:
        return plan

    require_production_publish_approval(client)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    folder = BACKUP_ROOT / ("reviewed_semantics_primary_" + stamp)
    folder.mkdir(parents=True, exist_ok=False)
    manifest_path = folder / "manifest.json"
    report = {**plan, "backup_directory": str(folder),
              "status": "BACKUP_PENDING", "snapshots": [], "results": []}
    manifest_path.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                             encoding="utf-8")
    for uri, _ in changes:
        prior = previous[uri]
        stem = hashlib.sha256(uri.encode("utf-8")).hexdigest()
        filename = stem + (".nt.gz" if prior is not None else ".new_graph")
        target = folder / filename
        if prior is not None:
            with gzip.open(target, "wb") as stream:
                stream.write(prior)
            with gzip.open(target, "rb") as stream:
                assert stream.read() == prior, "Rollback backup verification failed"
        else:
            target.write_text("ABSENT: new graph\n", encoding="utf-8")
        report["snapshots"].append({
            "uri": uri, "backup": str(target),
            "previous_sha256": hashlib.sha256(prior).hexdigest()
                if prior is not None else None,
            "previous_triples": graph_counts.get(uri, 0),
        })
    report["status"] = "BACKUPS_VERIFIED"
    manifest_path.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                             encoding="utf-8")
    if _counts(PRIMARY_DATASET) != graph_counts:
        raise RuntimeError("Concurrent primary KB mutation, publish refused")
    for uri, graph in changes:
        require_production_publish_approval(client)
        observed = _counts(PRIMARY_DATASET)
        if observed.get(uri, 0) != graph_counts.get(uri, 0):
            raise RuntimeError("Concurrent reviewed graph mutation " + uri)
        # Never replace source/legacy/catalogue/lexical or gold records.
        if uri not in ALLOWED:
            raise PermissionError("Unexpected reviewed target graph")
        status = client.upload_turtle(
            graph.serialize(format="turtle"), graph=uri, replace=True,
        )
        verify_primary_exact_rdf_readback(client, uri, graph)
        report["results"].append({
            "uri": uri, "triples": len(graph),
            "status": "EXACT_VERIFIED", "http_status": status,
        })
        manifest_path.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                 encoding="utf-8")
    after = _counts(PRIMARY_DATASET)
    for uri, count in graph_counts.items():
        if uri not in plan["updates"] and after.get(uri) != count:
            raise RuntimeError("Unrelated graph changed: " + uri)
    for uri, graph in changes:
        if after.get(uri) != len(graph):
            raise RuntimeError("Reviewed RDF count wrong after verified PUT: " + uri)
    report["status"] = "COMPLETE_EXACT_VERIFIED"
    report["writes"] = True
    report["acceptance_status"] = "NOT_ACCEPTED_UNTIL_INDEPENDENT_GOLD_QA"
    manifest_path.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                             encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--report",
                        default="data/reports/reviewed_semantics_primary_plan.json",
                        type=Path)
    args = parser.parse_args()
    result = publish(execute=args.execute)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    print(json.dumps({
        k: v for k, v in result.items() if k not in ("snapshots", "results")
    }, ensure_ascii=False))
    return 0 if result["status"] in (
        "COMPLETE_EXACT_VERIFIED", "ALREADY_EXACT_VERIFIED", "READY_TO_PUBLISH"
    ) else 2


if __name__ == "__main__":
    raise SystemExit(main())
