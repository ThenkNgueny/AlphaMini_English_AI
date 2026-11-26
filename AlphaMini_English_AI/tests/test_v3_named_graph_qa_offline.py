"""Offline SPARQL acceptance for independent v3 named graphs.

These tests exercise the saved candidate TriG with actual source pages; they
do NOT claim that this candidate has been published to a real Fuseki server.
"""
from pathlib import Path

import pytest
from rdflib import Dataset, URIRef, RDF
from rdflib.namespace import RDFS

ROOT=Path(__file__).resolve().parents[1]
TRIG=ROOT/"data/reports/corpus_partial_v3_candidate.trig"
NS="https://alphamini.edu.vn/ontology#"
GSEM="urn:alphamini:kb-v3:reviewed-semantic"


@pytest.fixture(scope="module")
def store():
    assert TRIG.is_file(), "Run offline v3 audit to generate the candidate TriG"
    ds=Dataset()
    ds.parse(TRIG,format="trig")
    return ds


def test_named_source_graphs_and_catalogue_are_independent(store):
    nonempty={str(g.identifier) for g in store.graphs() if len(g)}
    assert "urn:alphamini:kb-v3:grade-catalogue" in nonempty
    assert GSEM in nonempty
    assert any(x.startswith("urn:alphamini:kb-v3:source:") for x in nonempty)
    assert not any(str(s).startswith("urn:alphamini:kb-v3:source:")
                   for s in store.graph(URIRef(GSEM)).subjects())


def test_review4_owns_tasks_without_wrong_unit_inheritance(store):
    rows=list(store.query(f"""
        PREFIX ex: <{NS}>
        SELECT DISTINCT ?g ?review ?task WHERE {{
            GRAPH ?g {{
                ?review a ex:Review ; ex:partOfBook
                    <https://alphamini.edu.vn/resource/GS-G3-B2> ;
                    ex:hasReviewTask ?task .
                ?task a ex:ReviewTask ; ex:partOfReview ?review .
                FILTER NOT EXISTS {{ ?review ex:partOfUnit ?badUnit }}
                FILTER NOT EXISTS {{ ?task ex:partOfUnit ?badUnit }}
            }}
            FILTER(STRSTARTS(STR(?g), "urn:alphamini:kb-v3:source:"))
        }}
    """))
    assert len({r.review for r in rows})==1
    assert len({r.task for r in rows})>=5
    assert len({r.g for r in rows})==1


def test_reviewed_football_links_real_source_blocks_across_two_grades(store):
    rows=list(store.query(f"""
        PREFIX ex: <{NS}>
        SELECT DISTINCT ?g ?block ?label WHERE {{
          GRAPH <{GSEM}> {{
            ?sense a ex:WordSense ; ex:reviewedSenseId "football-sport" ;
                   ex:hasOccurrence ?occ .
            ?occ ex:sourceBlock ?block .
          }}
          GRAPH ?g {{
            ?block a ex:SourceBlock ; ex:labelEn ?label .
          }}
          FILTER (STRSTARTS(STR(?g), "urn:alphamini:kb-v3:source:"))
        }}
    """))
    assert len(rows)==2
    assert {str(r.label).casefold() for r in rows}=={"football"}
    assert len({r.g for r in rows})==2


def test_review_does_not_leak_into_grade_one_unit_query(store):
    # Grade 1 legitimately has its own Reviews. Check that Review nodes
    # in the Grade 3 volume 2 source graph never claim Grade 1 ownership.
    g3_sha = "8181c9225c20091dd681725f9da3779cf20ff2fa4d8e3793498b44d597973086"
    graph_uri = "urn:alphamini:kb-v3:source:" + g3_sha
    query=f"""
      PREFIX ex: <{NS}>
      SELECT ?review WHERE {{
        GRAPH <{graph_uri}> {{ ?review a ex:Review ;
            ex:partOfBook <https://alphamini.edu.vn/resource/GS-G1-B1> . }}
      }}
    """
    assert not list(store.query(query))
