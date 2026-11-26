"""One-time, provenance-preserving migration of v3 RDF into the ONLY primary KB.

Fixed local Fuseki port 3030. Does not create/delete datasets or alter any
existing primary named graph. Default is read-only preflight.

--execute requires ALPHAMINI_PRODUCTION_PUBLISH_APPROVED=1 (per invocation).
ALL named graphs of both datasets are backed up before the first write.
Every migrated graph must pass exact RDF-isomorphism readback. Idempotent.
This is an operational copy, NOT human semantic/Gold acceptance.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from rdflib import Graph
from rdflib.compare import isomorphic

from src.kb.publication_guard import (
    require_production_publish_approval, PRODUCTION_DATASET,
)
from src.kb.fuseki_client import FusekiClient

BASE = "http://127.0.0.1:3030"
SOURCE_DATASET = "AlphaminiTestV3"  # import source, NOT an application endpoint
TARGET_DATASET = PRODUCTION_DATASET  # exactly AlphaminiEnglishAi
CANDIDATES = frozenset({
    "urn:alphamini:kb-v3:grade-catalogue",
    "urn:alphamini:kb-v3:lexical-form-links",
})
SOURCE_GRAPH_RE = re.compile(r"urn:alphamini:kb-v3:source:[0-9a-f]{64}\Z")
BACKUP_ROOT = Path("data/backups")


def _query(dataset: str, text: str) -> dict:
    if dataset not in (SOURCE_DATASET, TARGET_DATASET):
        raise ValueError("Unexpected Fuseki dataset")
    url = f"{BASE}/{dataset}/query?" + urlencode({"query": text})
    req = Request(url, headers={"Accept": "application/sparql-results+json"})
    with urlopen(req, timeout=120) as response:
        return json.load(response)


def _counts(dataset: str) -> dict[str, int]:
    response = _query(dataset, """
        SELECT ?g (COUNT(*) AS ?n)
        WHERE { GRAPH ?g { ?s ?p ?o } }
        GROUP BY ?g ORDER BY ?g
    """)
    return {
        b["g"]["value"]: int(b["n"]["value"])
        for b in response["results"]["bindings"]
    }


def _default_count(dataset: str) -> int:
    response = _query(dataset, """
        SELECT (COUNT(*) AS ?n) WHERE { ?s ?p ?o }
    """)
    return int(response["results"]["bindings"][0]["n"]["value"])


def _get_rdf(dataset: str, graph: str | None = None) -> bytes:
    params = {"graph": graph} if graph is not None else {"default": ""}
    url = f"{BASE}/{dataset}/data?" + urlencode(params)
    req = Request(url, headers={"Accept": "application/n-triples"})
    with urlopen(req, timeout=180) as response:
        if not response.headers.get("Content-Type", "").startswith(
            "application/n-triples"
        ):
            raise ValueError("Fuseki returned non-NTriples backup content")
        return response.read()


def _graph(data: bytes) -> Graph:
    graph = Graph()
    if data.strip():
        graph.parse(data=data.decode("utf-8"), format="nt")
    return graph


def _backup(
    dataset: str, counts: dict[str, int], root: Path,
    default_count: int,
) -> dict:
    path = root / dataset
    path.mkdir(parents=True, exist_ok=False)
    entries = []
    for uri, count in sorted(counts.items()):
        raw = _get_rdf(dataset, uri)
        parsed = _graph(raw)
        if len(parsed) != count:
            raise RuntimeError(f"Backup source count changed: {uri}")
        filename = hashlib.sha256(uri.encode("utf8")).hexdigest() + ".nt.gz"
        output = path / filename
        with gzip.open(output, "wb", compresslevel=6) as stream:
            stream.write(raw)
        with gzip.open(output, "rb") as stream:
            if hashlib.sha256(stream.read()).digest() != hashlib.sha256(raw).digest():
                raise RuntimeError("Backup gzip read-back mismatch")
        entries.append({
            "uri": uri, "triples": count, "file": filename,
            "sha256_nt": hashlib.sha256(raw).hexdigest(),
            "bytes_nt": len(raw),
        })
        print(f"BACKUP {dataset} triples={count} {uri}", flush=True)
    if default_count:
        raw = _get_rdf(dataset, None)
        if len(_graph(raw)) != default_count:
            raise RuntimeError("Default graph backup count mismatch")
        with gzip.open(path / "_default.nt.gz", "wb") as out:
            out.write(raw)
        entries.append({
            "uri": None, "triples": default_count, "file": "_default.nt.gz",
            "sha256_nt": hashlib.sha256(raw).hexdigest(), "bytes_nt": len(raw),
        })
    return {"dataset": dataset, "default_triples": default_count, "graphs": entries}


def _source_allowed(graph: str, hashes: set[str]) -> bool:
    return graph in CANDIDATES or (
        bool(SOURCE_GRAPH_RE.fullmatch(graph))
        and graph.rsplit(":", 1)[-1] in hashes
    )


def _expected_sha() -> set[str]:
    # Only local physical PDF sources registered under Global Success.
    from src.ingestion.grade_collections import build_collections
    catalogue = build_collections()
    return {
        child["source_sha256"]
        for group in catalogue["collections"]
        for child in group["children"]
        if child["physical_dataset_present"] and not child["missing_pages"]
    }


def _put_new_graph(uri: str, rdf: bytes) -> None:
    # The only production update endpoint used; never POSTS or merges.
    url = f"{BASE}/{TARGET_DATASET}/data?" + urlencode({"graph": uri})
    req = Request(
        url, data=rdf, method="PUT",
        headers={"Content-Type": "application/n-triples"},
    )
    with urlopen(req, timeout=210) as response:
        if response.status not in (200, 201, 204):
            raise RuntimeError(f"GraphStore write failed: HTTP {response.status}")


def migrate(*, execute: bool = False, backup_root: Path = BACKUP_ROOT) -> dict:
    src = _counts(SOURCE_DATASET)
    dst = _counts(TARGET_DATASET)
    src_default = _default_count(SOURCE_DATASET)
    dst_default = _default_count(TARGET_DATASET)
    hashes = _expected_sha()
    untrusted = [g for g in src if not _source_allowed(g, hashes)]
    if untrusted:
        raise PermissionError("Unknown/unregistered graph(s) in source: " +
                              repr(untrusted))
    source_graphs = {g for g in src if SOURCE_GRAPH_RE.fullmatch(g)}
    expected_sources = {
        "urn:alphamini:kb-v3:source:" + sha for sha in hashes
    }
    if source_graphs != expected_sources or not CANDIDATES <= set(src):
        raise RuntimeError(
            "Source graph inventory does not match the 8 registered PDFs; "
            f"actual={len(source_graphs)}, expected={len(expected_sources)}"
        )
    if src_default:
        raise RuntimeError(
            "Unexpected triples in staging default graph; do not migrate implicitly"
        )
    if set(src) & set(dst):
        # Existing v3 source names are not overwritten. On resumed execution,
        # equality is verified from backed-up source RDF before skipping.
        print("EXISTING_V3_TARGET_GRAPHS", len(set(src) & set(dst)), flush=True)
    plan = {
        "source_dataset": SOURCE_DATASET, "target_dataset": TARGET_DATASET,
        "endpoint": BASE, "source_graphs": len(src),
        "source_triples": sum(src.values()),
        "target_previous_graphs": len(dst),
        "target_previous_triples": sum(dst.values()),
        "new_graphs": len(set(src) - set(dst)),
        "default_graph_source": src_default, "default_graph_target": dst_default,
        "review_status": "NOT_ACCEPTED",
        "writes": False,
    }
    if not execute:
        return plan

    # The user's migration authorization is scoped to this invocation.
    require_production_publish_approval(
        FusekiClient(endpoint=BASE, dataset=TARGET_DATASET)
    )
    now = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    root = backup_root / ("primary_v3_unify_" + now)
    root.mkdir(parents=True, exist_ok=False)
    report_path = root / "manifest.json"
    report = dict(plan, backup_directory=str(root), status="BACKUP_IN_PROGRESS")
    report_path.write_text(json.dumps(report, indent=2), encoding="utf8")

    # No mutating Fuseki operation occurs until ALL graph backup files exist.
    report["backups"] = [
        _backup(TARGET_DATASET, dst, root, dst_default),
        _backup(SOURCE_DATASET, src, root, src_default),
    ]
    if _counts(TARGET_DATASET) != dst or _counts(SOURCE_DATASET) != src:
        raise RuntimeError("Concurrent Fuseki graph update detected after backup")
    report["status"] = "BACKUP_VERIFIED"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf8")
    src_entries = {
        b["uri"]: b for b in report["backups"][1]["graphs"] if b["uri"]
    }

    # Source SHA graph names are immutable: never replace any old or new
    # named graph in the main Dataset, and abort on an existing conflict.
    report["results"] = []
    report["status"] = "MIGRATING"
    for uri in sorted(src, key=lambda g: (
        0 if SOURCE_GRAPH_RE.fullmatch(g) else
        1 if g == "urn:alphamini:kb-v3:grade-catalogue" else 2,
        g,
    )):
        entry = src_entries[uri]
        with gzip.open(root / SOURCE_DATASET / entry["file"], "rb") as stream:
            original = stream.read()
        if hashlib.sha256(original).hexdigest() != entry["sha256_nt"]:
            raise RuntimeError("Source backup no longer matches manifest")
        expected = _graph(original)
        if len(expected) != src[uri]:
            raise RuntimeError("Source graph backup RDF count mismatch")
        current = _counts(TARGET_DATASET)
        if uri in current:
            actual = _graph(_get_rdf(TARGET_DATASET, uri))
            if not isomorphic(expected, actual):
                raise RuntimeError(
                    f"Refuse to overwrite different existing graph: {uri}"
                )
            state = "ALREADY_IDENTICAL"
        else:
            _put_new_graph(uri, original)
            observed = _graph(_get_rdf(TARGET_DATASET, uri))
            if not isomorphic(expected, observed):
                raise RuntimeError(
                    f"Exact RDF mismatch after new graph PUT: {uri}"
                )
            state = "NEW_EXACT_VERIFIED"
        report["results"].append({
            "graph": uri, "triples": len(expected), "status": state,
        })
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                               encoding="utf8")
        print(f"VERIFY {state} triples={len(expected)} {uri}", flush=True)
    after = _counts(TARGET_DATASET)
    for graph, triples in dst.items():
        if after.get(graph) != triples:
            raise RuntimeError(f"Original primary named graph changed: {graph}")
    for graph, triples in src.items():
        if after.get(graph) != triples:
            raise RuntimeError(f"Missing or altered migrated graph: {graph}")
    if _counts(SOURCE_DATASET) != src:
        raise RuntimeError("Source staging unexpectedly changed")
    report["status"] = "COMPLETE_EXACT_VERIFIED"
    report["writes"] = True
    report["target_final_graphs"] = len(after)
    report["target_final_triples"] = sum(after.values())
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                           encoding="utf8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    print(json.dumps(migrate(execute=args.execute), ensure_ascii=False,
                     indent=2), flush=True)


if __name__ == "__main__":
    main()
