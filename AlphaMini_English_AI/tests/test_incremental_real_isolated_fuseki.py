"""Opt-in real source-to-source incremental semantic linking in disposable Fuseki.

Uses a reviewed cross-grade pair from existing Dataset JSON. Explicit
test-only POS/sense annotation is an acceptance fixture, not a production
inference rule. Each source page is built via the real pipeline and SHACL.
Never touches localhost:3030, production graphs, or Dataset state.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from rdflib.namespace import SKOS

from src.kb.fuseki_client import FusekiClient
from src.kb.pipeline import run_pipeline
from src.kb.staging_guard import require_isolated_staging
from src.kb.sync_state import KB_BUILD_VERSION, compute_dataset_fingerprint, compute_kb_version
from src.mapping.incremental_senses import (
    SenseOccurrence, compare_to_existing, build_reviewed_sense_graph,
)

ROOT = Path(__file__).resolve().parents[1]


def test_reviewed_real_cross_grade_incremental_link_and_sparql_readback():
    if os.getenv("TEST_FUSEKI_INCREMENTAL_APPROVED") != "1":
        pytest.skip("disposable incremental Fuseki approval is required")
    endpoint=os.getenv("TEST_FUSEKI_INCREMENTAL_ENDPOINT", "")
    dataset=os.getenv("TEST_FUSEKI_INCREMENTAL_DATASET", "")
    parsed=urlsplit(endpoint)
    assert parsed.hostname in ("127.0.0.1", "localhost", "::1")
    assert parsed.port not in (None, 3030)
    assert dataset.startswith("AlphaminiTest")
    client=FusekiClient(endpoint=endpoint, dataset=dataset)
    assert client.ping()
    graphs=client.query("SELECT DISTINCT ?g WHERE { GRAPH ?g { ?s ?p ?o } }")["results"]["bindings"]
    assert not graphs, "refuse to touch nonempty disposable test dataset"
    assert client.query("ASK { ?s ?p ?o }")["boolean"] is False

    labels=json.loads((ROOT/"tests/data/cross_grade_linking_labels.json").read_text(encoding="utf-8"))["pairs"]
    gold=next(x for x in labels if x["category"]=="same_word_same_sense")
    assert gold["label"]=="match"
    sources=[]
    for ds,block in (gold["left"],gold["right"]):
        data=json.loads((ROOT/"data/datasets"/ds/"dataset.json").read_text(encoding="utf-8"))
        page=next(p for p in data["pages"] if any(x["block_id"]==block for x in p["blocks"]))
        result=run_pipeline(page["blocks"],pdf_filename=data["source_filename"],
                            total_pages=data.get("total_pages"),dry_run=True,run_shacl=True)
        assert result["shacl_report"]["conforms"] is True
        assert block in result["provenance"].block_uri_by_id
        fp=compute_dataset_fingerprint({**data,"pages":[page]})
        version=compute_kb_version(fp)
        uri=f"urn:alphamini:test:staging:{ds}:{version}"
        sources.append((uri,result,ds,block))
    for i,(uri,result,ds,block) in enumerate(sources):
        if i==0:
            require_isolated_staging(
                endpoint=endpoint,dataset=dataset,
                production_endpoint="http://localhost:3030",
                production_dataset="AlphaminiEnglishAi",
                graph_uri=uri,existing_graphs=[],
                kb_version=uri.rsplit(":",2)[-2]+":"+uri.rsplit(":",1)[-1],
                rollback_ready=True,shacl_conforms=True,semantic_validated=True,
            )
        client.upload_turtle(result["graph"].serialize(format="turtle"),graph=uri,replace=True)
        assert client.count_triples(uri)==len(result["graph"])

    existing=sources[0]
    new=sources[1]
    def item(source):
        uri,res,ds,block=source
        # Reviewed sense annotation exists only in the test fixture.
        return SenseOccurrence(
            dataset_id=ds,block_id=block,label=gold["surface"],
            pos="NOUN",sense_id="football-sport",
            source_block_uri=str(res["provenance"].block_uri_by_id[block]),
        )
    result=compare_to_existing([item(existing)],[item(new)])
    assert len(result.matches)==1 and not result.unresolved and not result.rejected
    proposed=build_reviewed_sense_graph(result)
    assert len(list(proposed.triples((None,SKOS.exactMatch,None))))==1
    link_uri="urn:alphamini:test:staging:reviewed-incremental-links"
    client.upload_turtle(proposed.serialize(format="turtle"),graph=link_uri,replace=True)
    assert client.count_triples(link_uri)==len(proposed)
    client.upload_turtle(proposed.serialize(format="turtle"),graph=link_uri,replace=True)
    assert client.count_triples(link_uri)==len(proposed)

    query=f"""PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
PREFIX prov: <http://www.w3.org/ns/prov#>
SELECT ?oldBlock ?newBlock WHERE {{
  GRAPH <{link_uri}> {{
    ?new skos:exactMatch ?old .
    ?new prov:wasDerivedFrom ?newBlock .
    ?old prov:wasDerivedFrom ?oldBlock .
  }}
  GRAPH <{existing[0]}> {{ ?oldBlock ?p ?o }}
  GRAPH <{new[0]}> {{ ?newBlock ?p2 ?o2 }}
}} LIMIT 10"""
    response=client.query(query)["results"]["bindings"]
    assert response, "cross-graph verified source block join failed"
    assert any(existing[3] in row["oldBlock"]["value"] and new[3] in row["newBlock"]["value"]
               for row in response)
