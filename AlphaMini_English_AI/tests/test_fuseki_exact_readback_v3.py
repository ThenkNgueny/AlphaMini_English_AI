"""Isolated Fuseki read-back must reject semantically changed graphs with equal counts."""
from __future__ import annotations

from io import BytesIO
from types import SimpleNamespace

import pytest
from rdflib import Graph, Literal, URIRef
from scripts import sync_v3_isolated as stage


class Reply:
    def __init__(self,payload):
        self.body=BytesIO(payload)
    def __enter__(self):
        return self
    def __exit__(self,*args):
        self.body.close()
    def read(self):
        return self.body.read()


@pytest.fixture
def sample_graph():
    graph=Graph()
    graph.add((URIRef("urn:source:grade3"),URIRef("urn:source:label"),Literal("Unit 1")))
    graph.add((URIRef("urn:source:grade3"),URIRef("urn:source:page"),Literal(7)))
    return graph


def test_full_rdf_readback_accepts_identical_graph(sample_graph,monkeypatch):
    client=SimpleNamespace(
        endpoint="http://127.0.0.1:3030",dataset="AlphaminiTestV3",
        data_url="http://127.0.0.1:3030/AlphaminiTestV3/data",
    )
    seen=[]
    def fake_get(request,timeout):
        seen.append(request.full_url)
        return Reply(sample_graph.serialize(format="turtle").encode("utf-8"))
    monkeypatch.setattr(stage,"urlopen",fake_get)
    n=stage.verify_exact_rdf_readback(client,"urn:alphamini:kb-v3:source:abc",sample_graph)
    assert n==2
    assert seen[0].startswith("http://127.0.0.1:3030/AlphaminiTestV3/data?")


def test_equal_count_but_wrong_unit_name_must_fail(sample_graph,monkeypatch):
    client=SimpleNamespace(
        endpoint="http://127.0.0.1:3030",dataset="AlphaminiTestV3",
        data_url="http://127.0.0.1:3030/AlphaminiTestV3/data",
    )
    altered=Graph()
    for subject,predicate,obj in sample_graph:
        altered.add((subject,predicate,Literal("Unit 9") if str(obj)=="Unit 1" else obj))
    assert len(altered)==len(sample_graph)
    monkeypatch.setattr(stage,"urlopen",lambda *_args,**_kwargs:
                        Reply(altered.serialize(format="turtle").encode("utf-8")))
    with pytest.raises(RuntimeError,match="exact RDF read-back mismatch"):
        stage.verify_exact_rdf_readback(client,"urn:alphamini:kb-v3:source:abc",sample_graph)


def test_production_endpoint_rejected_before_any_get(sample_graph,monkeypatch):
    client=SimpleNamespace(
        endpoint="http://127.0.0.1:3030",dataset="AlphaminiEnglishAi",
        data_url="http://127.0.0.1:3030/AlphaminiEnglishAi/data",
    )
    monkeypatch.setattr(stage,"urlopen",lambda *_args,**_kwargs:
                        pytest.fail("network must not be touched"))
    with pytest.raises(PermissionError):
        stage.verify_exact_rdf_readback(client,"urn:prod",sample_graph)
