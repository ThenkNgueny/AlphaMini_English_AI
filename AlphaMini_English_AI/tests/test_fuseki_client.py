"""Unittest cho src.kb.fuseki_client."""

from __future__ import annotations

import os
import unittest
import urllib.request

from src.kb.fuseki_client import FusekiClient, FusekiError

LIVE_FUSEKI = "http://localhost:3030"


@unittest.skipUnless(
    os.environ.get("FUSEKI_LIVE") == "1",
    "Set FUSEKI_LIVE=1 to enable live Fuseki HTTP tests",
)
class FusekiLiveTest(unittest.TestCase):
    def setUp(self):
        self.c = FusekiClient(dataset="AlphaminiEnglishAi")

    def test_ping(self):
        self.assertTrue(self.c.ping())

    def test_count_roundtrip(self):
        n0 = self.c.count_triples()
        # upload a tiny graph
        ttl = "@prefix ex: <urn:ex#> . ex:s ex:p ex:o ."
        self.c.upload_turtle(ttl, graph="urn:test:test_roundtrip")
        n1 = self.c.count_triples(graph="urn:test:test_roundtrip")
        self.assertEqual(n1, 1)
        # cleanup
        self.c.drop_named_graph("urn:test:test_roundtrip")
        n2 = self.c.count_triples()
        self.assertGreaterEqual(n0, n2 - 1)


class FakeFusekiHttp:
    """In-memory fake Fuseki HTTP endpoint để test routing."""

    def __init__(self):
        self.calls = []
        self.graphs = {}

    def urlopen(self, req, timeout=None):
        from urllib.request import Request
        url = req.full_url if isinstance(req, Request) else req
        method = req.get_method() if hasattr(req, "get_method") else "GET"
        body = req.data if hasattr(req, "data") else None
        headers = dict(req.header_items()) if hasattr(req, "header_items") else {}
        self.calls.append((method, url, body, headers))
        # Return dummy 200
        from io import BytesIO
        from urllib.error import HTTPError
        from http.client import HTTPResponse
        if url.endswith("/$/ping"):
            return DummyResp(200, b"OK")
        if "/upload" in url and method == "POST":
            if body:
                # parse turtle minimally: store bytes
                self.graphs.setdefault("g", []).append(body)
            return DummyResp(200, b"")
        if "/update" in url and method == "POST":
            return DummyResp(200, b"")
        if "/query" in url and method == "GET":
            return DummyResp(200, rb'{"head":{"vars":["n"]},"results":{"bindings":[{"n":{"type":"literal","datatype":"http://www.w3.org/2001/XMLSchema#integer","value":"42"}}]}}')
        return DummyResp(404, b"")


class DummyResp:
    def __init__(self, status, body):
        self.status = status
        self._body = body
    def read(self):
        return self._body
    def __enter__(self):
        return self
    def __exit__(self, *a):
        return False


class FusekiRoutingTest(unittest.TestCase):
    def test_ping_true(self):
        c = FusekiClient()
        c.endpoint = "http://fake"
        c._request = lambda url, method="GET", body=None, content_type=None, headers=None: (200, b"")
        self.assertTrue(c.ping())

    def test_ping_false(self):
        c = FusekiClient()
        c.endpoint = "http://fake"
        def boom(*a, **k): raise FusekiError("x")
        c._request = boom
        self.assertFalse(c.ping())

    def test_query_decodes_json(self):
        c = FusekiClient()
        c._request = lambda *a, **k: (200, b'{"results":{"bindings":[{"n":{"value":"42"}}]}}')
        out = c.query("SELECT * WHERE { ?s ?p ?o }")
        self.assertIn("results", out)
        self.assertEqual(out["results"]["bindings"][0]["n"]["value"], "42")

    def test_upload_turtle_returns_200(self):
        c = FusekiClient()
        c._request = lambda url, method="GET", body=None, content_type=None, headers=None: (200, b"")
        st = c.upload_turtle("@prefix ex: <urn:ex#> . ex:a ex:b ex:c .")
        self.assertEqual(st, 200)

    def test_count_parses_value(self):
        c = FusekiClient()
        c._request = lambda *a, **k: (200, b'{"results":{"bindings":[{"n":{"value":"7"}}]}}')
        self.assertEqual(c.count_triples(), 7)

    def test_endpoints_built_correctly(self):
        c = FusekiClient(endpoint="http://h:3030", dataset="ds")
        self.assertEqual(c.query_url, "http://h:3030/ds/query")
        self.assertEqual(c.update_url, "http://h:3030/ds/update")
        self.assertEqual(c.upload_url, "http://h:3030/ds/upload")


if __name__ == "__main__":
    unittest.main()
