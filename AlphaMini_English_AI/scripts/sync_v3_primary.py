"""Source-validated incremental v3 publishing to the ONE main Fuseki Dataset.

Fixed localhost:3030/AlphaminiEnglishAi; NEVER creates a Dataset or a
new Fuseki process, and NEVER writes to AlphaminiTestV3 or port 3033.
Source graph names are immutable. Catalogue/lexical index updates require
an explicit production-publish flag and complete rollback backups.

The approval flag is scoped to the *running process*: the operator must
set ALPHAMINI_PRODUCTION_PUBLISH_APPROVED=1 before an approved upload.
No implicit background promotion and no change to NOT_ACCEPTED.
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
from src.kb.publication_guard import (
    PRODUCTION_DATASET, require_production_publish_approval,
)
from scripts.migrate_v3_to_primary import (
    BASE, BACKUP_ROOT, _counts, _get_rdf, _graph,
)
from scripts.sync_v3_isolated import (
    CATALOGUE_URI, LEXICAL_URI, SOURCE_URI_PREFIX,
    _candidate_catalogue, _candidate_source, _candidate_lexical,
    _rdf11_equivalent_form,
)

SHAPES = Path("ontology/education_shapes.ttl")
DATASETS = Path("data/datasets")
RDF = Path("data/rdf/v3/sources")
SEMANTIC = Path("data/rdf/v3/semantic")


def _validated_candidates() -> dict[str, Graph]:
    from src.kb.identity_collision_gate_v3 import validate_collision_ledger
    shape_hash = file_sha256(SHAPES)
    shapes = Graph().parse(SHAPES, format="turtle")
    catalogue = build_collections()
    ready = {}
    incomplete = []
    for grade in catalogue["collections"]:
        for child in grade["children"]:
            candidate = _candidate_source(
                child, datasets_root=DATASETS, rdf_root=RDF,
                shape_hash=shape_hash, shapes=shapes,
            )
            if candidate is None:
                incomplete.append(child["dataset_id"])
            else:
                uri, graph = candidate
                if len(graph) == 0:
                    raise RuntimeError("Refuse empty source graph")
                ready[uri] = graph
    if incomplete:
        raise RuntimeError(
            "Source RDF/SHACL or Dataset state incomplete: "
            + ", ".join(incomplete)
        )
    lexical = _candidate_lexical(
        datasets_root=DATASETS, rdf_root=RDF,
        semantic_root=SEMANTIC, shape_hash=shape_hash,
        shapes=shapes, already_present=set(ready),
    )
    if lexical is None:
        raise RuntimeError(
            "Lexical index not consistent with all current physical PDF "
            "sources. Refresh/validate local lexical forms first."
        )
    catalog_uri, catalog = _candidate_catalogue(catalogue, shapes)
    if len(catalog) == 0:
        raise RuntimeError("Refuse empty catalogue")
    ready[catalog_uri] = catalog
    ready[lexical[0]] = lexical[1]
    if catalog_uri != CATALOGUE_URI or lexical[0] != LEXICAL_URI:
        raise RuntimeError("Unexpected main graph identity")
    return ready


def sync_primary(*, execute: bool = False) -> dict:
    ready = _validated_candidates()
    current = _counts(PRODUCTION_DATASET)
    if not all(u.startswith(SOURCE_URI_PREFIX) or u in (CATALOGUE_URI, LEXICAL_URI)
               for u in ready):
        raise PermissionError("Only fixed SHA source and catalogue/lexical graph URIs allowed")
    expected_old = {
        name: int(triples) for name, triples in current.items()
    }
    to_write: list[tuple[str, Graph]] = []
    unchanged = []
    old_backups: dict[str, bytes | None] = {}
    for uri, expected in sorted(ready.items(), key=lambda item: (
        0 if item[0].startswith(SOURCE_URI_PREFIX) else
        1 if item[0] == CATALOGUE_URI else 2,
        item[0],
    )):
        observed_nt = _get_rdf(PRODUCTION_DATASET, uri) if uri in current else None
        old_backups[uri] = observed_nt
        if observed_nt is not None:
            observed = _graph(observed_nt)
            if isomorphic(_rdf11_equivalent_form(observed),
                          _rdf11_equivalent_form(expected)):
                unchanged.append(uri)
                continue
            # A repeat upload of the SAME physical PDF SHA can add OCR
            # pages, changing the canonical SourceBlock RDF. The graph URI
            # remains stable. Its content may only be refreshed with valid
            # source/SHACL state, a rollback backup, and explicit approval.
        to_write.append((uri, expected))

    plan = {
        "dataset": PRODUCTION_DATASET, "endpoint": BASE,
        "candidate_graphs": len(ready), "unchanged_graphs": len(unchanged),
        "verified_unchanged_graphs": sorted(unchanged),
        "updates": [uri for uri, _ in to_write],
        "new_graphs": [uri for uri, _ in to_write if uri not in current],
        "replacement_graphs": [uri for uri, _ in to_write if uri in current],
        "execute": execute, "review_status": "NOT_ACCEPTED",
    }
    if not execute:
        return plan
    client = FusekiClient(endpoint=BASE, dataset=PRODUCTION_DATASET, timeout=190)
    require_production_publish_approval(client)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup = BACKUP_ROOT / ("approved_primary_incremental_" + stamp)
    backup.mkdir(parents=True, exist_ok=False)
    manifest = backup / "manifest.json"
    report = dict(plan, backup_directory=str(backup), status="BACKUP_IN_PROGRESS")
    manifest.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    snapshots = []
    for uri, expected in to_write:
        before = old_backups[uri]
        filename = (hashlib.sha256(uri.encode("utf8")).hexdigest() +
                    (".nt.gz" if before is not None else ".new_graph"))
        if before is not None:
            with gzip.open(backup / filename, "wb") as stream:
                stream.write(before)
            with gzip.open(backup / filename, "rb") as stream:
                assert stream.read() == before, "Backup verify failed"
        else:
            (backup / filename).write_text("ABSENT: no graph existed\n", encoding="utf8")
        snapshots.append({
            "uri": uri, "file": filename, "was_present": before is not None,
            "previous_sha256_nt": hashlib.sha256(before).hexdigest() if before else None,
            "previous_triples": current.get(uri, 0),
            "new_triples": len(expected),
        })
    report["snapshots"] = snapshots
    if _counts(PRODUCTION_DATASET) != expected_old:
        raise RuntimeError("Concurrent main dataset change detected before write")
    report["status"] = "SNAPSHOTS_VERIFIED"
    manifest.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    report["results"] = []
    for uri, graph in to_write:
        # Approval and validated graph are rechecked for every write.
        require_production_publish_approval(client)
        if _counts(PRODUCTION_DATASET).get(uri, 0) != current.get(uri, 0):
            raise RuntimeError("Concurrent graph write detected: " + uri)
        if not graph or len(graph) == 0:
            raise RuntimeError("Refuse blank RDF source")
        status = client.upload_turtle(graph.serialize(format="turtle"), graph=uri, replace=True)
        actual = _graph(_get_rdf(PRODUCTION_DATASET, uri))
        if not isomorphic(_rdf11_equivalent_form(actual),
                          _rdf11_equivalent_form(graph)):
            raise RuntimeError(
                f"Primary RDF exact read-back mismatch after HTTP {status} for {uri}"
            )
        current[uri] = len(graph)
        report["results"].append({"uri": uri, "triples": len(graph), "status": "EXACT_VERIFIED"})
        manifest.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")

    after = _counts(PRODUCTION_DATASET)
    for uri, triples in expected_old.items():
        if uri in plan["updates"]:
            continue
        if after.get(uri) != triples:
            raise RuntimeError("Unrelated existing graph changed: " + uri)
    # Keep the legacy-v3 evidence bridge synchronized after each approved
    # source/catalogue/lexical refresh. The bridge only joins exact SHA and
    # SourceBlock/SourcePage identities; no Word Sense or owl:sameAs guessing.
    from scripts.publish_legacy_v3_bridge import publish_bridge
    lineage = publish_bridge(execute=True)
    if lineage.get("publish_status") not in (
        "COMPLETE_EXACT_VERIFIED", "ALREADY_EXACT_VERIFIED",
    ):
        raise RuntimeError("Source bridge did not pass exact read-back")
    report["source_lineage_bridge"] = {
        "graph": lineage["bridge_graph"],
        "status": lineage["publish_status"],
        "triples": lineage["bridge_triples"],
        "linked_legacy_graphs": len(lineage["linked_legacy_graphs"]),
    }
    after = _counts(PRODUCTION_DATASET)
    report["status"] = "COMPLETE_EXACT_VERIFIED"
    report["graph_count"] = len(after)
    report["named_triples"] = sum(after.values())
    manifest.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    return report
