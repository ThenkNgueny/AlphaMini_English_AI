"""Independent, read-only assertion SOURCE IDENTITY verifier.

Checks SHA-registered physical source Graph, PDF page and original SourceBlock.
It deliberately does NOT validate lexical meaning, IPA, pedagogical truth,
OWL entailment or teacher approval. Derived rows are classified separately.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any

from src.kb.source_coverage_v1 import ROOT, current_coverage

_SOURCE = re.compile(r"urn:alphamini:kb-v3:source:([0-9a-f]{64})\Z")
_PAGE_INT = re.compile(r"[1-9][0-9]{0,5}\Z")


def _source_stat(sha: str) -> tuple[Path, int, int] | None:
    path = ROOT / "data/datasets" / ("ds-" + sha[:16]) / "dataset.json"
    if not path.is_file():
        return None
    meta = path.stat()
    return path, meta.st_size, meta.st_mtime_ns


@lru_cache(maxsize=24)
def _verified_blocks(path_text: str, size: int, mtime_ns: int) -> dict[str, tuple[int, str]]:
    """Cache source evidence IDs; invalidated by a changed JSON file fingerprint."""
    path = Path(path_text)
    obj = json.loads(path.read_text(encoding="utf8"))
    mapping = {}
    for page in obj.get("pages", []):
        n = int(page["page_number"])
        for block in page.get("blocks", []):
            identity = str(block["block_id"])
            if identity in mapping:
                raise ValueError("Duplicate source block ID in physical Dataset")
            mapping[identity] = (n, str(block.get("normalized_text") or ""))
    return mapping


def verify_assertion_rows(
    rows: list[dict[str, Any]], *, coverage: dict | None = None,
) -> dict[str, Any]:
    """Classify facts without elevating raw OCR or derived graph rows to Gold."""
    coverage = coverage or current_coverage()
    by_sha = {
        row["source_sha256"]: row for row in coverage["slots"]
        if row["registered"] and row.get("source_sha256")
    }
    counters: Counter[str] = Counter()
    issues = []
    content_reviews: Counter[str] = Counter()
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            counters["INVALID_ROW_FORMAT"] += 1
            issues.append({"row_index": index, "reason": "INVALID_ROW_FORMAT"})
            continue
        graph_values = {str(row[key]) for key in
                        ("graph", "g", "source_graph", "sourceGraph", "kg")
                        if row.get(key)}
        physical = {value for value in graph_values
                    if value.startswith("urn:alphamini:kb-v3:source:")}
        if len(physical) > 1:
            counters["INVALID_SOURCE_IDENTITY"] += 1
            issues.append({"row_index": index, "reason": "CONFLICTING_SOURCE_GRAPHS"})
            continue
        graph = next(iter(physical), "")
        found = _SOURCE.fullmatch(graph)
        content_reviews[str(row.get("content_review") or "not_independently_reviewed")] += 1
        if not found and physical:
            counters["INVALID_SOURCE_IDENTITY"] += 1
            issues.append({"row_index": index, "reason": "MALFORMED_SOURCE_GRAPH"})
            continue
        if not found:
            # Valid aggregate/ontology rows can cite a derived graph without
            # carrying one physical SourceBlock. Never assert physical proof.
            counters["DERIVED_OR_UNANCHORED"] += 1
            continue
        sha = found.group(1)
        registered = by_sha.get(sha)
        if not registered:
            counters["INVALID_SOURCE_IDENTITY"] += 1
            issues.append({"row_index": index, "reason": "UNREGISTERED_SOURCE_GRAPH"})
            continue
        if registered.get("status") in {"SOURCE_DATASET_INVALID", "SOURCE_DATASET_MISSING"}:
            counters["INVALID_SOURCE_IDENTITY"] += 1
            issues.append({"row_index": index, "reason": "INVALID_REGISTERED_DATASET"})
            continue
        for field, source_name in (
            ("grade", "grade"), ("gradeNum", "grade"), ("grade_number", "grade"),
            ("gradeNumber", "grade"), ("volume", "volume"),
            ("volumeNum", "volume"), ("volume_number", "volume"),
        ):
            supplied = row.get(field)
            if supplied not in (None, ""):
                try:
                    numeric = int(supplied)
                except (TypeError, ValueError):
                    numeric = None
                if numeric != registered[source_name]:
                    counters["INVALID_SOURCE_IDENTITY"] += 1
                    issues.append({"row_index": index,
                                   "reason": "WRONG_SOURCE_" + field.upper()})
                    break
        else:
            block = str(row.get("block") or row.get("blockId") or
                        row.get("source_block_id") or "")
            page = str(row.get("page") or row.get("pageNum") or
                       row.get("page_number") or row.get("pdf_page") or "")
            if not block or not page:
                counters["DERIVED_OR_UNANCHORED"] += 1
                continue
            if not _PAGE_INT.fullmatch(page):
                counters["INVALID_SOURCE_IDENTITY"] += 1
                issues.append({"row_index": index, "reason": "INVALID_PAGE"})
                continue
            stat = _source_stat(sha)
            if stat is None:
                counters["INVALID_SOURCE_IDENTITY"] += 1
                issues.append({"row_index": index, "reason": "DATASET_UNAVAILABLE"})
                continue
            path, size, mtime_ns = stat
            blocks = _verified_blocks(str(path), size, mtime_ns)
            pinned = blocks.get(block)
            if pinned is None or pinned[0] != int(page):
                counters["INVALID_SOURCE_IDENTITY"] += 1
                issues.append({"row_index": index,
                               "reason": "BLOCK_OR_PAGE_NOT_IN_DATASET"})
                continue
            counters["SOURCE_BLOCK_ID_VERIFIED"] += 1
    if counters["INVALID_ROW_FORMAT"] or counters["INVALID_SOURCE_IDENTITY"]:
        status = "SOURCE_IDENTITY_ISSUES"
    elif counters["DERIVED_OR_UNANCHORED"]:
        status = "MIXED_OR_DERIVED_EVIDENCE"
    elif counters["SOURCE_BLOCK_ID_VERIFIED"]:
        status = "ALL_DIRECT_SOURCE_IDS_VERIFIED"
    else:
        status = "NO_ROWS_NO_ABSENCE_PROOF"
    return {
        "status": status,
        "rows_checked": len(rows),
        "counts": dict(counters),
        "review_levels": dict(content_reviews),
        "issues": issues[:12],
        "semantic_facts_teacher_approved": False,
        "meaning": (
            "Only physical source SHA/page/SourceBlock identity is verified. "
            "This is not proof of OCR correctness, a WordSense or an OWL inference."
        ),
    }
