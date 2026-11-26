"""Regression: the free-text search must find the *content*, not only
the entities.

Observed against the real production graph
(``urn:alphamini:kb:ds-0d20233d637d6d93:kb-v3:...``): the question
``search school bag`` answered "not found", while the graph contained

    urn:alphamini:source:...:block:...-p0067-b0006
        ex:labelEn "I have a school bag. It is brown. I have a pen. It is"

The search only looked at ``rdfs:label``, which the *entities* carry.
The learning material itself lives on the ``SourceBlock`` as
``ex:labelEn`` — 266 records against 11 entities.

The test asserts the SPARQL *shape* (it must look at both carriers) and
the behaviour against a fake client that answers the query the way Jena
does.
"""
from __future__ import annotations

from src.kb.query_engine import _search_in_graph, parse_and_query


class FakeFuseki:
    """A client that answers the search query from a fixed row set."""

    def __init__(self, rows: list[dict]) -> None:
        self.rows = rows
        self.last_query = ""

    def list_graphs(self) -> list[str]:
        return ["urn:alphamini:kb:ds-test:kb-v3:abc:20261024T000000Z"]

    def count_triples(self, graph: str | None = None) -> int:
        return 10

    def query(self, sparql: str) -> dict:
        self.last_query = sparql
        return {
            "results": {
                "bindings": [
                    {
                        "kind": {"type": "literal", "value": r["kind"]},
                        "label": {"type": "literal", "value": r["label"]},
                        "pageNumber": {"type": "literal", "value": r["pageNumber"]},
                    }
                    for r in self.rows
                ]
            }
        }


class TestSearchLooksAtTheContentToo:
    def test_the_query_reads_both_label_carriers(self) -> None:
        """The SPARQL must search ``rdfs:label`` *and* ``ex:labelEn``."""
        sparql, columns = _search_in_graph("urn:g", "school bag")

        assert "rdfs:label" in sparql, "the entity labels must still be searched"
        assert "ex:labelEn" in sparql, (
            "the SourceBlock content must be searched too — it holds "
            "the learning material"
        )
        assert "ex:SourceBlock" in sparql
        # The page must remain reachable so the answer can be traced.
        assert "ex:pageNumber" in sparql or "ex:partOfPage" in sparql
        assert "pageNumber" in columns

    def test_a_content_hit_is_reported_with_its_page(self) -> None:
        rows = [
            {
                "kind": "content",
                "label": "I have a school bag. It is brown.",
                "pageNumber": "67",
            }
        ]
        client = FakeFuseki(rows)
        result = parse_and_query("search school bag", fc=client)

        assert result.count == 1
        assert result.rows[0]["label"] == "I have a school bag. It is brown."
        assert result.rows[0]["pageNumber"] == "67"

    def test_the_search_is_still_scoped_to_one_graph(self) -> None:
        """The search must never leak into another dataset's graph."""
        client = FakeFuseki([])
        parse_and_query("search school bag", fc=client)

        graph_refs = [
            line.strip()
            for line in client.last_query.splitlines()
            if "GRAPH" in line
        ]
        assert graph_refs, "the query must be scoped to a named graph"
        for line in graph_refs:
            assert "urn:alphamini:kb:ds-test:" in line
            assert "urn:alphamini:tonghop" not in line
