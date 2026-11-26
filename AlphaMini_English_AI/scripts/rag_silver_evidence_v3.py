"""Machine-only adapter: RAG source evidence to independently checked Dataset rows.

Never confuse RAG's empty KB-only rows with zero retrieved evidence.
A hit counts only if the official Dataset contains the cited SourceBlock.
"""
from __future__ import annotations
from functools import lru_cache
from pathlib import Path
import json

ROOT=Path(__file__).resolve().parents[1]
GRAPH="urn:alphamini:kb-v3:source:"
TYPE="kb_canonical_source_block"
VERIFICATION="kb_canonical_text_not_teacher_approved"

@lru_cache(maxsize=1)
def _registry(root: str) -> dict:
    data=json.loads((Path(root)/"data/collections/official_sources.json").read_text("utf8"))
    return {v["source_sha256"]:v for v in data["sources"]}

@lru_cache(maxsize=20)
def _dataset_index(root: str, sha: str, dataset_id: str, size: int, mtime_ns: int) -> set:
    data=json.loads((Path(root)/"data/datasets"/dataset_id/"dataset.json").read_text("utf8"))
    if data.get("source_sha256") != sha or data.get("dataset_id") != dataset_id:
        raise ValueError("DATASET_SOURCE_IDENTITY_MISMATCH")
    return {(int(page["page_number"]), block["block_id"]) for page in data.get("pages",[])
            for block in page.get("blocks",[]) if isinstance(block,dict) and block.get("block_id")}

def verified_rag_rows(response: dict, *, root: Path = ROOT) -> tuple[list[dict],dict]:
    """Return SourceBlock rows for Silver scoring only; never modify response."""
    root=root.resolve()
    catalogue=_registry(str(root))
    out=[]
    seen=set()
    rejected=[]
    for idx,evidence in enumerate(response.get("evidence") or []):
        raw=evidence.get("raw") if isinstance(evidence,dict) else None
        if not isinstance(raw,dict) or raw.get("source")!="rag_kb_source":
            continue
        sha=raw.get("source_sha256")
        book=catalogue.get(sha)
        if not book or raw.get("source_type")!=TYPE or raw.get("verification_status")!=VERIFICATION:
            rejected.append({"index":idx,"reason":"UNREGISTERED_OR_UNVERIFIED_SOURCE"})
            continue
        if raw.get("document_id") != book.get("dataset_id") or raw.get("source_graph") != GRAPH+sha:
            rejected.append({"index":idx,"reason":"DOCUMENT_OR_GRAPH_MISMATCH"})
            continue
        if str(raw.get("grade"))!=str(book["grade"]) or str(raw.get("volume"))!=str(book["volume"]):
            rejected.append({"index":idx,"reason":"GRADE_VOLUME_MISMATCH"})
            continue
        try:
            page=int(raw["pdf_page"])
        except (TypeError,ValueError,KeyError):
            rejected.append({"index":idx,"reason":"INVALID_PAGE"})
            continue
        ids=raw.get("source_block_ids")
        if not isinstance(ids,list) or not ids or not all(isinstance(s,str) and s for s in ids):
            rejected.append({"index":idx,"reason":"NO_BLOCK_IDENTITIES"})
            continue
        path=root/"data/datasets"/book["dataset_id"]/"dataset.json"
        if not path.is_file():
            rejected.append({"index":idx,"reason":"DATASET_MISSING"})
            continue
        st=path.stat()
        valid=_dataset_index(str(root),sha,book["dataset_id"],st.st_size,st.st_mtime_ns)
        if any((page,bid) not in valid for bid in ids):
            rejected.append({"index":idx,"reason":"BLOCK_NOT_PRESENT_ON_PAGE"})
            continue
        for bid in ids:
            key=(sha,page,bid)
            if key in seen:
                continue
            seen.add(key)
            out.append({"graph":GRAPH+sha,"page":page,"block":bid,
                        "grade":book["grade"],"volume":book["volume"],
                        "unit_number":raw.get("unit_number"),
                        "unit_title":raw.get("unit_title"),
                        "source_type":"verified_rag_sourceblock_for_silver"})
    return out,{"verified_rag_anchor_count":len(out),"rejected_rag_citations":rejected,
                "status":"MACHINE_DATASET_ANCHOR_VALIDATED_NOT_GOLD"}
