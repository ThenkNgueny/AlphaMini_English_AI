"""Collision ledger must bind each ambiguous identity pair to real PDF blocks."""
import json

import pytest

from src.kb.identity_collision_gate_v3 import (
    CollisionEvidenceError,validate_collision_ledger,
)
from src.kb.incremental_v3 import file_sha256


def setup_ledger(tmp_path):
    sha="a"*64
    folder=tmp_path/("ds-"+sha[:16])
    folder.mkdir()
    blocks=[{"block_id":"block-1","normalized_text":"book"},
            {"block_id":"block-2","normalized_text":"book"}]
    dataset={"source_sha256":sha,"pages":[{
        "page_number":1,"blocks":blocks,
    }]}
    path=folder/"dataset.json"
    path.write_text(json.dumps(dataset),encoding="utf-8")
    root=tmp_path/"rdf"
    rd=root/sha
    rd.mkdir(parents=True)
    collision={
        "candidate_key":"book","scoped_key":"book--occ-block-2",
        "block_id":"block-2","first_block_id":"block-1",
        "page_number":1,"first_page_number":1,
        "decision":"UNKNOWN","reason":"insufficient_semantic_evidence",
    }
    ledger={"source_sha256":sha,
            "dataset_sha256":file_sha256(path),
            "mapping_builder_sha256":"mapping-1",
            "collision_count":1,"unknown_count":1,
            "collisions":[collision]}
    ledger_path=rd/"identity_collisions.json"
    ledger_path.write_text(json.dumps(ledger),encoding="utf-8")
    state={"source_sha256":sha,
           "dataset_sha256":file_sha256(path),
           "mapping_builder_sha256":"mapping-1",
           "identity_collision_report_sha256":file_sha256(ledger_path),
           "mapping_loss":{"identity_unknown_count":1}}
    (rd/"state.json").write_text(json.dumps(state),encoding="utf-8")
    return folder,root,rd


def test_ledger_provenance_matches_source_and_count(tmp_path):
    folder,root,rd=setup_ledger(tmp_path)
    report=validate_collision_ledger(folder,rdf_root=root)
    assert report["identity_unknown_count"]==1
    assert report["word_sense_review_required"] is True
    assert report["automatic_merges_of_unknown"]==0


def test_ledger_detects_tampered_block_sha(tmp_path):
    folder,root,rd=setup_ledger(tmp_path)
    path=rd/"identity_collisions.json"
    ledger=json.loads(path.read_text(encoding="utf-8"))
    ledger["collisions"][0]["block_id"]="unknown-sourceblock"
    path.write_text(json.dumps(ledger),encoding="utf-8")
    with pytest.raises(CollisionEvidenceError,match="SHA mismatch"):
        validate_collision_ledger(folder,rdf_root=root)


def test_ledger_rejects_wrong_page_even_with_matching_sha(tmp_path):
    folder,root,rd=setup_ledger(tmp_path)
    path=rd/"identity_collisions.json"
    ledger=json.loads(path.read_text(encoding="utf-8"))
    ledger["collisions"][0]["page_number"]=999
    path.write_text(json.dumps(ledger),encoding="utf-8")
    statefile=rd/"state.json"
    state=json.loads(statefile.read_text(encoding="utf-8"))
    state["identity_collision_report_sha256"]=file_sha256(path)
    statefile.write_text(json.dumps(state),encoding="utf-8")
    with pytest.raises(CollisionEvidenceError,match="page provenance"):
        validate_collision_ledger(folder,rdf_root=root)
