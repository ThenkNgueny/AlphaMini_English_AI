"""Primary-only read-only QA utilities after deletion of the QA staging Dataset.

These guards apply to all live Gold/smoke/sweep/regression QA tools. They
CANNOT create a Dataset or execute any RDF write.
"""
from __future__ import annotations

from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from rdflib import Graph
from rdflib.compare import isomorphic

from scripts.sync_v3_isolated import SOURCE_URI_PREFIX, _rdf11_equivalent_form

PRIMARY_DATASET = "AlphaminiEnglishAi"
PRIMARY_ENDPOINT = "http://127.0.0.1:3030"


def require_primary_read_only(endpoint: str, dataset: str) -> None:
    parsed = urlsplit(endpoint)
    if (
        parsed.scheme != "http"
        or parsed.hostname not in ("127.0.0.1", "localhost")
        or parsed.port != 3030
        or parsed.path not in ("", "/")
        or parsed.query or parsed.fragment
        or dataset != PRIMARY_DATASET
    ):
        raise PermissionError(
            "QA and smoke tests must READ ONLY existing "
            "localhost:3030 /AlphaminiEnglishAi."
        )


def verify_primary_exact_rdf_readback(
    client, graph_uri: str, expected: Graph
) -> int:
    require_primary_read_only(client.endpoint, client.dataset)
    url = client.data_url + "?" + urlencode({"graph": graph_uri})
    req = Request(url, method="GET", headers={"Accept": "text/turtle"})
    with urlopen(req, timeout=180) as response:
        actual = Graph().parse(
            data=response.read().decode("utf8"), format="turtle"
        )
    if len(actual) != len(expected) or not isomorphic(
        _rdf11_equivalent_form(actual), _rdf11_equivalent_form(expected)
    ):
        raise RuntimeError(
            f"Primary graph exact RDF mismatch at {graph_uri}: "
            f"actual={len(actual)}, expected={len(expected)}"
        )
    return len(actual)
