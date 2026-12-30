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


def _fingerprint(path: Path) -> tuple[str,int,int,int]:
    st = path.stat()
    return str(path.resolve()), st.st_size, st.st_mtime_ns, st.st_ctime_ns


@lru_cache(maxsize=1)
def _load_checked_index(fingerprint: tuple[str,int,int,int]) -> dict[tuple[str,int,int,int,str],dict]:
    path = Path(fingerprint[0])
    try:
        data=json.loads(path.read_text("utf8"))
        if _fingerprint(path) != fingerprint:
            return {}  # changed while reading; next lookup reloads current version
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
                    or "".join(raw.split())
                       != "".join(fixed.split())):
                continue
            if key in result:
                return {}  # ambiguous duplicate review must fail closed
            result[key]={"raw":raw,"fixed":fixed}
        return result
    except (ValueError,KeyError,TypeError,OSError):
        return {}


def _checked_index() -> dict[tuple[str,int,int,int,str],dict]:
    try:
        return _load_checked_index(_fingerprint(PATH))
    except OSError:
        return {}


# Existing offline stage verifier explicitly clears this cache between fixtures.
_checked_index.cache_clear = _load_checked_index.cache_clear


def checked_ocr_display(
    *, source_sha256:str,grade:int,volume:int,page:int,
    block_id:str,original:str,
) -> str | None:
    key=(source_sha256,int(grade),int(volume),int(page),block_id)
    row=_checked_index().get(key)
    if row is None or row["raw"]!=original:
        return None
    return row["fixed"]
