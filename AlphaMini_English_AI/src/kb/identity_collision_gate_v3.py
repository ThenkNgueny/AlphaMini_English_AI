"""Closed-world audit of v3 semantic identity collision evidence.

An UNKNOWN collision is an *unmerged* source occurrence. It must never be
silently interpreted as MATCH, removed to appease an acceptance gate, or
accepted without original source-block provenance. This independent checker
verifies the collision ledger, its SHA signature, source text and block IDs.
"""
from __future__ import annotations

import json
from pathlib import Path

from src.kb.incremental_v3 import file_sha256


class CollisionEvidenceError(ValueError):
    pass


def validate_collision_ledger(
    source_dir:Path, rdf_root:Path=Path("data/rdf/v3/sources"),
)->dict:
    source_dir=Path(source_dir)
    dataset_path=source_dir/"dataset.json"
    data=json.loads(dataset_path.read_text(encoding="utf-8"))
    sha=data["source_sha256"]
    graph_dir=Path(rdf_root)/sha
    state_path=graph_dir/"state.json"
    ledger_path=graph_dir/"identity_collisions.json"
    if not (state_path.exists() and ledger_path.exists()):
        raise CollisionEvidenceError(f"Missing identity ledger/state: {sha}")
    state=json.loads(state_path.read_text(encoding="utf-8"))
    ledger=json.loads(ledger_path.read_text(encoding="utf-8"))
    if (state.get("identity_collision_report_sha256")!=file_sha256(ledger_path)
            or state.get("dataset_sha256")!=file_sha256(dataset_path)
            or ledger.get("dataset_sha256")!=state["dataset_sha256"]
            or ledger.get("source_sha256")!=sha
            or ledger.get("mapping_builder_sha256")!=state.get("mapping_builder_sha256")):
        raise CollisionEvidenceError(f"Identity/source or mapping SHA mismatch: {sha}")
    indexed={b["block_id"]:(page["page_number"],str(b.get("normalized_text") or ""))
             for page in data["pages"] for b in page["blocks"]}
    collisions=ledger.get("collisions")
    if not isinstance(collisions,list) or ledger.get("collision_count")!=len(collisions):
        raise CollisionEvidenceError(f"Collision count/format mismatch: {sha}")
    unknown=0
    checked=set()
    for c in collisions:
        if not isinstance(c,dict) or c.get("decision") not in ("UNKNOWN","NO_MATCH"):
            raise CollisionEvidenceError("Invalid semantic decision")
        first=c.get("first_block_id")
        later=c.get("block_id")
        if not first or not later or first==later:
            raise CollisionEvidenceError("Missing or identical source evidence")
        if first not in indexed or later not in indexed:
            raise CollisionEvidenceError(f"Missing real source block: {first}, {later}")
        if indexed[later][0]!=c.get("page_number") or indexed[first][0]!=c.get("first_page_number"):
            raise CollisionEvidenceError(f"Wrong collision page provenance: {later}")
        if not all((indexed[first][1],indexed[later][1])):
            raise CollisionEvidenceError(f"Empty source text in collision: {later}")
        key=(c.get("candidate_key"),later,first)
        if key in checked:
            raise CollisionEvidenceError(f"Duplicate collision record: {later}")
        checked.add(key)
        unknown+=c["decision"]=="UNKNOWN"
    if (ledger.get("unknown_count")!=unknown
            or (state.get("mapping_loss") or {}).get("identity_unknown_count")!=unknown):
        raise CollisionEvidenceError(f"UNKNOWN count does not match mapping ledger: {sha}")
    return {
        "source_sha256":sha,"status":"VALID_SOURCE_EVIDENCE",
        "collision_count":len(collisions),"identity_unknown_count":unknown,
        "no_match_count":len(collisions)-unknown,
        "automatic_merges_of_unknown":0,
        "word_sense_review_required":unknown>0,
        "ledger_sha256":file_sha256(ledger_path),
    }
