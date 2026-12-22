"""Read *human reviewed* vocabulary meanings from production Dataset extension.

Only entries promoted by the approval/SHACL pipeline are accepted. Machine
shadow results NEVER enter this path. A term must match Unit, content
fingerprint, original PDF SHA, and original SourceBlock ID and page.
"""
from __future__ import annotations
from src.data_source import source_dataset_path, dataset_path as resolve_dataset_path, datasets_root

from functools import lru_cache
import json
from pathlib import Path
import re

from .unit_source_glossary_v2 import ROOT, _cached_verified_pdf

_SOURCE = "urn:alphamini:kb-v3:source:"
_SHA = re.compile(r"^[0-9a-f]{64}$")
_STATUS = "APPROVED_INDEPENDENT_PDF_CHECK"


@lru_cache(maxsize=32)
def _verified_dataset(path: str, size: int, modified_ns: int, sha: str) -> list:
    data = json.loads(Path(path).read_text(encoding="utf8"))
    if data.get("source_sha256") != sha:
        return []
    assertions = data.get("reviewed_vocabulary_assertions", [])
    return assertions if isinstance(assertions, list) else []


def approved_unit_word_meanings(profile: dict, selected: list[dict]) -> dict[str, dict]:
    graph = str(profile.get("source_graph") or "")
    if not graph.startswith(_SOURCE):
        return {}
    sha = graph[len(_SOURCE):]
    if not _SHA.fullmatch(sha):
        return {}
    dataset = source_dataset_path(sha)
    pdf = ROOT / "data/canonical" / ("s-" + sha[:32]) / "sources/original.pdf"
    if not dataset.is_file() or not pdf.is_file():
        return {}
    ps = pdf.stat()
    if _cached_verified_pdf(str(pdf), ps.st_size, ps.st_mtime_ns) != sha:
        return {}
    st = dataset.stat()
    try:
        assertions = _verified_dataset(str(dataset), st.st_size, st.st_mtime_ns, sha)
        unit = int(profile["unit"])
        grade = int(profile["grade"])
        volume = int(profile["volume"])
    except (KeyError, TypeError, ValueError, OSError):
        return {}
    result = {}
    for term in selected:
        word = str(term.get("word") or "").strip()
        proof = term.get("source") or (term.get("evidence") or [{}])[0] or {}
        if not word or proof.get("graph") != graph:
            continue
        matches = [
            row for row in assertions
            if (isinstance(row, dict) and row.get("source_sha256") == sha
                and row.get("source_graph") == graph
                and row.get("unit") == unit and row.get("grade") == grade
                and row.get("volume") == volume
                and row.get("unit_content_sha256") == profile.get("content_sha256")
                and row.get("word", "").casefold() == word.casefold()
                and row.get("source_page") == proof.get("page")
                and row.get("source_block") == proof.get("block")
                and row.get("approval_status") == _STATUS
                and row.get("independent_human_gold") is True
                and bool(row.get("reviewed_by")))
        ]
        if len(matches) != 1:
            continue
        assertion = matches[0]
        meaning = str(assertion.get("meaning_vi") or "").strip()
        if not 2 <= len(meaning) <= 180:
            continue
        result[word.casefold()] = {
            "meaning_vi": meaning,
            "source_sha256": sha,
            "assertion_id": assertion["assertion_id"],
            "wordlist_page": assertion.get("wordlist_page"),
            "reviewed_by": assertion["reviewed_by"],
            "reviewed_at": assertion.get("reviewed_at"),
            "status": "INDEPENDENT_HUMAN_PDF_APPROVED",
        }
    return result
