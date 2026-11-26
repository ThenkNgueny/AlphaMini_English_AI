"""The behaviour of the pipeline **before** PHASE 28, as a shim.

PHASE 28 changed six places of the pipeline.  To measure what the
changes are worth, the same corpus is run twice in one process: once
with this shim installed (the old behaviour) and once with the code as
it is on disk (the new behaviour).

The shim is a *measurement* helper — it is not imported by the
pipeline.  It reverses each change by hand:

1. ``heading_detector`` — the Wordlist / Glossary banner was a plain
   ``section``, so the vocabulary zone never opened;
2. ``layout_regions._band_tolerance`` — a block that did not overlap
   the row band still claimed the band, so every cell of a table joined
   the row above it;
3. ``layout_regions.assemble_units`` — the cells of a table were merged
   into one text;
4. ``content_taxonomy`` — the cells of a vocabulary table were not told
   apart, so the transcription and the gloss became vocabulary items of
   their own;
5. ``entity_extractor`` — a single-word headword that opens a sentence
   ("can", "do", "is") was dropped, and the attributes of the row were
   ignored;
6. ``triple_builder`` — the transcription was not published.

Usage::

    from p28_baseline_shim import install, uninstall
    install()
    ...
    uninstall()
"""
from __future__ import annotations

import re
from typing import Any

from src.ingestion import content_taxonomy as ct
from src.ingestion import layout_regions as lr
from src.mapping import entity_extractor as ee
from src.mapping import triple_builder as tb
from src.structure import heading_detector as hd

_ORIGINAL: dict[str, Any] = {}


# ---------------------------------------------------------------- heading
def install() -> None:
    """Install the pre-PHASE-28 behaviour."""
    if _ORIGINAL:
        return
    _ORIGINAL["detect_one"] = hd._detect_one
    _ORIGINAL["band_tolerance"] = lr._band_tolerance
    _ORIGINAL["table_cell_ids"] = lr._table_cell_ids
    _ORIGINAL["classify_block"] = ct.classify_block
    _ORIGINAL["extract_vocabulary"] = ee._extract_vocabulary
    _ORIGINAL["entity_triples"] = tb._entity_triples

    # 1. the banner is a plain section again
    original_detect_one = _ORIGINAL["detect_one"]

    def detect_one_old(block):
        events = original_detect_one(block)
        out = []
        for event in events:
            if event.classification in ("wordlist", "glossary"):
                suffix = event.canonical_key.split("-", 1)[-1]
                out.append(
                    event.__class__(
                        **{
                            **event.__dict__,
                            "classification": "section",
                            "canonical_key": f"sec-{suffix}",
                            "stable_key": f"GS-SEC-{suffix.upper()}",
                        }
                    )
                )
            else:
                out.append(event)
        return out

    hd._detect_one = detect_one_old

    # 2. the band tolerance claims every block
    def band_tolerance_old(rect, row_rects):
        top = max(r[1] for r in row_rects)
        bottom = min(r[3] for r in row_rects)
        if bottom > top:
            return bottom - top
        if (
            abs(rect[1] - top) <= lr.FLAT_BAND_TOLERANCE
            and abs(rect[3] - bottom) <= lr.FLAT_BAND_TOLERANCE
        ):
            return 1.0
        return 0.0

    lr._band_tolerance = band_tolerance_old

    # 3. the cells of a table are merged again
    lr._table_cell_ids = lambda blocks: set()

    # 4. the taxonomy knows nothing about the columns of a table
    original_classify = _ORIGINAL["classify_block"]

    def classify_old(*args, **kwargs):
        kwargs.pop("table_role", None)
        # The picture-label rule of PHASE 28 is off before PHASE 28.
        kwargs.pop("picture_label_field", None)
        kwargs.pop("relative_height", None)
        return original_classify(*args, **kwargs)

    ct.classify_block = classify_old

    # 5. the extractor drops single-word sentence starters and ignores
    #    the attributes of the row
    original_extract = _ORIGINAL["extract_vocabulary"]

    def extract_old(block, related_node_uri):
        stripped = dict(block)
        stripped.pop("table_attributes", None)
        text = (
            stripped.get("normalized_text")
            or stripped.get("raw_text")
            or stripped.get("text")
            or ""
        ).strip()
        if text and " " not in text:
            # The old rule rejected a single word that opens a sentence.
            if re.match(
                r"^\s*(i|we|you|he|she|it|they|this|that|these|those|my|your|"
                r"his|her|our|their|there|here|what|where|when|who|why|how|"
                r"do|does|did|is|are|am|was|were|can|could|will|would|"
                r"should|please)\b",
                text,
                re.IGNORECASE,
            ):
                return None
        return original_extract(stripped, related_node_uri)

    ee._extract_vocabulary = extract_old

    # 6. the transcription is not published
    original_entity_triples = _ORIGINAL["entity_triples"]

    def entity_triples_old(ent):
        graph = original_entity_triples(ent)
        from rdflib import Literal, URIRef

        graph.remove(
            (
                URIRef(ent.instance_uri),
                URIRef("https://alphamini.edu.vn/ontology#phonetic"),
                None,
            )
        )
        for triple in list(graph.triples(
            (
                URIRef(ent.instance_uri),
                URIRef("https://alphamini.edu.vn/ontology#phonetic"),
                None,
            )
        )):
            graph.remove(triple)
        return graph

    tb._entity_triples = entity_triples_old


def uninstall() -> None:
    """Restore the behaviour of the code on disk."""
    if not _ORIGINAL:
        return
    hd._detect_one = _ORIGINAL["detect_one"]
    lr._band_tolerance = _ORIGINAL["band_tolerance"]
    lr._table_cell_ids = _ORIGINAL["table_cell_ids"]
    ct.classify_block = _ORIGINAL["classify_block"]
    ee._extract_vocabulary = _ORIGINAL["extract_vocabulary"]
    tb._entity_triples = _ORIGINAL["entity_triples"]
    _ORIGINAL.clear()
