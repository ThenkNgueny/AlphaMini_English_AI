"""Visually checked PDF spacing corrections as a read-only presentation overlay.

The user-approved original Dataset and RDF are NEVER mutated. Each entry
requires exact PDF SHA, grade/volume, page, block ID and original OCR content.
Only whitespace insertion/removal is allowed; no letter or punctuation edits.
Review status states machine/model visual comparison, NOT teacher Gold.
"""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
PATH=ROOT/"data/reviewed/ocr_inner_block_checked_v2.json"
ALLOWED_LEVEL="MODEL_VISUAL_PDF_COMPARISON_NOT_INDEPENDENT_HUMAN_GOLD"


@lru_cache(maxsize=1)
def _checked_index() -> dict[tuple[str,int,int,int,str],dict]:
    if not PATH.is_file():
        return {}
    try:
        data=json.loads(PATH.read_text("utf8"))
        if data.get("schema")!="alphamini-reviewed-ocr-inner-block-v2":
            return {}
        result={}
        for item in data.get("records",[]):
            if item.get("review_level")!=ALLOWED_LEVEL:
                continue
            key=(str(item["source_sha256"]),int(item["grade"]),
                 int(item["volume"]),int(item["pdf_page"]),
                 str(item["block_id"]))
            raw=str(item["raw_normalized_text"])
            fixed=str(item["corrected_display_text"])
            if (not raw or not fixed or raw==fixed
                    or "".join(raw.split()).casefold()
                       != "".join(fixed.split()).casefold()):
                continue
            if key in result:
                return {}  # ambiguous duplicate review must fail closed
            result[key]={"raw":raw,"fixed":fixed}
        return result
    except (ValueError,KeyError,TypeError,OSError):
        return {}


def checked_ocr_display(
    *, source_sha256:str,grade:int,volume:int,page:int,
    block_id:str,original:str,
) -> str | None:
    key=(source_sha256,int(grade),int(volume),int(page),block_id)
    row=_checked_index().get(key)
    if row is None or row["raw"]!=original:
        return None
    return row["fixed"]
