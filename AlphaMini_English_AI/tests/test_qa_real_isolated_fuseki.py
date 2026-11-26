"""Real QA on a disposable isolated Fuseki graph.

Read-only test of actual QAService -> SPARQL -> AnswerVerification.
Run only when TEST_FUSEKI_DISPOSABLE=1, TEST_FUSEKI_ENDPOINT points to a
different server from production, and an earlier isolated integration run
has published a source page. No graph mutations here.
"""
from __future__ import annotations

import os
from urllib.parse import urlsplit

import pytest

from src.kb.fuseki_client import FusekiClient
from src.question_answering.service import QAService


def _test_client():
    if os.getenv("TEST_FUSEKI_DISPOSABLE") != "1":
        pytest.skip("explicit disposable Fuseki required")
    endpoint = os.getenv("TEST_FUSEKI_ENDPOINT", "")
    dataset = os.getenv("TEST_FUSEKI_DATASET", "")
    parsed = urlsplit(endpoint)
    if parsed.scheme not in ("http", "https") or parsed.port in (None, 3030):
        pytest.fail("disposable endpoint must be explicit and cannot be production port")
    if not dataset.startswith("AlphaminiTest"):
        pytest.fail("disposable test dataset required")
    return FusekiClient(endpoint=endpoint, dataset=dataset)


def test_question_to_real_sparql_with_source_grounding():
    client = _test_client()
    bindings = client.query(
        "SELECT DISTINCT ?g WHERE { GRAPH ?g { ?s ?p ?o } }"
    )["results"]["bindings"]
    graphs = [row["g"]["value"] for row in bindings]
    staging = [g for g in graphs if g.startswith("urn:alphamini:test:staging:")]
    if not staging:
        pytest.skip("no isolated staging graph; run isolated Fuseki integration first")
    qa = QAService(fuseki_client=client, graphs=staging)
    result = qa.ask("What vocabulary is on page 65 in grade 1?")
    assert result.rows, "real query returned no evidence"
    labels = {
        (row.get("label") or row.get("labelEn") or row.get("vocab") or "").casefold()
        for row in result.rows
    }
    assert {"father", "foot", "football"} <= labels, labels
    assert result.verification.complete is True
    assert result.verification.faithful is True
    for word in ("father", "foot", "football"):
        assert word in result.answer_text.casefold()



def test_vietnamese_question_uses_real_disposable_graph():
    client = _test_client()
    bindings=client.query("SELECT DISTINCT ?g WHERE { GRAPH ?g { ?s ?p ?o } }")["results"]["bindings"]
    staging=[r["g"]["value"] for r in bindings if r["g"]["value"].startswith("urn:alphamini:test:staging:")]
    if not staging:
        pytest.skip("missing isolated staging graph")
    qa=QAService(fuseki_client=client, graphs=staging)
    result=qa.ask("Trang 65 lớp 1 có từ vựng gì?")
    labels={(r.get("label") or r.get("labelEn") or r.get("vocab") or "").casefold() for r in result.rows}
    assert {"father", "foot", "football"} <= labels
    assert result.verification.complete is True
    assert result.verification.faithful is True
