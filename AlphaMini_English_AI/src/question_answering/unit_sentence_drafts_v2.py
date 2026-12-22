"""Source-anchored optional AI translation drafts for real textbook sentences.

Every draft needs unchanged original PDF SHA, Dataset.SourceBlock,
exact source-English text and matching Unit boundary. AI translations are not
publisher/teacher-approved, never become Gold, and never alter KB or RDF.
"""
from __future__ import annotations
from src.data_source import source_dataset_path, dataset_path as resolve_dataset_path, datasets_root

from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
_SHA_GRAPH = re.compile(r"urn:alphamini:kb-v3:source:([0-9a-f]{64})\Z")


@lru_cache(maxsize=32)
def _load_book(sha: str, stat_mtime_ns: int, stat_size: int) -> dict:
    p = source_dataset_path(sha)
    data = json.loads(p.read_text(encoding="utf8"))
    if data.get("source_sha256") != sha:
        return {}
    return data


def anchored_sentence_drafts(profile: dict, examples: list[str]) -> dict[str, str]:
    if not examples or not _SHA_GRAPH.fullmatch(str(profile.get("source_graph") or "")):
        return {}
    sha = profile["source_graph"].rsplit(":", 1)[-1]
    pdf = ROOT / "data/canonical" / ("s-" + sha[:32]) / "sources/original.pdf"
    dataset_path = source_dataset_path(sha)
    draft_file = ROOT / "data/working/unit_translation_drafts_v2" / (sha + ".json")
    if not pdf.is_file() or not dataset_path.is_file() or not draft_file.is_file():
        return {}
    h = hashlib.sha256()
    with pdf.open("rb") as file:
        for chunk in iter(lambda: file.read(1024*1024), b""):
            h.update(chunk)
    if h.hexdigest() != sha:
        return {}
    try:
        meta = json.loads(draft_file.read_text("utf8"))
        if meta.get("source_sha256") != sha or meta.get("status") != "AI_TRANSLATION_DRAFT_UNREVIEWED":
            return {}
        st = dataset_path.stat()
        data = _load_book(sha, st.st_mtime_ns, st.st_size)
        start, stop = int(profile["pdf_pages"]["start"]), int(profile["pdf_pages"]["exclusive_end"])
    except (OSError, ValueError, KeyError, TypeError):
        return {}

    evidence = {
        (ex["text"], e["block"], int(e["page"]))
        for ex in profile.get("language_examples") or []
        for e in ex.get("evidence") or []
        if e.get("graph") == profile["source_graph"]
    }
    pages = {int(p["page_number"]): p for p in data.get("pages", [])}
    results = {}
    for row in meta.get("items", []):
        if not isinstance(row, dict):
            continue
        english = str(row.get("source_english") or "")
        translated = str(row.get("translation_vi") or "").strip()
        block = row.get("source_block_id")
        try:
            page = int(row["page"])
        except (KeyError, TypeError, ValueError):
            continue
        if (english not in examples or (english, block, page) not in evidence
                or not start <= page < stop or not 7 <= len(translated) <= 200
                or any(ch in translated for ch in "\n\r<>")):
            continue
        source = next((b for b in pages.get(page, {}).get("blocks", [])
                       if b.get("block_id") == block), None)
        original = str((source or {}).get("normalized_text") or "")
        if english not in original:
            continue
        results[english] = translated
    return results
