"""Ontology domain — TBox + SHACL shapes loader/validator.

Live path (Phase 11+): ``src/kb/pipeline.py`` sinh RDF trực tiếp từ
canonical Dataset qua ``src/mapping/*`` và validate bằng
:func:`src.ontology.shacl_validator.validate_graph`.  Module này chỉ
cung cấp:

- loader.py          : load TBox + SHACL shapes từ ``ontology/*.ttl``
- shacl_validator.py : SHACL validate (pyshacl)

Các lớp mapper / rdf-generator / service của Phase 4 cũ (đọc
``data/nlp/<book_id>/*.jsonl``) đã bị gỡ vì không còn entry point nào gọi
tới và đã bị pipeline hiện hành thay thế.
"""
from __future__ import annotations

from src.ontology.loader import (
    DEFAULT_BASE,
    ONTOLOGY_NS,
    RESOURCE_NS,
    GRAPH_NS,
    OWL,
    RDF,
    RDFS,
    SH,
    SKOS,
    XSD,
    OntologyBundle,
    class_uri,
    load_bundle,
    load_ontology,
    load_prefixes,
    load_shapes,
    resource_uri,
)
from src.ontology.shacl_validator import ShaclReport, validate_graph

__all__ = [
    # loader
    "DEFAULT_BASE",
    "ONTOLOGY_NS",
    "RESOURCE_NS",
    "GRAPH_NS",
    "OWL",
    "RDF",
    "RDFS",
    "SH",
    "SKOS",
    "XSD",
    "OntologyBundle",
    "class_uri",
    "load_bundle",
    "load_ontology",
    "load_prefixes",
    "load_shapes",
    "resource_uri",
    # shacl
    "ShaclReport",
    "validate_graph",
]
