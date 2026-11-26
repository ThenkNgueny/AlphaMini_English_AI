"""Opt-in real RDF → dedicated Fuseki → SPARQL test. NEVER target local production.

Set TEST_FUSEKI_DISPOSABLE=1, TEST_FUSEKI_WRITE_APPROVED=1,
TEST_FUSEKI_ENDPOINT (different server), TEST_FUSEKI_DATASET=AlphaminiTest...,
TEST_FUSEKI_ROLLBACK_READY=1. The write flag is explicit approval to PUT
only the fresh test graph; it does not authorize production/staging writes.
The dedicated test dataset must be empty. Test graph is retained; no DROP or
promotion occurs. The disposable server is the operator's rollback boundary.
"""
import json
import os
from pathlib import Path

import pytest
from rdflib import URIRef
from rdflib.namespace import RDF

from src.kb.fuseki_client import FusekiClient
from src.kb.pipeline import run_pipeline
from src.kb.staging_guard import require_isolated_staging
from src.kb.sync_state import KB_BUILD_VERSION, compute_dataset_fingerprint, compute_kb_version
from src.ontology.loader import ONTOLOGY_NS

ROOT = Path(__file__).resolve().parents[1]


def _source_page():
    data = json.loads(next((ROOT / "data/datasets").glob("ds-16*/dataset.json")).read_text(encoding="utf-8"))
    page = next(p for p in data["pages"] if p["page_number"] == 65)
    return data, page


def test_fingerprint_tracks_dataset_update_and_version_offline():
    data, page = _source_page()
    original = {**data, "pages": [page]}
    changed_block = {**page["blocks"][0], "text": "changed for fingerprint test"}
    changed_page = {**page, "blocks": [changed_block, *page["blocks"][1:]]}
    changed = {**data, "pages": [changed_page]}
    first = compute_kb_version(compute_dataset_fingerprint(original))
    second = compute_kb_version(compute_dataset_fingerprint(changed))
    assert first.startswith(f"{KB_BUILD_VERSION}:") and second.startswith(f"{KB_BUILD_VERSION}:")
    assert first != second
    assert compute_kb_version(compute_dataset_fingerprint(original)) == first


def test_real_canonical_dataset_nlp_linking_rdf_shacl_offline():
    data, page = _source_page()
    canonical = json.loads(next((ROOT / "data/canonical").glob("s-16*/canonical.json")).read_text(encoding="utf-8"))
    source_page = next(p for p in canonical["pages"] if p["page_number"] == 65)
    assert {b["block_id"] for b in page["blocks"]} == {b["block_id"] for b in source_page["blocks"]}
    result = run_pipeline(page["blocks"], pdf_filename=data["source_filename"],
                          total_pages=data.get("total_pages"), dry_run=True, run_shacl=True)
    assert len(result["nodes"]) > 0 and len(result["entities"]) > 0
    assert any(result["graph"].triples((None, RDF.type, URIRef(ONTOLOGY_NS + "VocabularyItem"))))
    assert result["shacl_report"]["conforms"] is True
    assert result["shacl_report"]["violation_count"] == 0


def test_real_isolated_fuseki_readback_and_idempotent_replace():
    if (os.getenv("TEST_FUSEKI_DISPOSABLE") != "1"
            or os.getenv("TEST_FUSEKI_WRITE_APPROVED") != "1"):
        pytest.skip("requires disposable isolated Fuseki and explicit write approval")
    endpoint = os.environ["TEST_FUSEKI_ENDPOINT"]
    dataset = os.environ["TEST_FUSEKI_DATASET"]
    if os.getenv("TEST_FUSEKI_ROLLBACK_READY") != "1":
        pytest.fail("rollback of disposable test server not confirmed")
    # Fail closed before any request, even GET, if the operator gave production.
    common = dict(endpoint=endpoint, dataset=dataset,
                  production_endpoint="http://localhost:3030",
                  production_dataset="AlphaminiEnglishAi",
                  graph_uri="urn:alphamini:test:staging:integration",
                  existing_graphs=[], kb_version=f"{KB_BUILD_VERSION}:" + "0" * 16,
                  rollback_ready=True, shacl_conforms=True, semantic_validated=True)
    require_isolated_staging(**common)
    client = FusekiClient(endpoint=endpoint, dataset=dataset)
    assert client.ping(), "isolated Fuseki unavailable"
    # Strict inventory query: FusekiClient.list_graphs() swallows errors.
    inventory = client.query("SELECT DISTINCT ?g WHERE { GRAPH ?g { ?s ?p ?o } }")
    graphs = [r["g"]["value"] for r in inventory["results"]["bindings"]]
    default = client.query("ASK { ?s ?p ?o }")
    assert default["boolean"] is False, "test default graph must be empty"
    data = json.loads(next((ROOT / "data/datasets").glob("ds-16*/dataset.json")).read_text(encoding="utf-8"))
    # Existing source page only. No Dataset writes and no OCR.
    page = next(p for p in data["pages"] if p["page_number"] == 65)
    sample = {**data, "pages": [page]}
    fp = compute_dataset_fingerprint(sample)
    kb_version = compute_kb_version(fp)
    changed = {**sample, "pages": [{**page, "blocks": page["blocks"][:-1]}]}
    assert compute_kb_version(compute_dataset_fingerprint(changed)) != kb_version
    result = run_pipeline(page["blocks"], pdf_filename=data["source_filename"],
                          total_pages=data.get("total_pages"), dry_run=True, run_shacl=True)
    graph = result["graph"]
    assert len(graph) > 0
    assert result["shacl_report"]["conforms"] is True
    # A real ontology-grounded semantic check, separate from SHACL.
    assert any(graph.triples((None, RDF.type, URIRef(ONTOLOGY_NS + "VocabularyItem"))))
    uri = f"urn:alphamini:test:staging:{data['dataset_id']}:{kb_version}"
    require_isolated_staging(**(common | dict(graph_uri=uri, existing_graphs=graphs,
                                              kb_version=kb_version)))
    turtle = graph.serialize(format="turtle")
    client.upload_turtle(turtle, graph=uri, replace=True)
    assert client.count_triples(uri) == len(graph)
    # Repeat PUT checks duplicate prevention; verify actual SPARQL result.
    client.upload_turtle(turtle, graph=uri, replace=True)
    assert client.count_triples(uri) == len(graph)
    example = next(graph.triples((None, RDF.type, URIRef(ONTOLOGY_NS + "VocabularyItem"))))[0]
    ask = client.query(f"ASK {{ GRAPH <{uri}> {{ <{example}> a <{ONTOLOGY_NS}VocabularyItem> }} }}")
    assert ask["boolean"] is True
