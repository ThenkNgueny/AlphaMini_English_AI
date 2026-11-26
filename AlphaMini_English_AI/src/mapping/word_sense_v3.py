"""OWL v3 reviewed Word Sense mapping from actual, source-verified blocks.

Matching spelling alone is NEVER sufficient for sense identity. This module
does not guess POS/sense. It creates stable LexicalEntry / WordSense nodes
only when an explicitly reviewed annotation passes block provenance checks.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from rdflib import Graph, Literal, Namespace, RDF, RDFS, URIRef

from src.mapping.reviewed_dataset_linker import validate_reviewed_dataset
from src.mapping.incremental_senses import SenseOccurrence

EX = Namespace("https://alphamini.edu.vn/ontology#")
RES = Namespace("https://alphamini.edu.vn/resource/")


def _token(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:32]


def build_reviewed_word_sense_graph(
    sourced_reviews: list[tuple[str | Path, list[SenseOccurrence], dict]],
) -> Graph:
    """Write-only to an in-memory Graph, never Fuseki.

    Each tuple is (dataset_dir, annotations, actual SourceBlock URI map).
    Same reviewed lemma+POS+sense => shared WordSense; differing POS/sense
    => separate resources. Each source block remains its own occurrence.
    """
    graph = Graph()
    graph.bind("ex", EX)
    graph.bind("res", RES)
    known: dict[tuple[str, str], SenseOccurrence] = {}
    for folder, claims, provenance in sourced_reviews:
        valid = validate_reviewed_dataset(folder, claims, block_uri_by_id=provenance)
        for item in valid:
            key = item.key()
            old = known.get(key)
            if old is not None:
                if old != item:
                    raise ValueError(f"conflicting source block Word Sense annotation: {key}")
                continue
            known[key] = item
            label = item.label.strip().casefold()
            pos = item.pos.strip().upper()
            sense_id = item.sense_id.strip().casefold()
            lex = RES[f"GS-LEXICAL-{_token(label, pos)}"]
            sense = RES[f"GS-SENSE-{_token(label, pos, sense_id)}"]
            occurrence = RES[f"GS-OCC-{_token(item.dataset_id, item.block_id)}"]
            graph.add((lex, RDF.type, EX.LexicalEntry))
            graph.add((lex, RDFS.label, Literal(item.label.strip())))
            graph.add((lex, EX.hasWordSense, sense))
            graph.add((sense, RDF.type, EX.WordSense))
            graph.add((sense, EX.hasLexicalEntry, lex))
            graph.add((sense, EX.reviewedSenseId, Literal(item.sense_id)))
            graph.add((sense, EX.partOfSpeech, Literal(pos)))
            graph.add((sense, EX.hasOccurrence, occurrence))
            graph.add((occurrence, RDF.type, EX.WordOccurrence))
            graph.add((occurrence, EX.occurrenceOfSense, sense))
            graph.add((occurrence, EX.sourceBlock, URIRef(item.source_block_uri)))
            graph.add((occurrence, RDFS.label, Literal(item.label.strip())))
    return graph
