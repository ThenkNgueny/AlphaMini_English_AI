"""The approved semantic publisher must never turn pending annotations into RDF."""
from __future__ import annotations

import pytest
from rdflib import Graph, Literal, URIRef

from scripts import publish_reviewed_semantic_primary_v3 as publisher
from src.kb.publication_guard import ProductionPublishBlocked
from src.kb.reviewed_identity_staging_v3 import REVIEWED_IDENTITIES_URI
from src.kb.reviewed_staging_validation_v3 import REVIEWED_URI


def graph(token: str) -> Graph:
    g = Graph()
    g.add((URIRef("urn:review:" + token), URIRef("urn:review:p"), Literal(token)))
    return g


def test_pending_reviews_block_without_a_fuseki_client(monkeypatch, tmp_path):
    monkeypatch.setattr(publisher, "SEMANTIC_ROOT", tmp_path)
    monkeypatch.setattr(publisher, "FusekiClient", lambda **kwargs:
                        pytest.fail("No connection allowed when reviews missing"))
    planned = publisher.publish(execute=True)
    assert planned["status"] == "BLOCKED_UNREVIEWED"
    assert planned["writes"] is False
    assert planned["ready"] is False
    assert planned["missing_review_artifacts"]


def _mock_complete(monkeypatch):
    old = {
        REVIEWED_URI: graph("word-sense"),
        REVIEWED_IDENTITIES_URI: graph("identity"),
    }
    sha = "a" * 64
    source = "urn:alphamini:kb-v3:source:" + sha
    baseline = {source: graph("source")}
    monkeypatch.setattr(publisher, "reviewed_candidates",
                        lambda: (old, {"status": "VALID_REVIEWED_LOCAL_RDF",
                                        "ready": True}))
    monkeypatch.setattr(publisher, "_validated_candidates", lambda: baseline)
    monkeypatch.setattr(publisher, "_counts",
                        lambda ds: {source: 1})
    verified = []
    monkeypatch.setattr(publisher, "verify_primary_exact_rdf_readback",
                        lambda client, uri, rdf: verified.append(uri))

    class FakePrimary:
        def __init__(self, *, endpoint, dataset, timeout):
            assert endpoint == "http://127.0.0.1:3030"
            assert dataset == "AlphaminiEnglishAi"
            self.endpoint, self.dataset = endpoint, dataset

        def ping(self):
            return True

        def upload_turtle(self, *args, **kwargs):
            pytest.fail("No PUT is permitted in this test")
    monkeypatch.setattr(publisher, "FusekiClient", FakePrimary)
    return verified, source


def test_dryrun_never_writes_even_when_all_reviewed(monkeypatch):
    verified, source = _mock_complete(monkeypatch)
    report = publisher.publish(execute=False)
    assert report["status"] == "READY_TO_PUBLISH"
    assert report["writes"] is False
    assert set(report["updates"]) == {REVIEWED_URI, REVIEWED_IDENTITIES_URI}
    assert verified == [source]
    assert report["source_graphs_verified"] == 1


def test_execute_requires_explicit_approval_before_backup_or_put(monkeypatch, tmp_path):
    _mock_complete(monkeypatch)
    monkeypatch.delenv("ALPHAMINI_PRODUCTION_PUBLISH_APPROVED", raising=False)
    monkeypatch.setattr(publisher, "BACKUP_ROOT", tmp_path)
    with pytest.raises(ProductionPublishBlocked):
        publisher.publish(execute=True)
    assert list(tmp_path.iterdir()) == []


def test_only_expected_reviewed_uris_allowed(monkeypatch):
    from rdflib.namespace import OWL
    monkeypatch.setattr(publisher, "_validated_candidates", lambda: {})
    assert publisher.ALLOWED == {REVIEWED_IDENTITIES_URI, REVIEWED_URI}
    assert publisher._equal(graph("same"), graph("same"))
    assert not publisher._equal(graph("left"), graph("right"))
    unsafe = graph("sense")
    unsafe.add((URIRef("urn:a"), OWL.sameAs, URIRef("urn:b")))
    assert (None, OWL.sameAs, None) in unsafe
