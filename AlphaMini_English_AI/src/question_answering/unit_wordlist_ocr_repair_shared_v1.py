"""Conservative Vietnamese accent repair from source-pinned machine shadow ledgers.

These suggestions are NOT Gold. We accept only the exact same physical
SourceBlock and exact accent-folded source OCR, never unrelated translations.
No per-grade or per-word patches; ledger is read-only and version locked.
"""
from __future__ import annotations
from functools import lru_cache
from pathlib import Path
import json

from .unit_vocab_display_v1 import _fold, extract_source_meaning

ROOT = Path(__file__).resolve().parents[2]
LEDGER = ROOT / "data/working/qa_ocr_missing_repaired_v6.json"
VERSION = 6
STATUS = "MODEL_OCR_AND_MISSING_SOURCE_CORROBORATED_QA_SHADOW_NOT_GOLD"


@lru_cache(maxsize=4)
def _index(path: str, size: int, mtime: int) -> dict:
    try:
        root=json.loads(Path(path).read_text("utf8"))
    except (OSError,ValueError,TypeError):
        return {}
    if (root.get("schema_version") != VERSION
            or root.get("status") != STATUS
            or root.get("human_gold") is not False):
        return {}
    result={}
    for row in root.get("items") or []:
        if not isinstance(row,dict) or row.get("kind")!="ocr":
            continue
        source=str(row.get("raw_meaning_ocr") or "").strip()
        corrected=str(row.get("meaning_vi") or "").strip()
        if not source or not corrected or source == corrected:
            continue
        if _fold(source)!=_fold(corrected):
            continue
        key=(row.get("source_graph"),row.get("grade"),row.get("volume"),
             row.get("unit"),row.get("unit_content_sha256"),
             row.get("source_page"),row.get("source_block"),
             str(row.get("word") or "").casefold())
        result.setdefault(key,set()).add(corrected)
    return result


def restored_glosses(profile: dict, candidates: list[dict]) -> dict:
    try:
        stat=LEDGER.stat()
        index=_index(str(LEDGER),stat.st_size,stat.st_mtime_ns)
    except OSError:
        return {}
    output={}
    for item in candidates:
        ref=item.get("source") or {}
        word=str(item.get("word") or "").strip()
        raw=extract_source_meaning(item)
        if not word or not raw or ref.get("graph")!=profile.get("source_graph"):
            continue
        key=(profile.get("source_graph"),profile.get("grade"),
             profile.get("volume"),profile.get("unit"),
             profile.get("content_sha256"),ref.get("page"),ref.get("block"),
             word.casefold())
        senses=index.get(key) or set()
        good={s for s in senses if _fold(s)==_fold(raw)}
        if len(good)==1:
            output[word.casefold()]={
                "meaning_vi":next(iter(good)),
                "status":"SOURCE_BOUND_MACHINE_ACCENT_DRAFT_NOT_GOLD",
            }
    return output
