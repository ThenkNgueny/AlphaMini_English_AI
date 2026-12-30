"""Regression for current Global Success RDF and mapping named-graph retrieval."""
from src.web.mapping_query_safety_v1 import build_mapping_sparql
from src.kb.fuseki_client import FusekiClient
from fastapi import HTTPException
import pytest

@pytest.mark.parametrize('kind,klass', [
    ('book', '#Book>'), ('block', '#SourceBlock>'), ('page', '#SourcePage>')
])
def test_mapping_compiles_current_ontology_named_graph(kind,klass):
    sql=build_mapping_sparql(kind,'GS-G1-B1')
    assert klass in sql
    assert 'GRAPH ?g' in sql
    assert 'urn:alphamini:kb-v3:source:' in sql
    assert 'urn:alphamini:kb-v3:grade-catalogue' in sql
    assert 'SELECT ?s ?p ?o' in sql

@pytest.mark.parametrize('bad', ['<insert>', 'x} UNION {?s ?p ?o}', 'http://bad.test/a>'])
def test_mapping_blocks_unsafe_identifier(bad):
    with pytest.raises(HTTPException):
        build_mapping_sparql('book',bad)

def test_live_book_named_graph_is_retrievable():
    result=FusekiClient(timeout=20,max_attempts=1).query(build_mapping_sparql('book','GS-G1-B1'))
    rows=result['results']['bindings']
    assert rows
    assert {r['s']['value'] for r in rows}=={'https://alphamini.edu.vn/resource/GS-G1-B1'}
