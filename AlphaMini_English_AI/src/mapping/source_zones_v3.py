"""Classify source-evidenced book-wide sections without inventing Units.

Facts are derived from actual Dataset blocks, never from file names, grades
or page number thresholds. Any ambiguity stays for human hierarchy review.
"""
from __future__ import annotations
from typing import Any
from src.structure.source_zone_guard_v3 import wordlist_zone_pages,book_map_pages


def unambiguous_unit_for_page(graph,provenance)->dict[int,str]:
    """Resolve Unit only when exactly ONE verified RDF Unit is on that page."""
    from rdflib import Namespace,RDF
    ex=Namespace("https://alphamini.edu.vn/ontology#")
    uri_to_page={str(uri):page for page,uri in provenance.page_uri_by_number.items()}
    owners={}
    for unit in set(graph.subjects(RDF.type,ex.Unit)):
        for page_uri in graph.objects(unit,ex.sourcePage):
            number=uri_to_page.get(str(page_uri))
            if number is not None:
                owners.setdefault(number,set()).add(str(unit))
    return {page:next(iter(units)) for page,units in owners.items() if len(units)==1}


def source_context_zones(dataset:dict[str,Any])->dict[str,set[int]]:
    blocks=[dict(b,page_number=int(page["page_number"]))
            for page in dataset["pages"] for b in page["blocks"]]
    book_maps=book_map_pages(blocks)
    wordlists=wordlist_zone_pages(blocks)
    starters=set()
    forewords=set()
    for page in dataset["pages"]:
        num=int(page["page_number"])
        if num in book_maps or num in wordlists:
            continue
        texts=[str(b.get("normalized_text") or "").strip().casefold()
               for b in page["blocks"]]
        if "starter" in texts:
            starters.add(num)
        if any("foreword" in t or "lời nói đầu" in t for t in texts[:5]):
            forewords.add(num)
    return {"book_map_pages":book_maps,
            "book_wordlist_pages":wordlists,
            "book_starter_pages":starters,
            "book_foreword_pages":forewords}
