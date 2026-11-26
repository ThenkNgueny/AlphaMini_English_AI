"""Source-scoped structural identity and reviewed zero-text PDF page integrity."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from rdflib import Graph, Literal, RDF
from rdflib.namespace import XSD
from src.kb.identity_keys_v3 import DatasetIntegrityError, add_source_key_triples, validate_source_dataset
from src.structure.heading_detector import detect_headings_with_context
from src.structure.class_router import route_headings_with_stats
from src.ontology.shacl_validator import validate_graph
from scripts.register_verified_nonlesson_v3 import _check_review

EX = "https://alphamini.edu.vn/ontology#"


def _source_route(folder: str):
    data=json.loads((Path("data/datasets")/folder/"dataset.json").read_text(encoding="utf-8"))
    blocks=[b for pg in data["pages"] for b in pg["blocks"]]
    headings,unit_context=detect_headings_with_context(blocks)
    nodes,stats=route_headings_with_stats(
        headings,unit_context=unit_context,
        pages=[p["page_number"] for p in data["pages"]],
        total_pages=data["total_pages"],source_sha256=data["source_sha256"],
    )
    return data,nodes,stats


def test_same_unit_number_in_different_textbooks_never_makes_same_resource():
    first, a_nodes, _=_source_route("ds-0d20233d637d6d93")
    second,b_nodes,_=_source_route("ds-2d8172cdcebfc559")
    a={n.instance_uri for n in a_nodes if n.classification=="unit" and n.stable_key=="GS-UNIT-1"}
    b={n.instance_uri for n in b_nodes if n.classification=="unit" and n.stable_key=="GS-UNIT-1"}
    assert len(a)==len(b)==1
    assert a.isdisjoint(b)
    assert first["source_sha256"] in next(iter(a))
    assert second["source_sha256"] in next(iter(b))


def test_all_pages_including_a_verified_nonlesson_page_are_complete_in_router():
    data,_,stats=_source_route("ds-0d20233d637d6d93")
    assert len(data["pages"])==data["total_pages"]==80
    assert any(p["page_number"]==3 and not p["blocks"] and p["verified_empty_page"]
               for p in data["pages"])
    assert not any(g["verdict"]=="partial_page_range"
                   for g in stats["parent_status"]["gaps"])


def test_verification_of_verified_nonlesson_source_pixel_fingerprint():
    spec=json.loads(Path("data/curation/verified_nonlesson_pages_v3.json").read_text(encoding="utf-8"))
    source, proof=_check_review(spec["entries"][0],source_root=Path("TaiLieu"))
    assert source.is_file()
    assert proof["pdf_page"]==3 and len(proof["render_sha256"])==64


def test_zero_text_pdf_page_must_have_valid_review_and_rdf_provenance():
    sha="a"*64
    proof={
        "kind":"VERIFIED_NONLESSON","source_sha256":sha,"pdf_page":1,
        "render_sha256":"b"*64,"inspection_method":"visual_inspection",
        "reviewer":"test_verified_reviewer",
    }
    dataset={
        "dataset_id":"ds-"+sha[:16],"source_sha256":sha,
        "source_filename":"Tieng-anh-3-Global-Success-Tap-1.pdf",
        "total_pages":1,"total_blocks":0,
        "pages":[{"page_number":1,"block_count":0,"blocks":[],"verified_empty_page":proof}],
    }
    keys=validate_source_dataset(dataset)
    assert keys.complete and not keys.seen_blocks
    prov=SimpleNamespace(page_uri_by_number={},block_uri_by_id={},pdf_label="TiengAnh3GS-T1")
    graph=Graph()
    add_source_key_triples(graph,dataset,prov)
    assert any(str(subject).endswith(":page:0001") for subject in graph.subjects(RDF.type,None))
    assert len(prov.page_uri_by_number)==1
    key_uri=next(iter(prov.page_uri_by_number.values()))
    from rdflib import URIRef
    assert (URIRef(key_uri),URIRef(EX+"sourcePageId"),Literal(f"{sha}:1")) in graph
    assert (URIRef(key_uri),URIRef(EX+"pageContentStatus"),Literal("VERIFIED_NONLESSON")) in graph
    shapes=Graph().parse("ontology/education_shapes.ttl",format="turtle")
    result=validate_graph(graph,shapes_graph=shapes)
    assert result.conforms,result.violations_text[:1500]

    invalid=copy.deepcopy(dataset)
    invalid["pages"][0].pop("verified_empty_page")
    with pytest.raises(DatasetIntegrityError,match="zero-content"):
        validate_source_dataset(invalid)
