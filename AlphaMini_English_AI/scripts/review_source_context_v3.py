"""Source-only preview for reviewers; never adjudicates OCR/identity/Word Sense."""
from __future__ import annotations

import json
import re
from pathlib import Path

DATASETS = Path("data/datasets")
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
_DATASET_RE = re.compile(r"^ds-[0-9a-f]{16}$")


def source_excerpt(
    *,
    dataset_id: str,
    source_sha256: str,
    block_ids: list[str],
    datasets_root: Path = DATASETS,
    max_chars: int = 900,
) -> dict:
    """Return exact source-Dataset evidence with SHA/ID checks; not PDF approval.

    Does not change any CSV, review status, source Dataset or RDF graph.
    """
    if not _DATASET_RE.fullmatch(dataset_id or ""):
        raise ValueError("Invalid source Dataset ID")
    if not _SHA_RE.fullmatch(source_sha256 or "") or dataset_id != "ds-" + source_sha256[:16]:
        raise ValueError("Dataset/source SHA identity mismatch")
    if not isinstance(block_ids,list) or len(block_ids)>100 or not all(
        isinstance(x,str) and x for x in block_ids
    ):
        raise ValueError("Invalid block ID list")
    if not 1<=max_chars<=20000:
        raise ValueError("Invalid source preview limit")
    source=datasets_root/dataset_id/"dataset.json"
    data=json.loads(source.read_text(encoding="utf-8"))
    if data.get("source_sha256")!=source_sha256 or data.get("dataset_id")!=dataset_id:
        raise ValueError("Source Dataset identity changed")
    remaining=set(block_ids)
    located={}
    for page in data["pages"]:
        for block in page["blocks"]:
            block_id=block.get("block_id")
            if block_id in remaining:
                raw=str(block.get("raw_text") or "")
                normalized=str(block.get("normalized_text") or "")
                located[block_id]={
                    "block_id":block_id,
                    "page":page["page_number"],
                    "normalized_text":normalized[:max_chars],
                    "raw_text":raw[:max_chars],
                    "truncated":len(normalized)>max_chars or len(raw)>max_chars,
                }
                remaining.remove(block_id)
        if not remaining:
            break
    if remaining:
        raise ValueError("Referenced source block not found: "+", ".join(sorted(remaining)[:5]))
    return {
        "source_filename":data.get("source_filename"),
        "source_sha256":source_sha256,
        "source_blocks":[located[x] for x in block_ids],
        "verified_against_dataset_json":True,
        "verified_against_original_pdf":False,
    }
