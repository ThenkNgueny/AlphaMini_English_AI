"""Recover strictly source-backed English example sentences from adjacent OCR blocks.

The original PDF/SourceBlocks remain immutable. A recovered sentence must
pass the existing classroom sentence gate, use only physically adjacent blocks
from one page/column of the *registered* source, and retain every block ID.
It never fills blanks, corrects arbitrary OCR words, or invents a sentence.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from .source_block_stitch_v1 import (
    _rect, _same_column_near, clean_ocr_presentation, joined_source_phrase,
)
from .source_sentence_fallback_v3 import verified_sentence_spans
from .source_sentence_quality_v3 import sentence_term_usage_score


@dataclass(frozen=True)
class SourceSentence:
    text: str
    page: int
    block_ids: tuple[str, ...]
    originals: tuple[str, ...]
    source_sha256: str
    grade: int
    volume: int
    unit_number: int | None
    method: str


def _joined_fragments_are_sound(parts: list[dict]) -> bool:
    """Refuse exercise-number jumps and omitted worksheet vocabulary."""
    if len(parts)<2:
        return False
    for i,part in enumerate(parts):
        raw=str(part.get("label") or "").strip()
        if re.search(r"(?:_{2,}|□|\.{3,})",raw):
            return False
        if i>0 and re.match(r"(?i)^(?:\d{1,2}|[a-d])[.)]\s*",raw):
            return False
    for prior,following in zip(parts,parts[1:]):
        a=str(prior["display"]).casefold().split()
        b=str(following["display"]).casefold().split()
        if (a and b and a[-1] in ("a","an","the","this","these","my",
                                        "his","her","their","your","some")
                and b[0] in ("at","in","on","of","for","from","to",
                             "with","about","by","but","and")):
            return False
    return True


def recover_page_sentences(
    blocks: list[dict], *, word: str, page: int,
    sha256: str, grade: int, volume: int, unit: int | None,
    max_sentences: int = 5,
) -> list[SourceSentence]:
    """Validate candidate sentence against original indexed OCR and geometry."""
    if not re.fullmatch(r"[A-Za-z][A-Za-z' -]{0,39}", word):
        return []
    matcher = re.compile(r"(?<![A-Za-z])" + re.escape(word) + r"(?![A-Za-z])", re.I)
    rows = []
    for block in blocks:
        original = str(block.get("normalized_text") or "")
        ident = str(block.get("block_id") or "")
        if (not ident or not original or len(original) > 700):
            continue
        rows.append({
            "page": str(page), "block": ident,
            "label": original, "display": clean_ocr_presentation(original),
            "_bbox": _rect(block.get("bbox") or
                           (block.get("layout") or {}).get("bbox")),
        })
    results = []
    seen = set()
    for row in rows:
        original = row["label"]
        for sentence in verified_sentence_spans(original, matcher):
            if sentence_term_usage_score(sentence, word) is None:
                continue
            key = sentence.casefold()
            if key in seen:
                continue
            seen.add(key)
            results.append(SourceSentence(
                sentence,page,(row["block"],),(original,),sha256,
                grade,volume,unit,"verbatim_sourceblock",
            ))
            if len(results) >= max_sentences:
                return results
        # SourceBlock may end in 'and', 'the', or a short preposition,
        # with the second half on the NEXT visual line of the SAME column.
        if row["_bbox"] is None:
            continue
        combined, pieces = joined_source_phrase(row, rows, max_blocks=3)
        # Some worksheet templates are OCR'd as "I am" + a later
        # "with my family." on the NEXT printed line while the rest of
        # the first line contains a BLANK + another sentence fragment.
        # If text continues HORIZONTALLY on the current line, we must NOT
        # jump vertically across that omitted text.
        bbox=row["_bbox"]
        horizontal_continuation=bool(bbox and any(
            other["block"]!=row["block"] and other["_bbox"] is not None
            and 0 <= other["_bbox"][0]-bbox[2] <= max(250,4*(bbox[3]-bbox[1]))
            and max(0,min(bbox[3],other["_bbox"][3])-
                    max(bbox[1],other["_bbox"][1]))
                >= 0.35*min(bbox[3]-bbox[1],
                             other["_bbox"][3]-other["_bbox"][1])
            for other in rows
        ))
        if (len(pieces) < 2 and not horizontal_continuation
                and len(row["display"])>=10
                and not row["display"].endswith((".", "?", "!", ";", ":"))):
            # A grammatical line break can follow a predicate as well as
            # a conjunction: "likes" + "playing football". Only join a
            # LOWER-case continuation on the nearest visual line of the
            # same printed column, never a new heading or another column.
            viable = [
                other for other in rows
                if other["block"] != row["block"]
                and _same_column_near(row, other)
                and re.match(r"^[a-z]", other["display"])
                and not re.search(r"_{2,}|□|\.{2,}", other["display"])
            ]
            viable.sort(key=lambda other: (
                other["_bbox"][1] - row["_bbox"][3],
                abs(other["_bbox"][0] - row["_bbox"][0]),
            ))
            if viable:
                nxt=viable[0]
                combined=clean_ocr_presentation(
                    row["display"] + " " + nxt["display"]
                )
                pieces=[row,nxt]
        if len(pieces) < 2 or not _joined_fragments_are_sound(pieces):
            continue
        for sentence in verified_sentence_spans(combined, matcher):
            if sentence_term_usage_score(sentence, word) is None:
                continue
            key = sentence.casefold()
            if key in seen:
                continue
            seen.add(key)
            results.append(SourceSentence(
                sentence,page,tuple(p["block"] for p in pieces),
                tuple(p["label"] for p in pieces),
                sha256,grade,volume,unit,"geometry_joined_sourceblocks",
            ))
            if len(results) >= max_sentences:
                return results
    return results


def recover_registered_sentences(
    *, reader, word: str, graphs: list[str] | None = None,
    grade: int | None = None, volume: int | None = None,
    units: list[int] | None = None, pages: list[int] | None = None,
    max_sentences: int = 5,
) -> list[SourceSentence]:
    """Search only allowed registered books; return original source IDs."""
    from src.ingestion.grade_collections import ALL_VOLUMES
    if not 1 <= max_sentences <= 20:
        return []
    permitted_graphs = set(graphs) if graphs is not None else None
    results: list[SourceSentence] = []
    seen: set[str] = set()
    for g, volumes in ALL_VOLUMES.items():
        if grade is not None and g != grade:
            continue
        for v in volumes:
            if volume is not None and v != volume:
                continue
            source = reader.registered_source(g, v)
            graph = "urn:alphamini:kb-v3:source:" + source.source_sha256
            if permitted_graphs is not None and graph not in permitted_graphs:
                continue
            dataset = reader._dataset(source)
            owner = reader._unit_pages(source)
            for page in dataset["pages"]:
                n = int(page["page_number"])
                if pages is not None and n not in pages:
                    continue
                unit = owner.get(n)
                if units is not None and unit not in units:
                    continue
                candidates = recover_page_sentences(
                    page.get("blocks",[]),word=word,page=n,
                    sha256=source.source_sha256,grade=g,volume=v,
                    unit=unit,max_sentences=max_sentences,
                )
                for candidate in candidates:
                    key = candidate.text.casefold()
                    if key in seen:
                        continue
                    seen.add(key)
                    results.append(candidate)
                    if len(results) >= max_sentences:
                        return results
    return results
