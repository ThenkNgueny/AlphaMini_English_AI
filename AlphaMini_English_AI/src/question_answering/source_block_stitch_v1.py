"""Read-only, source-anchored OCR presentation repair for verified KB/RAG rows.

Never changes normalized_text, RDF, the active Dataset, or the E5 index.
Only lossless Unicode/spacing edits are automatic. Vertical line joining is
allowed when PDF bounding boxes prove same column/adjacent line and syntax
indicates that the first line was cut off. Every resulting span has the EXACT
SourceBlock records used, so it can be audited or rejected.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import json
import re
import unicodedata
from dataclasses import dataclass

_ALNUM = re.compile(r"[^a-z0-9]+", re.I)
_JOINT = frozenset("a an the and or of in for to with from about at by on as their its our your his her is are was were".split())
_HEAD = re.compile(r"(?i)^(reading|listening|speaking|writing|talking|types?|learning|vocabulary)\b")


def clean_ocr_presentation(value: str) -> str:
    """Minimal deterministic formatting: no lexical invention or translation."""
    value = unicodedata.normalize("NFC", str(value or "")).strip()
    value = re.sub(r"\s+", " ", value)
    value = re.sub(r"\s+([,.;:!?])", r"\1", value)
    value = re.sub(r"(?<=\w)([:;])(?=\w)", r"\1 ", value)
    value = re.sub(r"^[:;,.\s]+(?=[A-Za-z])", "", value)
    return value


def _compact(value: str) -> str:
    return _ALNUM.sub("", unicodedata.normalize("NFKD", value).casefold())


def _rect(value) -> tuple[float, float, float, float] | None:
    if not isinstance(value, (list, tuple)):
        return None
    try:
        if len(value) == 8:
            xs, ys = [float(value[i]) for i in (0, 2, 4, 6)], [
                float(value[i]) for i in (1, 3, 5, 7)
            ]
        elif len(value) == 4:
            xs, ys = [float(value[0]), float(value[2])], [
                float(value[1]), float(value[3])
            ]
        else:
            return None
        return min(xs), min(ys), max(xs), max(ys)
    except (TypeError, ValueError):
        return None


@lru_cache(maxsize=32)
def _page_blocks(sha: str, grade: int, volume: int, page: int) -> dict[str, dict]:
    from src.rag.kb_adapter import KBDataReader
    reader = KBDataReader()
    source = reader.registered_source(grade, volume)
    if source.source_sha256 != sha:
        return {}
    dataset = reader._dataset(source)
    for p in dataset.get("pages", ()):
        if p.get("page_number") == page:
            return {str(b["block_id"]): b for b in p.get("blocks", ())}
    return {}


def verified_display_rows(profile: dict, rows: list[dict]) -> list[dict]:
    """Bind to physical registered OCR; only format rows with exact identity."""
    graph = str(profile.get("source_graph") or "")
    sha = graph.removeprefix("urn:alphamini:kb-v3:source:")
    grade, volume = int(profile["grade"]), int(profile["volume"])
    result = []
    for row in rows:
        checked = dict(row)
        checked["display"] = clean_ocr_presentation(row.get("label", ""))
        checked["_bbox"] = None
        try:
            page = int(row["page"])
            book_row = _page_blocks(sha, grade, volume, page).get(row["block"])
            if (book_row is None
                    or str(book_row.get("normalized_text") or "") != str(row.get("label") or "")
                    or row.get("graph") != graph
                    or str(row.get("grade")) != str(grade)
                    or str(row.get("volume")) != str(volume)
                    or str(row.get("unit_number")) != str(profile["unit"])):
                result.append(checked)
                continue
            checked["_bbox"] = _rect(book_row.get("bbox"))
            from .ocr_visual_presentation_v2 import checked_ocr_display
            visual_fix=checked_ocr_display(
                source_sha256=sha,grade=grade,volume=volume,
                page=page,block_id=row["block"],
                original=row["label"],
            )
            if visual_fix:
                checked["display"]=clean_ocr_presentation(visual_fix)
                checked["display_provenance"]="pdf_image_compared_spacing_not_teacher_gold"
            # Prefer whitespace-only corrections already user-approved in
            # the active source record. No different words can be introduced.
            proposal = str(book_row.get("learning_text") or "").strip()
            provenance = book_row.get("learning_text_provenance") or {}
            if (proposal and provenance.get("user_approved") is True
                    and provenance.get("original") == row["label"]
                    and _compact(proposal) == _compact(row["label"])):
                checked["display"] = clean_ocr_presentation(proposal)
                checked["display_provenance"] = "user_approved_spacing_not_gold"
        except (KeyError, ValueError, TypeError, OSError):
            pass
        result.append(checked)
    return result


def _same_column_near(a: dict, b: dict) -> bool:
    x = a.get("_bbox"); y = b.get("_bbox")
    if x is None or y is None or a.get("page") != b.get("page"):
        return False
    ah = max(1.0, x[3] - x[1])
    bh = max(1.0, y[3] - y[1])
    gap = y[1] - x[3]
    overlap = max(0, min(x[2], y[2]) - max(x[0], y[0]))
    width = max(1.0, min(x[2] - x[0], y[2] - y[0]))
    return -0.38 * ah <= gap <= max(ah, bh) * 1.12 and overlap / width >= 0.50


def _needs_continuation(value: str) -> bool:
    cleaned = clean_ocr_presentation(value)
    if not cleaned or cleaned.endswith((".", "?", "!", ";", ":")):
        return False
    last = cleaned.casefold().split()[-1]
    return last in _JOINT or bool(re.search(r"[-–]$", cleaned))


def joined_source_phrase(first: dict, ordered_page_rows: list[dict], *,
                         max_blocks: int = 4) -> tuple[str, list[dict]]:
    """Join only same-column downstream rows; never borrow from another Unit.

    No completion is invented if no physically adjacent continuation exists.
    """
    prefix = clean_ocr_presentation(first.get("display") or first.get("label") or "")
    if not prefix:
        return "", [first]
    consumed = [first]
    for _ in range(max(0, max_blocks - 1)):
        if not _needs_continuation(prefix):
            break
        options = [
            row for row in ordered_page_rows
            if row.get("block") not in {x.get("block") for x in consumed}
            and _same_column_near(consumed[-1], row)
            and str(row.get("display") or row.get("label") or "").strip()
        ]
        if not options:
            break
        # Nearest vertically in the same printed column, not array order;
        # OCR reading order can alternate between facing panels.
        options.sort(key=lambda r: (
            r["_bbox"][1] - consumed[-1]["_bbox"][3],
            abs(r["_bbox"][0] - consumed[-1]["_bbox"][0])
        ))
        candidate = options[0]
        nxt = clean_ocr_presentation(candidate.get("display") or candidate.get("label") or "")
        if not nxt or re.match(r"^(Unit\s*\d*|Grammar|Pronunciation|Skills)\b", nxt, re.I):
            break
        prefix = clean_ocr_presentation(prefix.rstrip("- ") + (" " if not prefix.endswith("-") else "") + nxt)
        consumed.append(candidate)
    return prefix, consumed
