"""Incremental cross-grade lexical linking to all current SourceDataset RDFs.

Exact spelling links are automatic and provenance-verified. Shared Word Sense
claims remain UNKNOWN until approved POS + sense IDs exist. Never emits
owl:sameAs or writes Fuseki production.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from rdflib import Graph

from src.kb.incremental_v3 import file_sha256
from src.mapping.corpus_lexical_links_v3 import (
    build_lexical_links, authoritative_source_sha_inventory,
)
from src.ontology.shacl_validator import validate_graph


def _input_signature(datasets_root:Path,rdf_root:Path,shapes:Path) -> str:
    # Semantic mapping changes can alter RDF even if no Dataset changes.
    # Include semantic builder code in its cache identity.
    hashes=[file_sha256(shapes),
            file_sha256(Path("src/mapping/corpus_lexical_links_v3.py")),
            file_sha256(Path("src/mapping/refresh_lexical_v3.py"))]
    authoritative = authoritative_source_sha_inventory(datasets_root)
    for path in sorted(datasets_root.glob("ds-*/dataset.json")):
        data=json.loads(path.read_text(encoding="utf-8"))
        if authoritative is not None and data["source_sha256"] not in authoritative:
            continue
        hashes.append(path.parent.name+"="+file_sha256(path))
        # Physical source RDF paths use the full 64-character SHA.
        graph=rdf_root/data["source_sha256"]/"source.ttl"
        hashes.append(file_sha256(graph) if graph.exists() else "MISSING")
    return hashlib.sha256("\n".join(hashes).encode("utf-8")).hexdigest()


def refresh_lexical_graph(
    *,
    datasets_root:Path=Path("data/datasets"),
    rdf_root:Path=Path("data/rdf/v3/sources"),
    semantic_root:Path=Path("data/rdf/v3/semantic"),
    shapes:Path=Path("ontology/education_shapes.ttl"),
) -> dict:
    signature=_input_signature(datasets_root,rdf_root,shapes)
    graph_file=semantic_root/"lexical_forms.ttl"
    manifest_file=semantic_root/"state.json"
    queue_file=semantic_root/"review_queue.json"
    if graph_file.exists() and manifest_file.exists() and queue_file.exists():
        try:
            previous=json.loads(manifest_file.read_text(encoding="utf-8"))
            if previous.get("input_signature")==signature and previous.get("rdf_sha256")==file_sha256(graph_file):
                return {**previous,"cache_hit":True}
        except (OSError,ValueError):
            pass
    graph,report=build_lexical_links(datasets_root=datasets_root,rdf_root=rdf_root,shapes=shapes)
    shapes_graph=Graph().parse(shapes,format="turtle")
    check=validate_graph(graph,shapes_graph=shapes_graph)
    if not check.conforms:
        raise ValueError(f"Cross-grade lexical evidence SHACL FAILED: {check.violations_text[:1100]}")
    if _input_signature(datasets_root,rdf_root,shapes)!=signature:
        raise RuntimeError("Corpus changed while building semantic graph; retry later")
    semantic_root.mkdir(parents=True,exist_ok=True)
    pending_graph=semantic_root/"lexical_forms.ttl.pending"
    pending_graph.write_text(graph.serialize(format="turtle"),encoding="utf-8")
    verified=Graph().parse(pending_graph,format="turtle")
    if len(verified)!=len(graph):
        raise ValueError("Lexical RDF roundtrip mismatch")
    queue={
        "status":"REQUIRES_POS_AND_WORD_SENSE_ADJUDICATION",
        "cross_dataset_form_count":report["cross_dataset_shared_forms"],
        "candidates":report.pop("unresolved_candidates"),
        # Malformed OCR is quarantined from LexicalForm equality links.
        "quarantined_ocr_source_occurrences":report.pop(
            "unlinked_review_occurrences", []
        ),
    }
    pending_queue=semantic_root/"review_queue.json.pending"
    pending_queue.write_text(json.dumps(queue,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    state={
        "schema_version":"3.0",
        "status":"LEXICAL_FORMS_LINKED_WORD_SENSE_PENDING",
        "input_signature":signature,
        "rdf_sha256":file_sha256(pending_graph),
        "rdf_triples":len(graph),
        "graph_uri":"urn:alphamini:kb-v3:lexical-form-links",
        "shacl_conforms":True,
        "published_to_production":False,
        **report,
    }
    pending_state=semantic_root/"state.json.pending"
    pending_state.write_text(json.dumps(state,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    if _input_signature(datasets_root,rdf_root,shapes)!=signature:
        raise RuntimeError("Corpus changed before semantic graph commit; retry")
    os.replace(pending_graph,graph_file)
    os.replace(pending_queue,queue_file)
    os.replace(pending_state,manifest_file)
    return {**state,"cache_hit":False}
