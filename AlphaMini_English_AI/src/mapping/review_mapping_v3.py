"""Opt-in OWL v3 mapping for standalone Reviews, independent of Unit context.

Consumes detected headings + real per-block provenance. Never guesses a
Unit, annotates a review as a Lesson, or changes the legacy v2 mapper.
"""
from __future__ import annotations

import hashlib
from collections.abc import Mapping

from rdflib import Graph, Literal, Namespace, RDF, RDFS, URIRef

from src.structure.heading_detector import detect_headings

EX = Namespace("https://alphamini.edu.vn/ontology#")
RES = Namespace("https://alphamini.edu.vn/resource/")


def build_review_graph(
    blocks: list[dict],
    *,
    source_sha256: str,
    book_uri: str,
    page_uri: str,
    block_uri_by_id: Mapping[str, object],
) -> Graph:
    """Emit REVIEW, ReviewTask for explicitly recognized activity/exercise text.

    Input page must belong to the declared SHA-256 source. The caller obtains
    Book and SourcePage URIs from the physical Dataset's verified metadata.
    """
    if len(source_sha256) != 64 or not all(ch in "0123456789abcdef" for ch in source_sha256.lower()):
        raise ValueError("invalid source sha")
    if not book_uri or not page_uri:
        raise ValueError("book/page provenance required")
    if len({int(b["page_number"]) for b in blocks}) != 1:
        raise ValueError("one source page per Review mapping call")
    page = int(blocks[0]["page_number"])
    events = detect_headings(blocks)
    reviews = [e for e in events if e.classification == "review"]
    graph = Graph()
    graph.bind("ex", EX)
    graph.bind("res", RES)
    for review_event in reviews:
        heading = str(review_event.block_id)
        if heading not in block_uri_by_id:
            raise ValueError(f"missing Review heading source block: {heading}")
        signature = hashlib.sha256((source_sha256 + "|" + heading).encode("utf-8")).hexdigest()[:24]
        review_uri = RES[f"GS-REVIEW-OCC-{signature}"]
        book = URIRef(book_uri)
        graph.add((review_uri, RDF.type, EX.Review))
        graph.add((review_uri, RDFS.label, Literal(review_event.canonical_label_en)))
        graph.add((review_uri, EX.partOfBook, book))
        graph.add((review_uri, EX.sourcePage, URIRef(page_uri)))
        graph.add((review_uri, EX.sourceBlock, URIRef(str(block_uri_by_id[heading]))))
        graph.add((book, EX.hasReview, review_uri))
        end = min(
            (e.reading_order for e in events
             if e.reading_order > review_event.reading_order
             and e.classification in ("review", "unit", "lesson")),
            default=10**9,
        )
        for block in blocks:
            order = int(block.get("reading_order") or 0)
            if not review_event.reading_order < order < end:
                continue
            if block.get("content_type") not in ("exercise", "instruction", "activity"):
                continue
            block_id = str(block.get("block_id") or "")
            if block_id not in block_uri_by_id:
                # A review activity without source provenance must not be published.
                continue
            # No inferred Unit or Lesson; ReviewTask is its own v3 type.
            token = hashlib.sha256((source_sha256 + "|" + block_id).encode("utf-8")).hexdigest()[:24]
            task = RES[f"GS-REVIEW-TASK-{token}"]
            graph.add((task, RDF.type, EX.ReviewTask))
            graph.add((task, EX.partOfReview, review_uri))
            graph.add((task, EX.sourceBlock, URIRef(str(block_uri_by_id[block_id]))))
            graph.add((task, EX.sourcePage, URIRef(page_uri)))
            graph.add((task, RDFS.label, Literal(str(block.get("normalized_text") or ""))))
            graph.add((review_uri, EX.hasReviewTask, task))
    return graph
