"""Upload one Global Success PDF -> existing physical Dataset -> verified primary KB.

The only project Fuseki target is localhost:3030/AlphaminiEnglishAi.
No staging Dataset is created, queried or updated by this upload path.
Publishing requires explicit operator approval and verified RDF/SHACL;
the user still must human-review Word Sense and semantic Gold QA.
"""
from __future__ import annotations

import json
from pathlib import Path

from src.ingestion.grade_collections import (
    build_collections, grade_volume, register_uploaded_source, sha256_file,
)
from src.kb.fuseki_client import FusekiClient
from src.kb.publication_guard import require_production_publish_approval


def is_global_success_source(filename: str | None) -> bool:
    from src.ingestion.grade_collections import _ascii
    normalized = _ascii(filename or "")
    return bool(grade_volume(filename or "") and
                "global" in normalized and "success" in normalized)


def is_new_grade_global_success(filename: str | None) -> bool:
    scope = grade_volume(filename or "")
    from src.ingestion.grade_collections import EXTENSION_VOLUMES
    return bool(scope and scope[0] in EXTENSION_VOLUMES)


def ingest_global_success_into_primary(
    *,
    original_filename: str,
    stored_pdf: str | Path,
    dataset_dir: str | Path,
    on_progress=None,
) -> dict:
    """Publish only this SHA's validated content through the single main KB.

    Re-uploads update the SAME SHA graph, after verified backups. A different
    source SHA in a currently occupied grade+volume is a hard conflict.
    """
    scope = grade_volume(original_filename)
    if not scope or not is_global_success_source(original_filename):
        raise ValueError("Not a named Global Success source")
    dataset_dir = Path(dataset_dir)
    file = dataset_dir / "dataset.json"
    if not file.is_file():
        raise FileNotFoundError("Cannot publish without physical Dataset JSON")
    content = json.loads(file.read_text(encoding="utf8"))
    sha = sha256_file(Path(stored_pdf))
    if (content.get("source_sha256") != sha or
            content.get("dataset_id") != dataset_dir.name or
            dataset_dir.name != "ds-" + sha[:16]):
        raise ValueError("PDF SHA and physical Dataset identity mismatch")

    from src.kb.incremental_v3 import build_source_rdf
    from src.mapping.refresh_lexical_v3 import refresh_lexical_graph
    from scripts.sync_v3_primary import sync_primary
    from scripts.sync_v3_isolated import SOURCE_URI_PREFIX

    # Fail closed BEFORE mutating the source registry or building RDF.
    require_production_publish_approval(
        FusekiClient(endpoint="http://127.0.0.1:3030",
                     dataset="AlphaminiEnglishAi")
    )
    from src.ingestion.grade_collections import EXTENSION_VOLUMES
    if scope[0] in EXTENSION_VOLUMES:
        entry = register_uploaded_source(original_filename, stored_pdf)
        if entry["dataset_id"] != dataset_dir.name or entry["sha256"] != sha:
            raise ValueError("Uploaded extension grade registry identity changed")
    else:
        # Baseline grades 1-5 are already registered in TaiLieu, not as
        # extra web copies. Refuse an alternate source file for the same slot.
        matches = [
            child
            for group in build_collections()["collections"]
            for child in group["children"]
            if (group["grade"], child["volume"]) == scope
        ]
        if len(matches) != 1 or matches[0]["source_sha256"] != sha:
            raise ValueError(
                "Existing Grade/Volume is bound to another source SHA; "
                "refused duplicate physical book registration."
            )
        entry = {"dataset_id": dataset_dir.name, "sha256": sha,
                 "grade_volume": list(scope)}

    if on_progress:
        on_progress("CATALOGUE", f"Global Success lớp {scope[0]} tập {scope[1]} — SHA {sha[:16]}")
    built = build_source_rdf(dataset_dir)
    if not built.get("shacl_conforms"):
        raise RuntimeError("Source RDF failed SHACL; main Fuseki publish refused")
    if on_progress:
        on_progress("RDF_SHACL", f"Source RDF SHACL PASS: {built['rdf_triples']} triples")
    lexical = refresh_lexical_graph()
    if on_progress:
        on_progress("LEXICAL", "Lexical index refreshed; Word Sense review remains pending")

    report = sync_primary(execute=True)
    graph_uri = SOURCE_URI_PREFIX + sha
    verified = graph_uri in report.get("verified_unchanged_graphs", []) or any(
        row.get("uri") == graph_uri and row.get("status") == "EXACT_VERIFIED"
        for row in report.get("results", [])
    )
    if not verified or report.get("status") != "COMPLETE_EXACT_VERIFIED":
        raise RuntimeError(
            "Global Success source is not verified in /AlphaminiEnglishAi: " + graph_uri
        )
    if on_progress:
        on_progress("PRIMARY_VERIFIED", graph_uri)
    return {
        "entry": entry, "rdf": built, "lexical": lexical,
        "graph_uri": graph_uri, "primary_sync": report,
        "published_to_primary": True, "semantic_gold_accepted": False,
    }
