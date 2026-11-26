"""Lossless recovery of Unit-less source entities with physical provenance.

A starter exercise is NOT inside a Unit. Its own class requires Book/Page/
Block foreign keys and preserves every source occurrence independently.
Unproved cases are quarantined as UnplacedEntity and remain an acceptance
blocker. Never assert a guessed Unit/lesson parent or merge by stable_key.
"""
from __future__ import annotations

import hashlib

from rdflib import Graph,Literal,Namespace,RDF,RDFS,URIRef

EX=Namespace("https://alphamini.edu.vn/ontology#")
RES=Namespace("https://alphamini.edu.vn/resource/")


def preserve_unplaced_entities(
    dropped_details:list[dict], *,
    source_sha256:str,book_uri:str,provenance,
    source_zones:dict[str,set[int]],
)->tuple[Graph,dict]:
    g=Graph()
    kept=[]
    remaining=[]
    evidence=set()
    for record in dropped_details:
        block_id=str(record["block_id"])
        page=int(record["page_number"])
        block=provenance.block_uri_by_id.get(block_id)
        page_uri=provenance.page_uri_by_number.get(page)
        if not block or not page_uri:
            raise ValueError(f"Unplaced entity missing source block/page: {block_id}")
        if block_id in evidence:
            raise ValueError(f"Multiple dropped entities on same physical block: {block_id}")
        evidence.add(block_id)
        token=hashlib.sha256((source_sha256+"|"+block_id).encode("utf-8")).hexdigest()[:32]
        uri=RES["GS-UNPLACED-ENTITY-"+token]
        g.add((uri,EX.sourceBlock,URIRef(str(block))))
        g.add((uri,EX.sourcePage,URIRef(str(page_uri))))
        g.add((uri,EX.partOfBook,URIRef(book_uri)))
        g.add((uri,RDFS.label,Literal(str(record["label"]))))
        g.add((uri,EX.originalHeadingType,Literal(str(record["class_uri"]))))
        if page in source_zones.get("book_starter_pages",set()) and (
            str(record["class_uri"]).endswith("#Exercise")
        ):
            g.add((uri,RDF.type,EX.BookStarterExercise))
            kept.append(block_id)
        else:
            g.add((uri,RDF.type,EX.UnplacedEntity))
            remaining.append({"block_id":block_id,"page_number":page,
                              "label":record["label"],"reason":"NO_SOURCE_PARENT_PROVEN"})
    return g,{
        "source_entities_preserved":len(evidence),
        "book_starter_exercises":len(kept),
        "remaining_unplaced_entity_count":len(remaining),
        "unresolved_items":remaining,
    }
